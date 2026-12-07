"""Install real-layout miniature archives in temporary directories; run no renderer or drivers."""
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

import larp_framegen as fg
import larp_sm86 as sm
import larp_upstream as upstream
import runtime_channel


def packed(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class Sm86Install(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.game = self.folder / 'Game'
        self.game.mkdir()
        (self.game / 'game_scarlett_master.exe').touch()
        self.manifest = self.game / 'MicrosoftGame.Config'
        self.manifest.write_text('<Game><TitleId>7952987A</TitleId><ExecutableList>'
                                 '<Executable Name="game_scarlett_master.exe"/></ExecutableList></Game>')
        self.name, self.vram, self.vendor = 'NVIDIA GeForce RTX 3080', 10240, 0x10de
        self.driver, self.hags, self.ddi = '32.0.15.8180', 'True', '12'
        self.windows = self.enterContext(patch.object(sm, 'windows_x64', return_value=True))
        self.enterContext(patch.object(sm.larp_nvidia, '_system32_dir', return_value=self.folder))
        self.probe = self.enterContext(patch.object(sm.subprocess, 'run', side_effect=self.dxdiag))
        self.enterContext(patch.object(fg, 'frame_generation_hint', side_effect=self.hint))
        self.enterContext(patch.object(upstream, 'supported', return_value=True))
        self.enterContext(patch.object(upstream, '_primary_display_size', return_value=(1920, 1080)))
        self.stock = {'Larp/bin/larp.exe': b'fixture', 'Larp/bin/launch.ps1': b'not a script',
                      'Larp/bin/dlss/nvngx_dlss.dll': b'stock SR', 'Larp/bin/dlss/nvngx_dlssg.dll': b'stock FG'}
        for k, n in [('EXE_SHA256', 'larp.exe'), ('ADAPTER_SHA256', 'launch.ps1'),
                     ('DLSS_SHA256', 'dlss/nvngx_dlss.dll')]:
            self.enterContext(patch.object(upstream, k, hashlib.sha256(self.stock['Larp/bin/' + n]).hexdigest()))
        self.files = {n: n.encode() for n in fg.SM86_CORE_MEMBERS + fg.SM86_OPTIONAL_MEMBERS +
                      fg.SM86_ALTERNATIVE_PROXY_MEMBERS}
        self.blob = packed(self.files)
        asset = replace(fg.SM86_RELEASE.archive, sha256=hashlib.sha256(self.blob).hexdigest(), size=len(self.blob))
        self.enterContext(patch.object(fg, 'SM86_RELEASE', replace(fg.SM86_RELEASE, archive=asset)))
        self.client = Mock()
        self.client.get.side_effect = self.get
        self.root = runtime_channel.directory(self.folder, 'larp')

    def dxdiag(self, args, **kwargs):
        self.assertEqual(Path(args[0]).name, 'dxdiag.exe')
        self.assertLessEqual(kwargs['timeout'], 60)
        Path(args[-1]).write_text('<DxDiag><DisplayDevices><DisplayDevice><CardName>' + self.name + '</CardName>'
            '<VendorID>0x10DE</VendorID><DDIVersion>' + self.ddi + '</DDIVersion><HardwareSchedulingAttributes>'
            'DriverSupportState:Stable Enabled:' + self.hags + '</HardwareSchedulingAttributes><DriverVersion>'
            + self.driver + '</DriverVersion></DisplayDevice></DisplayDevices></DxDiag>')

    def hint(self):
        if self.name == 'RTX 5090':
            return SimpleNamespace(auto_enable_dlss_fg=True, family=fg.RtxFamily.RTX_50, sm86_release=None,
                                   gpu_names=(self.name,), shader_heap_tier=None)
        return fg.build_frame_generation_hint(fg.capability_from_adapters([(self.name, self.vendor, self.vram, 0)]))

    def get(self, url, *, stream, timeout):
        self.assertTrue(stream)
        self.assertLessEqual(timeout[1], 90)
        if url == upstream.URL:
            blob = self.larp_blob
        else:
            self.assertEqual(url, fg.SM86_RELEASE.archive.url)
            blob = self.blob
        response = Mock()
        response.iter_content.return_value = [blob]
        return response

    def install(self):
        self.larp_blob = packed(self.stock)
        with (patch.object(upstream, 'SIZE', len(self.larp_blob)),
              patch.object(upstream, 'ZIP_SHA256', hashlib.sha256(self.larp_blob).hexdigest())):
            return upstream.install(self.folder, self.root, self.client, False)

    def assert_on(self, tier):
        result = self.install()
        self.assertIn('2x', result)
        self.assertIn(f'{tier} MB', result)
        self.assertIn('anti-cheat', result)
        self.assertEqual((self.root / sm.SETTINGS).read_text().splitlines(), ['[picture]', 'resolution = 1920x1080',
            'upscaler = dlss', 'upscaler_mode = performance', 'frame_generation = 2x', 'frame_generator = dlss'])
        for n in self.files:
            if n.startswith('dlssg_sm86/') or n == 'dlssg_sm86.ini':
                self.assertEqual((self.root / 'bin' / n).read_bytes(), n.encode())
        self.assertEqual((self.root / 'bin/winmm.dll').read_bytes(), sm.PROXY.encode())
        self.assertFalse((self.root / 'bin/version.dll').exists())
        self.assertFalse((self.root / 'bin/alternatives').exists())
        self.assertEqual((self.root / 'bin/dlss/nvngx_dlssg.dll').read_bytes(), b'stock FG')
        self.assertEqual(json.loads((self.root / sm.RECEIPT).read_text())['archive_sha256'], fg.SM86_RELEASE.archive.sha256)
        self.assertIn('set to 2x', sm.guide(self.root, self.hint()))

    def test_3080_10gb(self):
        self.assert_on(1024)

    def test_3080_12gb(self):
        self.vram = 12288
        self.assert_on(2048)

    def test_3090_reuse_and_customized_files(self):
        self.name, self.vram = 'NVIDIA GeForce RTX 3090', 24576
        self.assert_on(2048)
        self.client.get.reset_mock()
        ini = self.root / sm.SETTINGS
        ini.write_bytes(b'user settings')
        self.assertIsNone(self.install())
        proxy = self.root / 'bin/winmm.dll'
        proxy.write_bytes(b'changed')
        self.assertIn('left unchanged', self.install())
        self.client.get.assert_not_called()
        self.assertEqual(ini.read_bytes(), b'user settings')
        self.assertEqual(proxy.read_bytes(), b'changed')

    def assert_off(self, reason, requests=1):
        self.assertIn(reason, self.install())
        self.assertIn('frame_generation = off', (self.root / sm.SETTINGS).read_text())
        self.assertNotIn('frame_generator', (self.root / sm.SETTINGS).read_text())
        self.assertFalse((self.root / 'bin/dlssg_sm86.ini').exists())
        self.assertFalse((self.root / 'bin/dlssg_sm86').exists())
        self.assertEqual(self.client.get.call_count, requests)
        self.assertIn(reason, sm.guide(self.root, self.hint()))

    def test_same_size_bad_hash(self):
        self.blob = bytes([self.blob[0] ^ 1]) + self.blob[1:]
        self.assert_off('SHA-256', 2)
        self.assertFalse((self.root / 'bin/winmm.dll').exists())

    def test_collision_refused(self):
        self.stock['Larp/bin/winmm.dll'] = b'existing'
        self.assert_off('conflict')
        self.assertEqual((self.root / 'bin/winmm.dll').read_bytes(), b'existing')

    def test_hags_off(self):
        self.hags = 'False'
        self.assert_off('HAGS is off')

    def test_driver_old(self):
        self.driver = '32.0.15.7942'
        self.assert_off('R580')

    def test_not_d3d12(self):
        self.ddi = '11'
        self.assert_off('Direct3D 12')

    def test_unknown_title(self):
        self.manifest.unlink()
        self.assert_off('offline single-player Xbox title')
        self.probe.assert_not_called()

    def test_os_unverified(self):
        self.windows.return_value = False
        self.assert_off('Windows 10 or 11 x64')
        self.probe.assert_not_called()

    def test_existing_profile(self):
        self.stock['Larp/' + sm.SETTINGS.as_posix()] = b'original'
        self.assertIn('unchanged', self.install())
        self.assertEqual((self.root / sm.SETTINGS).read_bytes(), b'original')
        self.assertEqual(self.client.get.call_count, 1)
        self.probe.assert_not_called()

    def test_5090_native_only(self):
        self.name = 'RTX 5090'
        self.assertIn('native DLSS', self.install())
        ini = self.root / sm.SETTINGS
        self.assertEqual(ini.read_text().splitlines(), ['[picture]', 'resolution = 1920x1080', 'upscaler = dlss',
                         'upscaler_mode = performance', 'frame_generation = 2x', 'frame_generator = dlss'])
        self.assertEqual((self.root / 'bin/dlss/nvngx_dlssg.dll').read_bytes(), b'stock FG')
        self.assertFalse(any((self.root / 'bin' / n).exists() for n in sm.ROOT_ITEMS))
        self.assertFalse((self.root / sm.RECEIPT).exists())
        self.assertIn('native DLSS', sm.guide(self.root, self.hint()))
        ini.write_bytes(b'user settings')
        self.assertIsNone(self.install())
        self.assertEqual(ini.read_bytes(), b'user settings')
        self.client.get.assert_called_once_with(upstream.URL, stream=True, timeout=(10, 90))

    def test_5090_hags_disabled(self):
        self.name, self.hags = 'RTX 5090', 'False'
        self.assert_off('HAGS is off')

    def test_5090_no_bundled_fg(self):
        self.name = 'RTX 5090'
        del self.stock['Larp/bin/dlss/nvngx_dlssg.dll']
        self.assert_off('library is missing')

    def test_other_gpu_families(self):
        for name, vendor in [('RTX 2080', 0x10de), ('RTX 4090', 0x10de),
                             ('Radeon', 0x1002), ('unknown', 0)]:
            with self.subTest(name=name):
                self.name, self.vendor = name, vendor
                self.root = self.folder / 'runtimes' / name
                self.assertIsNone(self.install())
                self.assertIn('frame_generation = off', (self.root / sm.SETTINGS).read_text())
                self.assertFalse((self.root / sm.RECEIPT).exists())
                self.client.get.assert_called_once_with(upstream.URL, stream=True, timeout=(10, 90))
                self.client.get.reset_mock()
                self.probe.assert_not_called()
