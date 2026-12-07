"""Focused offline unit tests for src/larp_framegen.py (mocked DXGI; no downloads or host writes)."""
import hashlib
import os
import subprocess
import unittest
from unittest.mock import patch

import larp_framegen as fg
import larp_nvidia
import larp_upstream

NV = larp_nvidia.NVIDIA_VENDOR_ID
AMD = 0x1002
INTEL = 0x8086
SW_FLAG = larp_nvidia.DXGI_ADAPTER_FLAG_SOFTWARE
WARP = ('Microsoft Basic Render Driver', 0x1414, 0, SW_FLAG)


class PinnedSm86AssetsTest(unittest.TestCase):
    def test_v043_release_constants_are_pinned_and_well_formed(self):
        rel = fg.SM86_RELEASE
        self.assertEqual(rel.repo, 'sdli1995/dlssg_for_sm86')
        self.assertEqual(rel.tag, '0.4.3')
        self.assertEqual(
            rel.archive.url,
            'https://github.com/sdli1995/dlssg_for_sm86/releases/download/0.4.3/dlssg-release-0.4.3-x64.zip',
        )
        self.assertEqual(rel.archive.size, 145_625_189)
        self.assertEqual(
            rel.archive.sha256,
            'abc7ea3813d95558d6d46f5618145d35e413d897f61409e507e5ea951c009560',
        )
        self.assertEqual(rel.checksum_file.name, 'dlssg-release-0.4.3-x64.zip.sha256')
        self.assertEqual(rel.checksum_file.size, 95)
        self.assertEqual(
            rel.checksum_file.sha256,
            'b35c33ac8878041e2ac03aabe06924c5c66565afe001a2f8bec2d637d1eadf9e',
        )
        self.assertIn('version.dll', rel.core_members)
        self.assertIn('dlssg_sm86.ini', rel.core_members)
        self.assertIn('dlssg_sm86/backend/sm86_backend.dll', rel.core_members)
        self.assertIn('dlssg_sm86/kernels/fg_kernels.dll', rel.core_members)
        self.assertIn('dlssg_sm86/runtime/nvngx_dlssg.dll', rel.core_members)
        self.assertIn('alternatives/winmm.dll', rel.alternative_proxies)

        # Sibling 0.4.3-bugfix reference is also pinned with verified digest.
        bf = fg.SM86_RELEASE_0_4_3_BUGFIX
        self.assertEqual(bf.tag, '0.4.3-bugfix')
        self.assertEqual(bf.archive.size, 145_648_549)
        self.assertEqual(
            bf.archive.sha256,
            'e36771be0c5e49b63cd54532d6adcc99b285c1f8ab30cdcc8c2265f7e357aa44',
        )

    def test_verify_sha256_bytes_with_in_memory_fixture(self):
        fixture = b'tiny-sm86-fixture'
        good = hashlib.sha256(fixture).hexdigest()
        self.assertTrue(fg.verify_sha256_bytes(fixture, good))
        self.assertTrue(fg.verify_sha256_bytes(fixture, good.upper()))
        self.assertFalse(fg.verify_sha256_bytes(fixture, '0' * 64))
        self.assertFalse(fg.verify_sha256_bytes(fixture, 'not-a-digest'))
        self.assertFalse(fg.verify_sha256_bytes(b'other', good))

    def test_prerequisites_data_is_complete_and_unverified(self):
        by_key = {item.key: item for item in fg.SM86_PREREQUISITES}
        self.assertEqual(
            set(by_key),
            {'os', 'graphics_api', 'hags', 'driver', 'usage_scope', 'anti_cheat_risk'},
        )
        self.assertTrue(all(item.verified is False for item in fg.SM86_PREREQUISITES))
        self.assertIn('Windows 10/11 x64', by_key['os'].requirement)
        self.assertIn('D3D12', by_key['graphics_api'].requirement)
        self.assertIn('HAGS', by_key['hags'].requirement)
        self.assertIn('R580+', by_key['driver'].requirement)
        self.assertIn('CUDA 13', by_key['driver'].requirement)
        self.assertIn('single-player', by_key['usage_scope'].requirement.lower())
        self.assertIn('anti-cheat', by_key['anti_cheat_risk'].requirement.lower())


class Rtx30SeriesSm86CoverageTest(unittest.TestCase):
    def _run_hint(self, adapters):
        with (
            patch.object(os, 'name', 'nt'),
            patch.object(larp_nvidia, '_enumerate_dxgi_adapters', return_value=adapters),
            patch.object(subprocess, 'run', side_effect=AssertionError('subprocess.run forbidden')),
            patch.object(subprocess, 'Popen', side_effect=AssertionError('subprocess.Popen forbidden')),
        ):
            return fg.frame_generation_hint()

    def test_whole_rtx_30_series_sm86_models_and_vram_tiers(self):
        # Covers the whole SM 8.6 consumer family including 3080 10GB vs 12GB,
        # 3070, 3060, 3090, and additional 30-series cards (proving family rule).
        cases = [
            ('NVIDIA GeForce RTX 3090', 24_100, 2048, 'nv-profile --mb 2048'),
            ('NVIDIA GeForce RTX 3080 Ti', 12_080, 2048, 'nv-profile --mb 2048'),
            ('NVIDIA GeForce RTX 3080 12GB', 12_080, 2048, 'nv-profile --mb 2048'),
            ('NVIDIA GeForce RTX 3080', 10_068, 1024, 'nv-profile --mb 1024'),
            ('NVIDIA GeForce RTX 3070 Ti', 8_018, 1024, 'nv-profile --mb 1024'),
            ('NVIDIA GeForce RTX 3070', 8_018, 1024, 'nv-profile --mb 1024'),
            ('NVIDIA GeForce RTX 3060 Ti', 8_032, 1024, 'nv-profile --mb 1024'),
            ('NVIDIA GeForce RTX 3060', 12_115, 2048, 'nv-profile --mb 2048'),
            ('NVIDIA GeForce RTX 3060 Laptop GPU', 8_032, 1024, 'nv-profile --mb 1024'),
            ('NVIDIA GeForce RTX 3050', 8_032, 1024, 'nv-profile --mb 1024'),
            ('NVIDIA GeForce RTX 3050 6GB', 5_980, None, None),
        ]
        for gpu_name, vram_mib, expected_mb, expected_args in cases:
            with self.subTest(gpu=gpu_name, vram_mib=vram_mib):
                hint = self._run_hint([(gpu_name, NV, vram_mib, 0), WARP])
                self.assertIsInstance(hint, str)
                self.assertEqual(hint.status, fg.FrameGenStatus.SM86_AUTO_DLSS_FG)
                self.assertEqual(hint.family, fg.RtxFamily.RTX_30)
                self.assertEqual(hint.architecture, 'sm_86')
                self.assertTrue(hint.auto_enable_dlss_fg)
                self.assertTrue(hint.ngx_path_enabled)
                self.assertTrue(hint.dlss_sr_supported)
                self.assertFalse(hint.native_dlss_fg_eligible)
                self.assertIs(hint.sm86_release, fg.SM86_RELEASE)
                self.assertEqual(hint.prerequisites, fg.SM86_PREREQUISITES)
                self.assertFalse(hint.prerequisites_verified)
                self.assertEqual(hint.vram_mib, vram_mib)
                self.assertEqual(hint.shader_heap_mb, expected_mb)
                self.assertEqual(hint.shader_heap_args, expected_args)
                self.assertEqual(hint.shader_heap_tier.target_mb, expected_mb)
                self.assertEqual(hint.shader_heap_tier.recommended_args, expected_args)
                self.assertIn('SM 8.6', hint)
                self.assertIn('NGX', hint)

    def test_hybrid_igpu_plus_rtx_3080_10gb(self):
        hint = self._run_hint([
            ('AMD Radeon(TM) Graphics', AMD, 512, 0),
            ('NVIDIA GeForce RTX 3080', NV, 10_068, 0),
            WARP,
        ])
        self.assertEqual(hint.status, fg.FrameGenStatus.SM86_AUTO_DLSS_FG)
        self.assertEqual(hint.family, fg.RtxFamily.RTX_30)
        self.assertEqual(hint.architecture, 'sm_86')
        self.assertEqual(hint.shader_heap_mb, 1024)
        self.assertEqual(hint.shader_heap_args, 'nv-profile --mb 1024')


class OtherFamiliesAndFailClosedTest(unittest.TestCase):
    def _run_hint(self, adapters):
        with (
            patch.object(os, 'name', 'nt'),
            patch.object(larp_nvidia, '_enumerate_dxgi_adapters', return_value=adapters),
        ):
            return fg.frame_generation_hint()

    def test_rtx_20_series_uses_fsr_f10_guidance_and_no_auto_enable(self):
        for gpu_name, vram_mib, expected_mb in (
            ('NVIDIA GeForce RTX 2060', 5_980, None),
            ('NVIDIA GeForce RTX 2080 SUPER', 8_010, 1024),
            ('NVIDIA GeForce RTX 2080 Ti', 11_264, 2048),
        ):
            with self.subTest(gpu=gpu_name):
                hint = self._run_hint([(gpu_name, NV, vram_mib, 0), WARP])
                self.assertEqual(hint.status, fg.FrameGenStatus.FSR_F10_OPT_IN)
                self.assertEqual(hint.family, fg.RtxFamily.RTX_20)
                self.assertEqual(hint.architecture, 'sm_75')
                self.assertFalse(hint.auto_enable_dlss_fg)
                self.assertFalse(hint.ngx_path_enabled)
                self.assertTrue(hint.dlss_sr_supported)
                self.assertFalse(hint.native_dlss_fg_eligible)
                self.assertIsNone(hint.sm86_release)
                self.assertEqual(hint.prerequisites, ())
                self.assertEqual(hint.shader_heap_mb, expected_mb)
                self.assertIn('unavailable', hint.lower())
                self.assertIn('FSR 3.1 2x', hint)
                self.assertIn('F10', hint)

    def test_rtx_40_series_stays_opt_in_with_native_fg_eligibility(self):
        for gpu_name, vram_mib, expected_family, expected_arch, expected_mb in (
            ('NVIDIA GeForce RTX 4060', 7_950, fg.RtxFamily.RTX_40, 'sm_89', 1024),
            ('NVIDIA GeForce RTX 4090', 24_142, fg.RtxFamily.RTX_40, 'sm_89', 2048),
        ):
            with self.subTest(gpu=gpu_name):
                hint = self._run_hint([(gpu_name, NV, vram_mib, 0), WARP])
                self.assertEqual(hint.status, fg.FrameGenStatus.NATIVE_DLSS_FG_OPT_IN)
                self.assertEqual(hint.family, expected_family)
                self.assertEqual(hint.architecture, expected_arch)
                self.assertFalse(hint.auto_enable_dlss_fg)
                self.assertFalse(hint.ngx_path_enabled)
                self.assertTrue(hint.dlss_sr_supported)
                self.assertTrue(hint.native_dlss_fg_eligible)
                self.assertIsNone(hint.sm86_release)
                self.assertEqual(hint.prerequisites, ())
                self.assertEqual(hint.shader_heap_mb, expected_mb)
                self.assertIn('off by default', hint.lower())
                self.assertIn('if listed in the F10 menu', hint)

    def test_rtx_50_series_auto_enables_native_fg_without_sm86(self):
        for gpu_name, vram_mib in (('NVIDIA GeForce RTX 5080', 16_303), ('NVIDIA GeForce RTX 5090', 32_607)):
            with self.subTest(gpu=gpu_name):
                hint = self._run_hint([(gpu_name, NV, vram_mib, 0), WARP])
                self.assertEqual(hint.status, fg.FrameGenStatus.NATIVE_AUTO_DLSS_FG)
                self.assertEqual(hint.family, fg.RtxFamily.RTX_50)
                self.assertEqual(hint.architecture, 'sm_120')
                self.assertTrue(hint.auto_enable_dlss_fg)
                self.assertFalse(hint.ngx_path_enabled)
                self.assertTrue(hint.dlss_sr_supported)
                self.assertTrue(hint.native_dlss_fg_eligible)
                self.assertIsNone(hint.sm86_release)
                self.assertEqual(hint.prerequisites, ())
                self.assertEqual(hint.shader_heap_mb, 2048)
                self.assertIn('native DLSS Frame Generation is enabled by default', hint)

    def test_amd_only_and_intel_only_fail_closed(self):
        for adapters in (
            [('AMD Radeon RX 7900 XTX', AMD, 24_500, 0), WARP],
            [('Intel(R) Arc(TM) A770 Graphics', INTEL, 16_200, 0), WARP],
            [('NVIDIA GeForce GTX 1080 Ti', NV, 11_100, 0), WARP],
        ):
            with self.subTest(adapters=adapters):
                hint = self._run_hint(adapters)
                self.assertEqual(hint.status, fg.FrameGenStatus.OFF_UNKNOWN)
                self.assertEqual(hint.family, fg.RtxFamily.UNSUPPORTED)
                self.assertIsNone(hint.architecture)
                self.assertFalse(hint.auto_enable_dlss_fg)
                self.assertFalse(hint.native_dlss_fg_eligible)
                self.assertFalse(hint.dlss_sr_supported)
                self.assertIsNone(hint.sm86_release)
                self.assertIsNone(hint.shader_heap_mb)
                self.assertNotIn('native DLSS', hint)

    def test_unknown_workstation_and_mixed_ambiguous_nvidia_fail_closed(self):
        unknown_cases = [
            [],
            [WARP],
            [('NVIDIA Graphics Device', NV, 12_288, 0)],
            [('Quadro RTX 4000', NV, 8_192, 0)],
            [('NVIDIA RTX 4000 Ada Generation', NV, 20_480, 0)],
            [('NVIDIA RTX A5000', NV, 24_576, 0)],
            [('NVIDIA TITAN RTX', NV, 24_576, 0)],
            [('NVIDIA GeForce RTX 6090', NV, 32_768, 0)],
            [('NVIDIA GeForce RTX 3090', NV, 24_100, SW_FLAG)],
        ]
        for adapters in unknown_cases:
            with self.subTest(unknown=adapters):
                hint = self._run_hint(adapters)
                self.assertEqual(hint.status, fg.FrameGenStatus.OFF_UNKNOWN)
                self.assertEqual(hint.family, fg.RtxFamily.UNKNOWN)
                self.assertFalse(hint.auto_enable_dlss_fg)
                self.assertFalse(hint.native_dlss_fg_eligible)
                self.assertIsNone(hint.shader_heap_mb)

        ambiguous_cases = [
            [('NVIDIA GeForce RTX 3090', NV, 24_100, 0), ('NVIDIA GeForce RTX 4090', NV, 24_142, 0)],
            [('NVIDIA GeForce RTX 3080', NV, 10_068, 0), ('NVIDIA GeForce GTX 1080 Ti', NV, 11_100, 0)],
            [('NVIDIA GeForce RTX 3070', NV, 8_018, 0), ('NVIDIA Graphics Device', NV, 8_192, 0)],
            [('NVIDIA GeForce RTX 3090 / RTX 4090', NV, 24_100, 0)],
        ]
        for adapters in ambiguous_cases:
            with self.subTest(ambiguous=adapters):
                hint = self._run_hint(adapters)
                self.assertEqual(hint.status, fg.FrameGenStatus.OFF_UNKNOWN)
                self.assertEqual(hint.family, fg.RtxFamily.AMBIGUOUS)
                self.assertFalse(hint.auto_enable_dlss_fg)
                self.assertFalse(hint.native_dlss_fg_eligible)
                self.assertIsNone(hint.shader_heap_mb)

    def test_dxgi_error_and_non_windows_fail_closed(self):
        with (
            patch.object(os, 'name', 'nt'),
            patch.object(larp_nvidia, '_enumerate_dxgi_adapters', side_effect=OSError('dxgi failed')),
        ):
            hint = fg.frame_generation_hint()
        self.assertEqual(hint.status, fg.FrameGenStatus.OFF_UNKNOWN)
        self.assertEqual(hint.family, fg.RtxFamily.UNKNOWN)
        self.assertFalse(hint.auto_enable_dlss_fg)
        self.assertIsNone(hint.shader_heap_mb)

        with patch.object(os, 'name', 'posix'):
            hint_posix = fg.frame_generation_hint()
        self.assertEqual(hint_posix.status, fg.FrameGenStatus.OFF_UNKNOWN)
        self.assertEqual(hint_posix.family, fg.RtxFamily.UNKNOWN)
        self.assertFalse(hint_posix.auto_enable_dlss_fg)

    def test_dlss_super_resolution_defaults_remain_unchanged(self):
        self.assertIn('upscaler = dlss\n', larp_upstream.PICTURE_DEFAULTS)
        self.assertIn('upscaler_mode = performance\n', larp_upstream.PICTURE_DEFAULTS)
        self.assertIn('frame_generation = off\n', larp_upstream.PICTURE_DEFAULTS)


if __name__ == '__main__':
    unittest.main()
