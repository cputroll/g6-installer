from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import launcher
import larp_upstream as upstream


class LiveRuntimeSettings(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.ui = launcher.LauncherUI.__new__(launcher.LauncherUI)
        self.ui.folder, self.ui.config = self.folder, {'runtime':'larp'}
        self.ui.state = launcher.State.READY
        root = launcher.runtime_channel.directory(self.folder, 'larp')
        self.picture = root / upstream.larp_sm86.SETTINGS
        self.picture.parent.mkdir(parents=True)
        self.menu = self.picture.with_name('menu_style.ini')
        self.menu.write_bytes(b'display_mode = windowed\r\nconsole = series-x\r\n')
        self.baseline = ('\r\n'.join(upstream._OLD_BASELINE) + '\r\n').encode()
        self.enterContext(patch.object(launcher.larp_runtime, 'target', return_value=True))
        self.enterContext(patch.object(upstream, '_primary_display_size', return_value=(3840,2160)))

    def test_only_untouched_old_baseline_migrated_and_panel_reads_native_values(self):
        self.picture.write_bytes(self.baseline)
        menu = self.menu.read_bytes()
        self.ui.open_runtime_group('Display')
        self.assertIn('Resolution: 3840x2160', self.ui.runtime_labels)
        self.assertIn('Console profile: Series X', self.ui.runtime_labels)
        repaired = self.picture.read_bytes()
        self.ui.open_runtime_group('Performance')
        self.assertEqual(self.picture.read_bytes(), repaired)
        self.assertEqual(self.menu.read_bytes(), menu)
        self.assertIn('Upscaler: DLSS', self.ui.runtime_labels)
        self.assertIn('Upscaler quality: Performance', self.ui.runtime_labels)
        custom = self.baseline + b'gamma = 16\r\n'
        self.picture.write_bytes(custom)
        self.ui.open_runtime_group('Display')
        self.assertEqual(self.picture.read_bytes(), custom)
        self.assertIn('Resolution: 1920x1080', self.ui.runtime_labels)

    def test_home_reflects_selected_native_console_or_runtime_specific_default(self):
        self.assertEqual(self.ui.ready_subtitle(), 'Ready to play — LARP, Series X mode')
        self.menu.unlink()
        self.ui.set_screen('main')
        self.assertEqual(self.ui.ready_subtitle(), 'Ready to play — LARP, Series S mode')
        self.ui.config['runtime'] = 'cnf'
        self.assertEqual(self.ui.ready_subtitle(), 'Ready to play — CNF, Series X mode')
        self.ui.config['runtime_options'] = {'cnf':{'console':'series-s'}}
        self.ui.set_screen('main')
        self.assertEqual(self.ui.ready_subtitle(), 'Ready to play — CNF, Series S mode')
