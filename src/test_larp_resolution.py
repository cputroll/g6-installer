"""Fresh-only monitor defaults, with a simulated display API and temporary INIs."""
import ctypes
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import larp_upstream as upstream


class LarpResolution(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.ini = self.root / 'data/7952987A/settings.ini'
        self.menu = self.root / 'data/7952987A/menu_style.ini'

    def test_exact_and_fallback_defaults(self):
        for size, resolution in [((3840, 2160), '3840x2160'), ((2560, 1440), '2560x1440'),
                                 ((1920, 1080), '1920x1080'), ((1664, 936), '1664x936'),
                                 ((1280, 720), '1280x720'), ((3440, 1440), None),
                                 ((2560, 1080), None), ((3840, 1600), None), ((1366, 768), None),
                                 ((1080, 1920), None), (None, None)]:
            with self.subTest(size=size), patch.object(upstream, '_primary_display_size', return_value=size):
                upstream.initial_settings(self.root)
                lines = ['[picture]'] + ([f'resolution = {resolution}'] if resolution else [])
                self.assertEqual(self.ini.read_text().splitlines(), lines + [
                    'upscaler = dlss', 'upscaler_mode = performance', 'frame_generation = off'])
                self.assertEqual(self.menu.read_text().splitlines(), ['display_mode = borderless'])
                self.ini.unlink()
                self.menu.unlink()

    def test_preserves_existing_ini_without_resolution(self):
        self.ini.parent.mkdir(parents=True)
        original = b'\xef\xbb\xbf[picture]\r\nupscaler = off\r\n; user choice\r\n'
        original_menu = b'display_mode = windowed\r\n'
        self.ini.write_bytes(original)
        self.menu.write_bytes(original_menu)
        with patch.object(upstream, '_primary_display_size') as query:
            upstream.initial_settings(self.root)
            query.assert_not_called()
        self.assertEqual(self.ini.read_bytes(), original)
        self.assertEqual(self.menu.read_bytes(), original_menu)

    def test_primary_current_mode_and_query_failure(self):
        devices = [SimpleNamespace(name='secondary', flags=1), SimpleNamespace(name='primary', flags=5)]
        api = Mock()
        def current(name, index, ptr):
            self.assertEqual((name, index), ('primary', -1))
            mode = ctypes.cast(ptr, ctypes.POINTER(upstream._DisplayMode)).contents
            self.assertEqual(mode.size, ctypes.sizeof(mode))
            if os.name == 'nt':
                self.assertEqual((mode.size, type(mode).width.offset, type(mode).height.offset), (220, 172, 176))
            mode.width, mode.height = 3840, 2160
            return 1

        api.user32.EnumDisplaySettingsW.side_effect = current
        with (patch.object(upstream, '_display_devices', return_value=devices) as enum,
              patch.object(ctypes, 'windll', api, create=True)):
            self.assertEqual(upstream._primary_display_size(), (3840, 2160))
            api.user32.EnumDisplaySettingsW.side_effect = None
            api.user32.EnumDisplaySettingsW.return_value = 0
            self.assertIsNone(upstream._primary_display_size())
            api.user32.EnumDisplaySettingsW.side_effect = OSError('unavailable')
            self.assertIsNone(upstream._primary_display_size())
            enum.return_value = devices[:1]
            api.user32.EnumDisplaySettingsW.reset_mock()
            self.assertIsNone(upstream._primary_display_size())
            api.user32.EnumDisplaySettingsW.assert_not_called()
