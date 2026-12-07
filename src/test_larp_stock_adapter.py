"""Offline check against a local official adapter; never runs larp.exe or touches a profile."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import larp_runtime
from larp_nvidia import ShaderHeapResult, ShaderHeapStatus
import larp_upstream as upstream
import runtime_channel


class StockAdapter(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and os.environ.get('G6_TEST_LARP_STOCK'),
                         'set G6_TEST_LARP_STOCK to the extracted v1.2.0 runtime')
    def test_non_elevated_series_s_native_controller_environment(self):
        source = Path(os.environ['G6_TEST_LARP_STOCK']).resolve()
        adapter = upstream.checked_file(source, 'bin/launch.ps1', upstream.ADAPTER_SHA256)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / 'install with spaces'
            root = runtime_channel.directory(folder, 'larp')
            game = folder / 'Game' / larp_runtime.GAME_EXE
            game.parent.mkdir(parents=True)
            game.touch()
            (root / 'bin/dlss').mkdir(parents=True)
            (root / 'bin/dlss/nvngx_dlss.dll').touch()
            exe = root / 'bin/larp.exe'
            exe.touch()  # Not executable, even if interception were to fail.
            shutil.copyfile(adapter, root / 'bin/launch.ps1')
            (root / 'game-dir.txt').write_text(str(game.parent), encoding='utf-8-sig')
            probe = root / 'capture.ps1'
            probe.write_text(r'''
param($Adapter, [switch]$SeriesS)
function Start-Process {
    param($FilePath, $ArgumentList, [switch]$NoNewWindow, [switch]$PassThru,
          $RedirectStandardOutput, $RedirectStandardError)
    @{ exe = $FilePath; args = $ArgumentList; sdl = $env:LARP_SDL_PATH;
       triggers = $env:LARP_DS_TRIGGERS; data = $env:LARP_DATA_DIR } |
        ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $PSScriptRoot 'capture.json')
    exit 0
}
& $Adapter -SeriesS:$SeriesS
''', encoding='ascii')
            ready = ShaderHeapResult('Already configured', status=ShaderHeapStatus.ALREADY_READY)
            with (patch.dict(os.environ, LARP_SDL_PATH='unrelated-controller-config'),
                  patch.object(upstream, 'supported', return_value=True),
                  patch.object(upstream, 'verify', return_value=exe),
                  patch('larp_nvidia.check_shader_heap', return_value=ready)):
                with patch.object(subprocess, 'Popen') as spawn:
                    larp_runtime.launch(folder, 'larp')
                    argv, = spawn.call_args.args
                    kwargs = spawn.call_args.kwargs
                self.assertEqual(argv[-3:], ['-File', str(root / 'bin/launch.ps1'), '-SeriesS'])
                self.assertEqual(kwargs['cwd'], root)
                self.assertEqual(os.environ['LARP_SDL_PATH'], 'unrelated-controller-config')
                # Run only PowerShell. The test probe intercepts the final game spawn.
                subprocess.run([*argv[:-2], str(probe), *argv[-2:]], **kwargs,
                               check=True, capture_output=True, timeout=15)
            captured = json.loads((root / 'capture.json').read_text(encoding='utf-8-sig'))
            self.assertIsNone(captured['sdl'])
            self.assertEqual(captured['triggers'], '1')
            self.assertEqual(Path(captured['exe']), exe)
            self.assertEqual(Path(captured['data']), root / 'data')
            self.assertEqual(captured['args'][:5], ['run', f'"{game}"', '--execute', '--console', 'series-s'])


if __name__ == '__main__':
    unittest.main()
