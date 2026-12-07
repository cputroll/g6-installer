"""Offline smoke test: pack tiny fixtures, resolve only the runtime pointer, and check launch argv."""
import hashlib
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

import game_channel
import larp_runtime
import runtime_channel


class SplitTest(unittest.TestCase):
    def test_game_packer_scopes_and_preserves_original_tree(self):
        here = Path(__file__).resolve().parent
        main = runpy.run_path(str(here / 'pack-game.py'))['main']
        with tempfile.TemporaryDirectory(dir=here.parent) as tmp:
            root = Path(tmp)
            install = root / 'install'
            source = install / 'Game'
            out = root / 'staged'
            original = ['game_scarlett_master.exe', 'gameos.xvd', 'MicrosoftGame.config',
                        'pack/archive.rpf', 'data/ttdb/fixture.log']
            for name in original:
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.encode())
            (install / 'launcher.exe').touch()
            with patch.object(sys, 'argv', ['pack-game.py', '--source', str(install), '--out', str(out)]):
                self.assertEqual(main(), 0)
            manifest = json.loads((out / 'game-manifest.json').read_bytes())
            self.assertEqual({f['path'] for f in manifest['files']}, {'Game/' + name for name in original})
            for entry in manifest['files']:
                part, = entry['segments']
                with (out / part['asset']).open('rb') as stream:
                    stream.seek(part['offset'])
                    self.assertEqual(stream.read(part['length']), (install / entry['path']).read_bytes())

    def test_runtime_install_and_launch_leave_game_alone(self):
        here = Path(__file__).resolve().parent
        pack = runpy.run_path(str(here / 'pack-game.py'))['pack']
        worker = runpy.run_path(str(here / 'Get-HeyListen.py'))
        with tempfile.TemporaryDirectory(dir=here.parent) as tmp:
            root = Path(tmp)
            game = root / 'Game' / larp_runtime.GAME_EXE
            game.parent.mkdir()
            game.write_bytes(b'original game fixture')
            runtime_file = root / 'input/bin/larp.exe'
            runtime_file.parent.mkdir(parents=True)
            runtime_file.write_bytes(b'runtime fixture; not executable')
            out = root / 'bundles'
            manifest = pack(root / 'input', out, exact=True, prefix='runtime-cnf-r1-')
            data = json.dumps(manifest).encode()
            revision = 'runtime-cnf-manifest-r1.json'
            responses = {runtime_channel.channel_url('cnf'): json.dumps({
                'version': 1, 'revision': 1, 'sha256': hashlib.sha256(data).hexdigest(),
                'manifest': revision}).encode(), game_channel.ASSET_BASE + revision: data}

            def assemble(man, dest):
                cache = dest / '.heylisten-parts'
                cache.mkdir()
                for asset in man['assets']:
                    (cache / asset['asset']).write_bytes((out / asset['asset']).read_bytes())
                worker['install_game'](None, man, dest)

            with patch.object(game_channel, 'fetch_bytes', side_effect=lambda _, url, *args: responses[url]):
                runtime_channel.install(root, 'cnf', None, worker['parse_game_manifest'], assemble)
            runtime = root / 'runtimes/cnf/bin/larp.exe'
            self.assertEqual(runtime.read_bytes(), runtime_file.read_bytes())
            self.assertFalse((root / '.heylisten-get').exists())
            self.assertEqual(game.read_bytes(), b'original game fixture')
            with patch.object(larp_runtime.subprocess, 'Popen') as spawn:
                larp_runtime.launch(root, 'cnf')
                spawn.assert_called_once_with([str(runtime), 'run', str(game), '--execute'], cwd=runtime.parent)


if __name__ == '__main__':
    unittest.main()
