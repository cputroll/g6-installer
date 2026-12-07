"""Offline G6 + pinned LARP integration; no game, GPU profile, real config or subprocess launch."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import game_channel
import launcher
from larp_nvidia import ShaderHeapResult, ShaderHeapStatus
import larp_runtime
import larp_upstream as upstream
import runtime_channel


class LarpIntegration(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(contextlib.ExitStack())
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = runtime_channel.directory(self.folder, 'larp')
        self.game = self.folder / 'Game' / larp_runtime.GAME_EXE
        self.game.parent.mkdir()
        self.game.write_bytes(b'original, not executable')
        self.cnf = self.folder / 'runtimes/cnf/data/old-save.bin'
        self.cnf.parent.mkdir(parents=True)
        self.cnf.write_bytes(b'original save')
        self.supported = stack.enter_context(patch.object(upstream, 'supported', return_value=True))
        stack.enter_context(patch('larp_framegen.frame_generation_hint', return_value=Mock(auto_enable_dlss_fg=False)))
        stack.enter_context(patch.object(upstream, '_primary_display_size', return_value=(3840, 2160)))
        self.files = {'bin/larp.exe': b'not executable', 'bin/launch.ps1': b'not a script',
                      'bin/dlss/nvngx_dlss.dll': b'not a library', 'options.ini': b'stock\r\n'}
        for constant, member in [('EXE_SHA256', 'bin/larp.exe'), ('ADAPTER_SHA256', 'bin/launch.ps1'),
                                 ('DLSS_SHA256', 'bin/dlss/nvngx_dlss.dll')]:
            stack.enter_context(patch.object(upstream, constant, hashlib.sha256(self.files[member]).hexdigest()))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            for member, data in self.files.items(): z.writestr('Larp/' + member, data)
        self.zip = buf.getvalue()
        stack.enter_context(patch.object(upstream, 'SIZE', len(self.zip)))
        stack.enter_context(patch.object(upstream, 'ZIP_SHA256', hashlib.sha256(self.zip).hexdigest()))
        self.client = Mock()
        self.client.get.return_value.iter_content.side_effect = lambda **kw: iter([self.zip])

    def install(self):
        runtime_channel.install(self.folder, 'larp', self.client, None, None)

    def test_worker_runtime_only_and_reuse(self):
        worker = runpy.run_path(str(Path(__file__).with_name('Get-HeyListen.py')))['main']
        settings = self.root / 'data/7952987A/settings.ini'
        state = self.folder / 'local-state'
        args = ['worker', '--runtime-only', '--runtime', 'larp', '--game-dir', str(self.folder), '--no-pause']
        with (patch.object(sys, 'argv', args), patch.object(launcher, 'CONFIG', state / 'config.json'),
              patch.object(launcher, 'STATE_DIR', state), patch.dict(worker.__globals__, {
                  'ui_init': Mock(), 'say': Mock(), 'stream_session': lambda: contextlib.nullcontext(self.client),
                  'install_from_manifest': Mock(side_effect=AssertionError('game channel accessed'))}),
              patch.object(game_channel, 'fetch_bytes', side_effect=AssertionError('pointer accessed')),
              patch.object(larp_runtime, 'launch', side_effect=AssertionError('game started'))):
            self.assertEqual(worker(), 0)
            self.assertEqual(json.loads((state / 'config.json').read_bytes())['runtime'], 'larp')
            self.assertEqual(settings.read_text().splitlines(), ['[picture]', 'resolution = 3840x2160',
                             'upscaler = dlss', 'upscaler_mode = performance', 'frame_generation = off'])
            menu = settings.with_name('menu_style.ini')
            self.assertEqual(menu.read_text().splitlines(), ['display_mode = borderless'])
            self.assertEqual((self.root / 'game-dir.txt').read_text('utf-8-sig').strip(), str(self.game.parent))
            settings.write_bytes(b'previous user settings')
            menu.write_bytes(b'display_mode = windowed\n')
            (self.root / 'options.ini').write_bytes(b'previous user options')
            (settings.parent / 'save.bin').write_bytes(b'previous LARP save')
            self.assertEqual(worker(), 0)
        self.client.get.assert_called_once_with(upstream.URL, stream=True, timeout=(10, 90))
        self.assertEqual(settings.read_bytes(), b'previous user settings')
        self.assertEqual(menu.read_bytes(), b'display_mode = windowed\n')
        self.assertEqual((self.root / 'options.ini').read_bytes(), b'previous user options')
        self.assertEqual((settings.parent / 'save.bin').read_bytes(), b'previous LARP save')
        self.assertEqual(self.cnf.read_bytes(), b'original save')
        self.assertEqual(self.game.read_bytes(), b'original, not executable')

    def test_adapter_checks_profile_once_before_series_s(self):
        self.install()
        messages = []
        ready = ShaderHeapResult('Already configured', status=ShaderHeapStatus.ALREADY_READY)
        with patch('larp_nvidia.check_shader_heap', return_value=ready) as check, patch.object(larp_runtime.subprocess, 'Popen') as spawn:
            larp_runtime.launch(self.folder, 'larp', messages.append)
            check.assert_called_once_with(self.root / 'bin/larp.exe', upstream.EXE_SHA256)
            self.assertEqual(messages, ['Already configured'])
            self.assertEqual(spawn.call_args.args[0][-3:], ['-File', str(self.root / 'bin/launch.ps1'), '-SeriesS'])
            self.assertEqual(spawn.call_args.kwargs['cwd'], self.root)
            spawn.reset_mock(); check.reset_mock()
            check.return_value = ShaderHeapResult('Not ready', status=ShaderHeapStatus.NEEDS_ADMIN_SETUP)
            with self.assertRaisesRegex(OSError, 'administrator must configure'):
                larp_runtime.launch(self.folder, 'larp')
            check.assert_called_once(); spawn.assert_not_called(); check.reset_mock()
            (self.root / 'bin/larp.exe').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                larp_runtime.launch(self.folder, 'larp')
            check.assert_not_called(); spawn.assert_not_called()

    def test_gpu_choice_and_no_silent_wrong_build(self):
        self.assertEqual(runtime_channel.selected({}, self.folder), 'larp')
        self.assertEqual(runtime_channel.selected({'runtime': 'cnf'}, self.folder), 'cnf')
        self.supported.return_value = False
        self.assertEqual(runtime_channel.selected({}, self.folder), 'cnf')
        self.assertEqual(runtime_channel.selected({'runtime': 'larp'}, self.folder), 'cnf')
        with self.assertRaisesRegex(ValueError, 'requires an NVIDIA RTX'):
            self.install()
        self.client.get.assert_not_called()

    def test_invalid_zip_and_dll_do_not_commit(self):
        with patch.object(upstream, 'ZIP_SHA256', '0' * 64), self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.install()
        with patch.object(upstream, 'DLSS_SHA256', '0' * 64), self.assertRaisesRegex(ValueError, 'verification failed'):
            self.install()
        self.assertFalse(self.root.exists())
        self.assertFalse(any(p.is_dir() for p in self.root.parent.glob('.g6-larp-*')))
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, 'w') as z: z.writestr('Larp/../Game/title.exe', 'wrong')
            upstream.extract(archive, self.folder / 'staging')
        self.assertFalse((self.folder / 'Game/title.exe').exists())

    def test_play_queue_blocks_duplicate_while_permission_is_pending(self):
        with (patch.object(launcher.LauncherUI, 'check_updates'), patch.object(launcher, 'CONFIG', self.folder / 'absent'),
              patch.object(launcher, 'resolve_game_folder', return_value=self.folder)):
            ui = launcher.LauncherUI()
        with patch.object(launcher.threading, 'Thread') as thread:
            ui.start_play(); ui.start_play()
            thread.assert_called_once()
            self.assertEqual(ui.buttons(), [])
            self.assertEqual(ui.screen, 'progress')
        with patch.object(larp_runtime, 'launch', side_effect=OSError('profile not ready')), patch.object(launcher, 'log_message'):
            thread.call_args.kwargs['target']()
        ui.drain()
        self.assertEqual(ui.screen, 'error')
        self.assertEqual(ui.last_error, 'profile not ready')
        with patch.object(ui, 'start_operation') as download, patch.object(ui, 'start_play') as retry:
            ui.activate()
            retry.assert_called_once(); download.assert_not_called()


if __name__ == '__main__':
    unittest.main()
