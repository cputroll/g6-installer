"""Offline settings guide tests: no downloads, game launches or driver changes."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import launcher
import larp_upstream


class FramegenGuide(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with (patch.object(launcher, 'CONFIG', self.folder / 'config.json'),
              patch.object(launcher, 'resolve_game_folder', return_value=self.folder),
              patch.object(launcher.LauncherUI, 'check_updates'),
              patch.object(larp_upstream, 'supported', return_value=True)):
            self.ui = launcher.LauncherUI()
        self.ui.config['runtime'] = 'larp'
        self.ui.set_screen('settings')
        self.module = Mock()
        self.enterContext(patch.dict(sys.modules, larp_framegen=self.module))

    def open_guide(self):
        self.ui.focus = self.ui.buttons().index('Frame generation guide')
        with patch.object(launcher.threading, 'Thread') as thread:
            self.ui.activate()
            self.assertEqual(self.ui.screen, 'framegen')
            thread.return_value.start.assert_called_once()
            self.module.frame_generation_hint.assert_not_called()
            thread.call_args.kwargs['target']()
        self.ui.events.publish('status', 'unrelated update status')
        self.ui.drain()
        painter = Mock()
        painter.wrap.side_effect = lambda role, text, width, limit: [text]
        with patch.object(self.ui, 'draw_rows'), patch.object(self.ui, 'draw_hints'):
            self.ui.draw_panel(painter, 0)
        self.assertIn('anti-cheat', next(c.args[1] for c in painter.text.call_args_list if c.args[0] == 'caption'))
        return next(c.args[1] for c in painter.text.call_args_list if c.args[0] == 'body')

    def test_guidance_visible_and_existing_settings_untouched(self):
        root = launcher.runtime_channel.directory(self.folder, 'larp')
        with patch.object(larp_upstream, '_primary_display_size', return_value=(1920, 1080)):
            larp_upstream.initial_settings(root)
        ini = root / 'data/7952987A/settings.ini'
        self.assertEqual(ini.read_text().splitlines(), ['[picture]', 'resolution = 1920x1080',
                         'upscaler = dlss', 'upscaler_mode = performance', 'frame_generation = off'])
        original = b'; customized\r\n[picture]\r\nupscaler = off\r\n'
        ini.write_bytes(original)
        self.module.frame_generation_hint.return_value = 'In F10 choose FSR 2× only if listed; otherwise leave it off.'
        self.assertEqual(self.open_guide(), self.module.frame_generation_hint.return_value)
        self.ui.activate()
        self.assertEqual(self.ui.screen, 'settings')
        self.assertEqual(ini.read_bytes(), original)
        self.assertFalse((self.folder / 'config.json').exists())

    def test_unavailable_detector_safe_hint_and_no_cnf_entry(self):
        self.module.frame_generation_hint.side_effect = OSError('unavailable')
        self.assertIn('Leave frame generation off', self.open_guide())
        self.ui.action('back')
        self.assertEqual(self.ui.screen, 'settings')
        self.ui.config['runtime'] = 'cnf'
        self.assertNotIn('Frame generation guide', self.ui.buttons())
