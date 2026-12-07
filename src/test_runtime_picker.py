"""Offline Settings → Runtime tests. Never run a game, downloader, or driver setup."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import launcher
import larp_framegen


class RuntimePicker(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.folder / 'launcher.json'
        self.enterContext(patch.object(launcher, 'CONFIG', self.config))
        self.enterContext(patch.object(launcher, 'STATE_DIR', self.folder))
        self.enterContext(patch.object(launcher, 'resolve_game_folder', return_value=self.folder))
        self.enterContext(patch.object(launcher.LauncherUI, 'check_updates'))
        self.supported = self.enterContext(patch.object(launcher.larp_upstream, 'supported', return_value=True))
        self.detect = self.enterContext(patch.object(larp_framegen, 'detect_rtx_capability'))

    def touch(self, relative):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def toggle(self, ui):
        ui.set_screen('settings')
        ui.focus = next(i for i, label in enumerate(ui.buttons()) if label.startswith('Runtime:'))
        ui.action('accept')

    def test_fresh_install_family_defaults(self):
        for family in larp_framegen.RtxFamily:
            with self.subTest(family=family):
                self.detect.return_value.family = family
                ui = launcher.LauncherUI()
                self.assertEqual(ui.config['runtime'], 'larp' if family == larp_framegen.RtxFamily.RTX_30 else 'cnf')

    def test_both_installed_toggles_persists_and_routes_play(self):
        self.touch('Game/' + launcher.GAME_EXE)
        self.touch('runtimes/cnf/bin/larp.exe')
        for f in ('bin/larp.exe', 'bin/launch.ps1', 'bin/dlss/nvngx_dlss.dll', 'game-dir.txt'):
            self.touch('runtimes/larp-1.2.0/' + f)
        ui = launcher.LauncherUI()
        self.assertEqual(ui.config['runtime'], 'cnf')  # Pre-picker CNF install.
        for name, label in [('larp', 'LARP v1.2.0 (official)'), ('cnf', 'CNF')]:
            self.toggle(ui)
            self.assertEqual(ui.row_spec(ui.buttons()[ui.focus]), ('Runtime', label, None))
            self.assertEqual(json.loads(self.config.read_text())['runtime'], name)
            ui = launcher.LauncherUI()
            self.assertEqual(ui.buttons()[0], 'Play')
            with (patch.object(launcher.threading, 'Thread') as thread,
                  patch.object(launcher.larp_runtime, 'launch') as launch):
                ui.activate()
                thread.call_args.kwargs['target']()
                self.assertEqual(launch.call_args.args, (self.folder, name))
            ui = launcher.LauncherUI()

    def test_missing_selection_uses_runtime_only_setup_even_if_other_target_exists(self):
        self.touch('Game/' + launcher.GAME_EXE)
        self.touch('runtimes/cnf/bin/larp.exe')
        ui = launcher.LauncherUI()
        with patch.object(launcher.threading, 'Thread') as thread:
            self.toggle(ui)
            self.assertEqual(ui.screen, 'progress')
            self.assertEqual(thread.call_args.kwargs['args'][1], ['--no-self-update', '--game-dir',
                             str(self.folder), '--runtime-only', '--runtime', 'larp'])
        self.assertEqual(json.loads(self.config.read_text())['runtime'], 'larp')
        self.supported.return_value = False
        ui = launcher.LauncherUI()
        self.assertEqual(ui.config['runtime'], 'larp')  # Never silently fall back on restart.
        self.assertNotIn('Play', ui.buttons())

    def test_removed_ready_target_routes_play_to_setup_not_launch(self):
        self.touch('Game/' + launcher.GAME_EXE)
        exe = self.touch('runtimes/cnf/bin/larp.exe')
        ui = launcher.LauncherUI()
        ui.set_screen('main')
        exe.unlink()
        with patch.object(ui, 'start_operation') as setup, patch.object(ui, 'start_play') as play:
            ui.activate()
            setup.assert_called_once_with(runtime_only='cnf')
            play.assert_not_called()

    def test_rejected_switch_keeps_runtime(self):
        ui = launcher.LauncherUI()
        for state, supported, reason in [(launcher.State.PLAYING, True, 'Quit the game'),
                                         (launcher.State.NOT_INSTALLED, False, 'needs NVIDIA RTX')]:
            ui.state, self.supported.return_value = state, supported
            self.toggle(ui)
            self.assertIn(reason, ui.status)
            self.assertEqual(ui.config['runtime'], 'cnf')
            self.assertFalse(self.config.exists())
