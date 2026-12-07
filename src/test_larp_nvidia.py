"""Focused unit tests for src/larp_nvidia.py (mocked; never alters host NVIDIA profiles)."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import larp_nvidia
from larp_nvidia import ShaderHeapResult, ShaderHeapStatus


GOOD_4096 = 'larp.exe: profile "Larp (shader heap)", shader heap 4096 MiB (0x100000000)'
GOOD_2048 = 'larp.exe: profile "Larp (shader heap)", shader heap 2048 MiB (0x80000000)'
GOOD_1024 = 'larp.exe: profile "Larp (shader heap)", shader heap 1024 MiB (0x40000000)'
NO_PROFILE = "larp.exe: in no profile, shader heap not set (the driver's 512 MiB)"
KNOWN_UNSET = 'larp.exe: profile "Larp (shader heap)", shader heap not set (the driver\'s 512 MiB)'
UNKNOWN_PROFILE_UNSET = 'larp.exe: profile "Custom Profile", shader heap not set (the driver\'s 512 MiB)'
UNKNOWN_PROFILE_1024 = 'larp.exe: profile "Custom Profile", shader heap 1024 MiB (0x40000000)'
UNKNOWN_PROFILE_2048 = 'larp.exe: profile "Custom Profile", shader heap 2048 MiB (0x80000000)'


def _make_fake_larp(root: Path, payload: bytes = b'MZ-fake-official-larp-binary') -> tuple[Path, str]:
    bin_dir = root / 'bin'
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / 'larp.exe'
    exe.write_bytes(payload)
    return exe, hashlib.sha256(payload).hexdigest()


class ParsingAndTiersTest(unittest.TestCase):
    def test_choose_target_mb_tiers(self):
        self.assertEqual(larp_nvidia.choose_target_mb(24576), 2048)  # RTX 3090 24 GB (nvidia-smi)
        self.assertEqual(larp_nvidia.choose_target_mb(24100), 2048)  # RTX 3090 24 GB (DXGI)
        self.assertEqual(larp_nvidia.choose_target_mb(16303), 2048)  # RTX 5080 16 GB
        self.assertEqual(larp_nvidia.choose_target_mb(12288), 2048)  # 12 GB
        self.assertEqual(larp_nvidia.choose_target_mb(10240), 1024)  # RTX 3080 10 GB
        self.assertEqual(larp_nvidia.choose_target_mb(8192), 1024)   # 8 GB (nvidia-smi)
        self.assertEqual(larp_nvidia.choose_target_mb(7950), 1024)   # 8 GB (DXGI)
        self.assertIsNone(larp_nvidia.choose_target_mb(6144))        # 6 GB below threshold
        self.assertIsNone(larp_nvidia.choose_target_mb(0))
        self.assertIsNone(larp_nvidia.choose_target_mb(None))
        self.assertIsNone(larp_nvidia.choose_target_mb(True))

    def test_parse_nvidia_smi_output(self):
        valid, no_vram = larp_nvidia.parse_nvidia_smi_output(
            'NVIDIA GeForce RTX 3070, 8192\nNVIDIA GeForce RTX 3090, 24576\n'
        )
        self.assertEqual(valid, [('NVIDIA GeForce RTX 3070', 8192), ('NVIDIA GeForce RTX 3090', 24576)])
        self.assertIsNone(no_vram)

        valid_na, no_vram_na = larp_nvidia.parse_nvidia_smi_output('NVIDIA GeForce RTX 3090, [N/A]\n')
        self.assertEqual(valid_na, [])
        self.assertEqual(no_vram_na, 'NVIDIA GeForce RTX 3090')

        valid_bad, no_vram_bad = larp_nvidia.parse_nvidia_smi_output('NVIDIA GeForce RTX 3090, NaN\n')
        self.assertEqual(valid_bad, [])
        self.assertEqual(no_vram_bad, 'NVIDIA GeForce RTX 3090')

    def test_parse_nv_profile_output_variants(self):
        s_2048 = larp_nvidia.parse_nv_profile_output(
            'D3D12 runtime: asking Windows for SDK version 616\n' + GOOD_2048
        )
        self.assertEqual(s_2048.status, 'in_profile')
        self.assertEqual(s_2048.profile_name, larp_nvidia.KNOWN_PROFILE_NAME)
        self.assertEqual(s_2048.heap_mb, 2048)

        s_none = larp_nvidia.parse_nv_profile_output(NO_PROFILE)
        self.assertEqual(s_none.status, 'no_profile')
        self.assertIsNone(s_none.heap_mb)

        s_unset = larp_nvidia.parse_nv_profile_output(KNOWN_UNSET)
        self.assertEqual(s_unset.status, 'in_profile')
        self.assertEqual(s_unset.profile_name, larp_nvidia.KNOWN_PROFILE_NAME)
        self.assertIsNone(s_unset.heap_mb)

        s_other = larp_nvidia.parse_nv_profile_output(UNKNOWN_PROFILE_UNSET)
        self.assertEqual(s_other.status, 'in_profile')
        self.assertEqual(s_other.profile_name, 'Custom Profile')
        self.assertIsNone(s_other.heap_mb)

        s_nodrv = larp_nvidia.parse_nv_profile_output(
            'nvapi64.dll is not on this PC: no NVIDIA driver, nothing to do'
        )
        self.assertEqual(s_nodrv.status, 'no_nvidia_driver')

        s_junk = larp_nvidia.parse_nv_profile_output('unexpected output')
        self.assertEqual(s_junk.status, 'unknown')

        s_ambiguous = larp_nvidia.parse_nv_profile_output(NO_PROFILE + '\n' + GOOD_2048)
        self.assertEqual(s_ambiguous.status, 'unknown')
        self.assertIn('ambiguous', s_ambiguous.detail or '')


class TrustedPathsAndGpuDetectionTest(unittest.TestCase):
    def test_system32_lookup_fails_closed_without_env_fallback(self):
        fake_k32 = MagicMock()
        fake_k32.GetSystemDirectoryW.return_value = 0

        with patch.dict(os.environ, {'SystemRoot': r'C:\AttackerRoot'}, clear=False), \
             patch.object(larp_nvidia.ctypes, 'WinDLL', return_value=fake_k32):
            with self.assertRaises(larp_nvidia._TrustedPathError):
                larp_nvidia._system32_dir()

        with patch.dict(os.environ, {'SystemRoot': r'C:\AttackerRoot'}, clear=False), \
             patch.object(larp_nvidia.ctypes, 'WinDLL', side_effect=OSError('kernel32 error')):
            with self.assertRaises(larp_nvidia._TrustedPathError):
                larp_nvidia._system32_dir()

        # Reparse-point System32 must also be rejected.
        def fake_get_sysdir(buf, _size):
            buf.value = r'C:\Windows\System32'
            return len(r'C:\Windows\System32')

        fake_k32.GetSystemDirectoryW.side_effect = fake_get_sysdir
        with patch.object(larp_nvidia.ctypes, 'WinDLL', return_value=fake_k32), \
             patch.object(larp_nvidia, '_is_plain_directory', return_value=False):
            with self.assertRaises(larp_nvidia._TrustedPathError):
                larp_nvidia._system32_dir()

    def test_program_files_lookup_fails_closed_without_env_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            sys32 = Path(tmp)
            (sys32 / 'shell32.dll').write_bytes(b'fake')
            (sys32 / 'ole32.dll').write_bytes(b'fake')
            fake_shell32 = MagicMock()
            fake_shell32.SHGetKnownFolderPath.return_value = -2147467259  # E_FAIL
            fake_ole32 = MagicMock()

            def windll_factory(path_str, use_last_error=False):
                return fake_shell32 if Path(path_str).name.lower() == 'shell32.dll' else fake_ole32

            with patch.dict(os.environ, {'ProgramFiles': r'C:\AttackerProgramFiles'}, clear=False), \
                 patch.object(larp_nvidia.ctypes, 'WinDLL', side_effect=windll_factory):
                self.assertIsNone(larp_nvidia._program_files_dir(sys32))

    def test_nvidia_smi_uses_trusted_absolute_path_and_locked_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            sys32 = Path(tmp) / 'System32'
            sys32.mkdir()
            fake_smi = sys32 / 'nvidia-smi.exe'
            fake_smi.write_bytes(b'fake-smi')
            completed = subprocess.CompletedProcess(
                args=[str(fake_smi)],
                returncode=0,
                stdout='NVIDIA GeForce RTX 3070, 8192\nNVIDIA GeForce RTX 3090, 24576\n',
                stderr='',
            )
            with patch.dict(os.environ, {'LARP_DEBUG': '1', 'SystemRoot': r'C:\Evil'}, clear=False), \
                 patch.object(larp_nvidia, '_system32_dir', return_value=sys32), \
                 patch.object(larp_nvidia, '_trusted_nvidia_smi_paths', return_value=[fake_smi]), \
                 patch.object(larp_nvidia.subprocess, 'run', return_value=completed) as run_mock:
                det = larp_nvidia.detect_nvidia_gpu()
            self.assertEqual(det.status, 'nvidia')
            self.assertEqual(det.name, 'NVIDIA GeForce RTX 3090')
            self.assertEqual(det.vram_mib, 24576)
            self.assertEqual(det.source, 'nvidia-smi')
            cmd = run_mock.call_args.args[0]
            env = run_mock.call_args.kwargs['env']
            self.assertEqual(cmd[0], str(fake_smi))
            self.assertEqual(run_mock.call_args.kwargs['cwd'], str(sys32))
            self.assertNotIn('LARP_DEBUG', env)
            self.assertEqual(env['PATH'], f'{sys32};{sys32.parent}')
            self.assertEqual(env['SystemRoot'], str(sys32.parent))

    def test_dxgi_fallback_handles_amd_only_and_hybrid_gpus(self):
        with patch.object(larp_nvidia, '_detect_via_nvidia_smi', return_value=None):
            amd_only = [
                ('AMD Radeon RX 7900 XTX', 0x1002, 24576, 0),
                ('Microsoft Basic Render Driver', 0x1414, 0, larp_nvidia.DXGI_ADAPTER_FLAG_SOFTWARE),
            ]
            with patch.object(larp_nvidia, '_enumerate_dxgi_adapters', return_value=amd_only):
                det = larp_nvidia.detect_nvidia_gpu()
            self.assertEqual(det.status, 'no_nvidia')

            hybrid = [
                ('AMD Radeon(TM) Graphics', 0x1002, 2021, 0),
                ('NVIDIA GeForce RTX 3090', 0x10DE, 24100, 0),
                ('Microsoft Basic Render Driver', 0x1414, 0, larp_nvidia.DXGI_ADAPTER_FLAG_SOFTWARE),
            ]
            with patch.object(larp_nvidia, '_enumerate_dxgi_adapters', return_value=hybrid):
                det = larp_nvidia.detect_nvidia_gpu()
            self.assertEqual(det.status, 'nvidia')
            self.assertEqual(det.name, 'NVIDIA GeForce RTX 3090')
            self.assertEqual(det.vram_mib, 24100)
            self.assertEqual(det.source, 'dxgi')

    def test_nvidia_smi_without_vram_not_misclassified_as_no_nvidia(self):
        smi_unknown = larp_nvidia.GpuDetection(
            status='unknown', name='NVIDIA GeForce RTX 3090', vram_mib=None, source='nvidia-smi'
        )
        dxgi_no_nv = larp_nvidia.GpuDetection(status='no_nvidia', name='AMD iGPU', source='dxgi')
        with patch.object(larp_nvidia, '_detect_via_nvidia_smi', return_value=smi_unknown), \
             patch.object(larp_nvidia, '_detect_via_dxgi', return_value=dxgi_no_nv):
            det = larp_nvidia.detect_nvidia_gpu()
        self.assertEqual(det.status, 'unknown')
        self.assertEqual(det.name, 'NVIDIA GeForce RTX 3090')

    def test_detect_nvidia_gpu_fails_closed_when_system32_unavailable(self):
        with patch.object(larp_nvidia, '_system32_dir', side_effect=larp_nvidia._TrustedPathError('no sys32')), \
             patch.object(larp_nvidia.subprocess, 'run') as run_mock:
            det = larp_nvidia.detect_nvidia_gpu()
        self.assertEqual(det.status, 'unknown')
        self.assertIn('no sys32', det.detail or '')
        run_mock.assert_not_called()

    def test_query_nv_profile_uses_exact_readonly_args_and_fails_closed_on_system32_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, _ = _make_fake_larp(Path(tmp))
            sys32 = Path(tmp) / 'System32'
            sys32.mkdir()
            completed = subprocess.CompletedProcess(
                args=[str(exe), 'nv-profile'], returncode=0, stdout=GOOD_2048, stderr=''
            )
            with patch.dict(os.environ, {'LARP_TOKEN': 'secret'}, clear=False), \
                 patch.object(larp_nvidia, '_system32_dir', return_value=sys32), \
                 patch.object(larp_nvidia.subprocess, 'run', return_value=completed) as run_mock:
                state = larp_nvidia.query_nv_profile(exe)
            self.assertEqual(state.status, 'in_profile')
            self.assertEqual(state.heap_mb, 2048)
            self.assertEqual(run_mock.call_args.args[0], [str(exe), 'nv-profile'])
            self.assertEqual(run_mock.call_args.kwargs['cwd'], str(sys32))
            self.assertNotIn('LARP_TOKEN', run_mock.call_args.kwargs['env'])

            with patch.object(larp_nvidia, '_system32_dir', side_effect=larp_nvidia._TrustedPathError('blocked')), \
                 patch.object(larp_nvidia.subprocess, 'run') as run_mock:
                failed = larp_nvidia.query_nv_profile(exe)
            self.assertEqual(failed.status, 'unknown')
            self.assertIn('System32', failed.detail or '')
            run_mock.assert_not_called()


class EnsureShaderHeapContractTest(unittest.TestCase):
    def test_no_elevation_or_staging_apis_exist(self):
        for removed in (
            'apply_nv_profile_elevated',
            'stage_verified_larp',
            'ElevatedResult',
            '_SHELLEXECUTEINFOW',
            '_acquire_read_lock',
            '_release_read_lock',
            'ELEVATE_TIMEOUT_SEC',
        ):
            self.assertFalse(hasattr(larp_nvidia, removed), f'dead elevation symbol still present: {removed}')
        source = Path(larp_nvidia.__file__).read_text(encoding='utf-8')
        self.assertNotIn('ShellExecuteExW', source)
        self.assertNotIn('runas', source)

    def test_rtx_3090_already_ready_returns_structured_ready_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(GOOD_2048)) as query_mock:
                result = larp_nvidia.ensure_shader_heap(exe, sha)

            self.assertIsInstance(result, ShaderHeapResult)
            self.assertIsInstance(result, str)
            self.assertEqual(result.status, ShaderHeapStatus.ALREADY_READY)
            self.assertEqual(result.status, 'already_ready')
            self.assertEqual(result.target_mb, 2048)
            self.assertEqual(result.current_mb, 2048)
            self.assertEqual(result.profile_name, larp_nvidia.KNOWN_PROFILE_NAME)
            self.assertEqual(result.gpu_name, 'NVIDIA GeForce RTX 3090')
            self.assertEqual(result.vram_mib, 24576)
            self.assertIsNone(result.recommended_args)
            self.assertTrue(result.startswith('NVIDIA shader heap already ready:'))
            self.assertIn('2048 MiB', result)
            query_mock.assert_called_once_with(exe)

    def test_rtx_3090_unset_returns_needs_admin_setup_with_exact_tier_and_no_auto_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(NO_PROFILE)) as query_mock:
                result = larp_nvidia.ensure_shader_heap(exe, sha)

            self.assertIsInstance(result, ShaderHeapResult)
            self.assertIsInstance(result, str)
            self.assertEqual(result.status, ShaderHeapStatus.NEEDS_ADMIN_SETUP)
            self.assertEqual(result.status, 'needs_admin_setup')
            self.assertEqual(result.target_mb, 2048)
            self.assertIsNone(result.current_mb)
            self.assertIsNone(result.profile_name)
            self.assertEqual(result.recommended_args, 'nv-profile --mb 2048')
            self.assertTrue(result.startswith('NVIDIA shader heap setup failed:'))
            self.assertIn('administrator setup required', result.lower())
            self.assertIn('2048 MiB', result)
            self.assertIn('nv-profile --mb 2048', result)
            self.assertIn('no automatic change was made', result.lower())
            self.assertNotIn('ready', result.lower())
            query_mock.assert_called_once_with(exe)

    def test_rtx_3090_known_profile_unset_and_lower_need_admin_setup_2048(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')

            for raw_output, expected_current in ((KNOWN_UNSET, None), (GOOD_1024, 1024)):
                with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                     patch.object(larp_nvidia, 'query_nv_profile',
                                  return_value=larp_nvidia.parse_nv_profile_output(raw_output)):
                    result = larp_nvidia.ensure_shader_heap(exe, sha)
                self.assertEqual(result.status, ShaderHeapStatus.NEEDS_ADMIN_SETUP)
                self.assertEqual(result.target_mb, 2048)
                self.assertEqual(result.current_mb, expected_current)
                self.assertEqual(result.profile_name, larp_nvidia.KNOWN_PROFILE_NAME)
                self.assertEqual(result.recommended_args, 'nv-profile --mb 2048')
                self.assertIn('no automatic change was made', result.lower())

    def test_8gb_tier_unset_needs_admin_setup_1024(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3070', 8192, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(NO_PROFILE)):
                result = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(result.status, ShaderHeapStatus.NEEDS_ADMIN_SETUP)
            self.assertEqual(result.target_mb, 1024)
            self.assertEqual(result.recommended_args, 'nv-profile --mb 1024')
            self.assertIn('1024 MiB', result)
            self.assertIn('nv-profile --mb 1024', result)

    def test_higher_existing_heap_never_requests_downward_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            # 10 GB card wants 1024, profile already has 2048 -> already ready, never lowered.
            gpu_10gb = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3080', 10240, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu_10gb), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(GOOD_2048)):
                res_10 = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_10.status, ShaderHeapStatus.ALREADY_READY)
            self.assertEqual(res_10.target_mb, 1024)
            self.assertEqual(res_10.current_mb, 2048)
            self.assertIsNone(res_10.recommended_args)

            # RTX 3090 wants 2048, profile already has 4096 -> already ready, never lowered.
            gpu_24gb = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu_24gb), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(GOOD_4096)):
                res_24 = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_24.status, ShaderHeapStatus.ALREADY_READY)
            self.assertEqual(res_24.target_mb, 2048)
            self.assertEqual(res_24.current_mb, 4096)
            self.assertIsNone(res_24.recommended_args)

    def test_unknown_profile_ready_vs_unset_or_lower_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')

            # Unknown profile already >= target -> already ready, left untouched.
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(UNKNOWN_PROFILE_2048)):
                res_ready = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_ready.status, ShaderHeapStatus.ALREADY_READY)
            self.assertEqual(res_ready.profile_name, 'Custom Profile')
            self.assertEqual(res_ready.current_mb, 2048)

            # Unknown profile unset or below target -> fail-closed UNABLE_TO_VERIFY.
            for raw_output, expected_current in (
                (UNKNOWN_PROFILE_UNSET, None),
                (UNKNOWN_PROFILE_1024, 1024),
            ):
                with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                     patch.object(larp_nvidia, 'query_nv_profile',
                                  return_value=larp_nvidia.parse_nv_profile_output(raw_output)):
                    res_unknown = larp_nvidia.ensure_shader_heap(exe, sha)
                self.assertEqual(res_unknown.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
                self.assertEqual(res_unknown.profile_name, 'Custom Profile')
                self.assertEqual(res_unknown.target_mb, 2048)
                self.assertEqual(res_unknown.current_mb, expected_current)
                self.assertIsNone(res_unknown.recommended_args)
                self.assertTrue(res_unknown.startswith('NVIDIA shader heap verification failed:'))
                self.assertIn('Custom Profile', res_unknown)

    def test_amd_only_and_sub_8gb_nvidia_return_not_needed_without_running_larp(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            amd = larp_nvidia.GpuDetection('no_nvidia', 'AMD Radeon RX 7900 XTX', None, 'dxgi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=amd), \
                 patch.object(larp_nvidia, 'query_nv_profile') as query_mock:
                res_amd = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_amd.status, ShaderHeapStatus.NOT_NEEDED)
            self.assertTrue(res_amd.startswith('NVIDIA shader heap setup not needed:'))
            query_mock.assert_not_called()

            small_nv = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 2060', 6144, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=small_nv), \
                 patch.object(larp_nvidia, 'query_nv_profile') as query_mock:
                res_small = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_small.status, ShaderHeapStatus.NOT_NEEDED)
            self.assertIsNone(res_small.target_mb)
            self.assertEqual(res_small.vram_mib, 6144)
            query_mock.assert_not_called()

    def test_unknown_gpu_or_vram_fails_closed_as_unable_to_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            unknown_vram = larp_nvidia.GpuDetection(
                'unknown', name='NVIDIA GeForce RTX 3090', vram_mib=None, detail='could not query VRAM'
            )
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=unknown_vram), \
                 patch.object(larp_nvidia, 'query_nv_profile') as query_mock:
                result = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(result.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertTrue(result.startswith('NVIDIA shader heap verification failed:'))
            self.assertIn('could not query VRAM', result)
            query_mock.assert_not_called()

    def test_no_nvidia_driver_when_nvidia_gpu_detected_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'dxgi')
            no_drv = larp_nvidia.ProfileState(status='no_nvidia_driver')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile', return_value=no_drv):
                result = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(result.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertTrue(result.startswith('NVIDIA shader heap verification failed:'))
            self.assertIn('nvapi64.dll', result)

    def test_system32_failure_fails_closed_as_unable_to_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            with patch.object(larp_nvidia, '_system32_dir', side_effect=larp_nvidia._TrustedPathError('sys32 missing')), \
                 patch.object(larp_nvidia, 'detect_nvidia_gpu') as gpu_mock, \
                 patch.object(larp_nvidia, 'query_nv_profile') as query_mock:
                result = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(result.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertTrue(result.startswith('NVIDIA shader heap verification failed:'))
            self.assertIn('sys32 missing', result)
            gpu_mock.assert_not_called()
            query_mock.assert_not_called()

    def test_integrity_input_reparse_and_unc_rejections_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            bad_sha = '0' * 64
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')

            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile') as query_mock:
                res_hash = larp_nvidia.ensure_shader_heap(exe, bad_sha)
                res_short = larp_nvidia.ensure_shader_heap(exe, 'not-a-hash')
                res_rel = larp_nvidia.ensure_shader_heap(Path('bin/larp.exe'), sha)
                res_unc = larp_nvidia.ensure_shader_heap(Path(r'\\attacker\share\larp.exe'), sha)
                res_script = larp_nvidia.ensure_shader_heap(Path(tmp) / 'setup.ps1', sha)
                res_missing = larp_nvidia.ensure_shader_heap(Path(tmp) / 'missing' / 'larp.exe', sha)

                real_lstat = os.lstat
                fake_reparse_file = MagicMock()
                fake_reparse_file.st_mode = stat.S_IFREG
                fake_reparse_file.st_file_attributes = larp_nvidia._FILE_ATTRIBUTE_REPARSE_POINT

                def lstat_reparse_exe(p):
                    return fake_reparse_file if Path(p) == exe else real_lstat(p)

                with patch.object(larp_nvidia.os, 'lstat', side_effect=lstat_reparse_exe):
                    res_reparse_exe = larp_nvidia.ensure_shader_heap(exe, sha)

                fake_reparse_dir = MagicMock()
                fake_reparse_dir.st_mode = stat.S_IFDIR
                fake_reparse_dir.st_file_attributes = larp_nvidia._FILE_ATTRIBUTE_REPARSE_POINT

                def lstat_reparse_parent(p):
                    return fake_reparse_dir if Path(p) == exe.parent else real_lstat(p)

                with patch.object(larp_nvidia.os, 'lstat', side_effect=lstat_reparse_parent):
                    res_reparse_parent = larp_nvidia.ensure_shader_heap(exe, sha)

            for res in (
                res_hash, res_short, res_rel, res_unc, res_script,
                res_missing, res_reparse_exe, res_reparse_parent,
            ):
                self.assertEqual(res.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
                self.assertTrue(res.startswith('NVIDIA shader heap verification failed:'))

            self.assertIn('sha-256 mismatch', res_hash.lower())
            self.assertIn('local absolute', res_rel.lower())
            self.assertIn('local absolute', res_unc.lower())
            self.assertIn('larp.exe', res_script.lower())
            self.assertIn('not a plain regular file', res_reparse_exe.lower())
            self.assertIn('not a plain regular file', res_reparse_parent.lower())
            query_mock.assert_not_called()

    def test_query_errors_dll_missing_timeout_nonzero_and_unrecognized_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')

            dll_missing = subprocess.CompletedProcess(
                args=[str(exe), 'nv-profile'], returncode=0xC0000135, stdout='', stderr=''
            )
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia.subprocess, 'run', return_value=dll_missing):
                res_dll = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_dll.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertIn('visual c++', res_dll.lower())

            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia.subprocess, 'run',
                              side_effect=subprocess.TimeoutExpired(cmd=[str(exe), 'nv-profile'], timeout=15)):
                res_timeout = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_timeout.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertIn('timed out', res_timeout.lower())

            nonzero = subprocess.CompletedProcess(
                args=[str(exe), 'nv-profile'], returncode=2, stdout='', stderr='driver error'
            )
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia.subprocess, 'run', return_value=nonzero):
                res_nonzero = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_nonzero.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertIn('exited with code 2', res_nonzero.lower())

            junk = subprocess.CompletedProcess(
                args=[str(exe), 'nv-profile'], returncode=0, stdout='unexpected text', stderr=''
            )
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia.subprocess, 'run', return_value=junk):
                res_junk = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(res_junk.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertIn('unrecognized', res_junk.lower())

    def test_non_windows_fails_closed_as_unable_to_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            with patch.object(larp_nvidia.os, 'name', 'posix'):
                result = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(result.status, ShaderHeapStatus.UNABLE_TO_VERIFY)
            self.assertTrue(result.startswith('NVIDIA shader heap verification failed:'))

    def test_check_shader_heap_and_ensure_shader_heap_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, sha = _make_fake_larp(Path(tmp))
            gpu = larp_nvidia.GpuDetection('nvidia', 'NVIDIA GeForce RTX 3090', 24576, 'nvidia-smi')
            with patch.object(larp_nvidia, 'detect_nvidia_gpu', return_value=gpu), \
                 patch.object(larp_nvidia, 'query_nv_profile',
                              return_value=larp_nvidia.parse_nv_profile_output(GOOD_2048)):
                r1 = larp_nvidia.check_shader_heap(exe, sha)
                r2 = larp_nvidia.ensure_shader_heap(exe, sha)
            self.assertEqual(r1, r2)
            self.assertEqual(r1.status, r2.status)
            self.assertEqual(r1.target_mb, r2.target_mb)


if __name__ == '__main__':
    unittest.main()
