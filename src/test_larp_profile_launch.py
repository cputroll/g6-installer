"""Offline launch decisions: no game process or real NVIDIA settings."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from larp_nvidia import ShaderHeapResult, ShaderHeapStatus
import larp_runtime as runtime


class ProfileLaunch(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.game = self.folder / 'Game' / runtime.GAME_EXE
        self.game.parent.mkdir()
        self.game.touch()
        self.root = self.folder / 'runtimes/larp'
        self.exe = self.root / 'bin/larp.exe'
        self.enterContext(patch.object(runtime, 'target', return_value=self.exe))
        self.enterContext(patch.object(runtime.larp_upstream, 'supported', return_value=True))
        self.enterContext(patch.object(runtime.larp_upstream, 'check_game_dir'))
        self.enterContext(patch.object(runtime.larp_upstream, 'verify', return_value=self.exe))
        self.check = self.enterContext(patch('larp_nvidia.check_shader_heap'))
        self.spawn = self.enterContext(patch.object(runtime.subprocess, 'Popen'))

    def test_ready_and_not_needed_use_same_stock_series_s_command(self):
        for state in (ShaderHeapStatus.ALREADY_READY, ShaderHeapStatus.NOT_NEEDED):
            with self.subTest(state=state):
                self.check.return_value = ShaderHeapResult('Profile checked.', status=state)
                self.assertIs(runtime.launch(self.folder, 'larp'), self.spawn.return_value)
                self.check.assert_called_once_with(self.exe, runtime.larp_upstream.EXE_SHA256)
                ps = Path(runtime.os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
                self.spawn.assert_called_once_with([str(ps), '-NoProfile', '-ExecutionPolicy', 'Bypass',
                    '-File', str(self.root / 'bin/launch.ps1'), '-SeriesS'], cwd=self.root,
                    creationflags=getattr(runtime.subprocess, 'CREATE_NO_WINDOW', 0))
                self.check.reset_mock(); self.spawn.reset_mock()

    def test_blocked_statuses_never_offer_elevation_or_spawn(self):
        for state, explanation in ((ShaderHeapStatus.NEEDS_ADMIN_SETUP, 'administrator must configure'),
                                   (ShaderHeapStatus.UNABLE_TO_VERIFY, 'could not verify')):
            with self.subTest(state=state):
                self.check.return_value = ShaderHeapResult('Run larp.exe as administrator.', status=state)
                messages = []
                with self.assertRaisesRegex(OSError, explanation) as error:
                    runtime.launch(self.folder, 'larp', messages.append)
                self.assertEqual(messages, [str(error.exception)])
                self.assertIn('Game not started.', messages[0])
                self.assertNotIn('larp.exe', messages[0])
                self.check.assert_called_once_with(self.exe, runtime.larp_upstream.EXE_SHA256)
                self.spawn.assert_not_called()
                self.check.reset_mock()

    def test_cnf_bypasses_profile_check(self):
        exe = self.folder / 'cnf.exe'
        with patch.object(runtime, 'target', return_value=exe):
            runtime.launch(self.folder, 'cnf')
        self.check.assert_not_called()
        self.spawn.assert_called_once_with([str(exe), 'run', str(self.game), '--execute'], cwd=exe.parent)
