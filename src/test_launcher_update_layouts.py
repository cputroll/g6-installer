"""Offline launcher payloads: real filesystem commits, no launcher or game process."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch, call
import zipfile

import launcher
import launcher_bundle as bundle

spec = importlib.util.spec_from_file_location('update_worker', Path(__file__).with_name('Get-HeyListen.py'))
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class LauncherUpdates(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.target = self.root / 'install' / 'g6-installer.exe'
        self.target.parent.mkdir()
        self.target.write_bytes(b'old')
        self.stage = self.target.parent / '.heylisten-update-test'
        self.stage.mkdir()
        self.enterContext(patch.object(worker, 'log'))
        self.enterContext(patch.object(launcher, 'log_message'))
        self.enterContext(patch.object(sys, 'frozen', True, create=True))
        self.enterContext(patch.object(sys, 'executable', str(self.target)))
        self.meipass = self.enterContext(patch.object(sys, '_MEIPASS', str(self.root / '_MEI-test'), create=True))

    def old_onedir(self):
        internal = self.target.parent / '_internal'
        internal.mkdir()
        (internal / 'obsolete.dll').write_bytes(b'old DLL')
        sys._MEIPASS = str(internal)

    def stage_zip(self, onedir, extra=()):
        z = self.stage / 'update.zip'
        with zipfile.ZipFile(z, 'w') as out:
            out.writestr('wrapped/g6-installer.exe', b'new')
            if onedir:
                out.writestr('wrapped/_internal/sub/runtime.dll', b'new DLL')
            for name in extra:
                out.writestr(name, b'x')
        return worker.stage_executable(z, self.stage, self.target.name)

    def transition(self, old, new):
        if old:
            self.old_onedir()
        game = self.target.parent / 'unrelated'
        game.write_bytes(b'leave alone')
        replacement = self.stage_zip(new)
        helper = bundle.copy_helper(self.target, self.stage)
        self.assertEqual(helper.read_bytes(), b'old')
        deps = self.stage / '_internal'
        self.assertEqual((deps / 'obsolete.dll').is_file(), old)
        with (patch.object(sys, 'executable', str(helper)),
              patch.object(sys, '_MEIPASS', str(deps if old else self.root / '_MEI-helper')),
              patch.object(worker, 'wait_for_parent') as wait,
              patch.object(worker, 'cleanup_stage') as clean,
              patch.object(worker.subprocess, 'Popen') as spawn):
            worker._apply_update(self.target, replacement, 42, ['--gui'])
        wait.assert_called_once_with(42)
        clean.assert_called_once_with(self.stage)
        self.assertEqual(spawn.call_args.args[0], [str(self.target), '--gui'])
        self.assertEqual(self.target.read_bytes(), b'new')
        self.assertEqual(game.read_bytes(), b'leave alone')
        live = self.target.parent / '_internal'
        self.assertFalse((live / 'obsolete.dll').exists())
        self.assertEqual(live.exists(), new)
        if new:
            self.assertEqual((live / 'sub/runtime.dll').read_bytes(), b'new DLL')

    def test_onefile_to_onefile(self): self.transition(False, False)
    def test_onefile_to_onedir(self): self.transition(False, True)
    def test_onedir_to_onefile(self): self.transition(True, False)
    def test_onedir_to_onedir(self): self.transition(True, True)

    def relocate(self, onedir, collision=False):
        if onedir:
            self.old_onedir()
        destination = self.root / 'dest'
        fallback = self.root / 'Programs/GTA VI CNF'
        destination.mkdir()
        if collision:
            fallback.mkdir(parents=True)
            for folder in (fallback, destination):
                (folder / self.target.name).write_bytes(b'unknown exe')
                (folder / '_internal').mkdir()
                (folder / '_internal/user-data').write_bytes(b'unknown')
        with (patch.object(launcher, 'register_install') as register,
              patch.object(launcher, 'STATE_DIR', self.root / 'state'),
              patch.object(launcher.subprocess, 'Popen') as spawn):
            self.assertTrue(launcher.relocate_launcher(destination))
            installed = Path(spawn.call_args.args[0][0])
            register.assert_called_once_with(fallback if collision else destination, exe=installed)
            self.assertEqual(installed.read_bytes(), b'old')
            deps = installed.parent / '_internal'
            self.assertEqual(deps.is_dir(), onedir)
            if onedir:
                self.assertEqual((deps / 'obsolete.dll').read_bytes(), b'old DLL')
            if collision:
                for folder in (fallback, destination):
                    self.assertEqual((folder / self.target.name).read_bytes(), b'unknown exe')
                    self.assertEqual((folder / '_internal/user-data').read_bytes(), b'unknown')
            with patch.object(sys, 'executable', str(installed)):
                self.assertFalse(launcher.relocate_launcher(destination))
                self.assertEqual(launcher.launcher_target(destination), installed)

    def test_relocate_onefile(self): self.relocate(False)
    def test_relocate_onedir(self): self.relocate(True)
    def test_relocate_onedir_unknown_target(self): self.relocate(True, True)

    def test_reject_traversal_in_dependency_tree(self):
        with self.assertRaisesRegex(ValueError, 'unsafe archive path'):
            self.stage_zip(True, ['wrapped/_internal/x/../outside'])
        self.assertFalse((self.stage / 'payload').exists())

    def test_locked_once_rechecks_payload_and_commits(self):
        replacement = self.stage_zip(True)
        real = bundle.commit_moves
        calls = []
        def once(moves):
            calls.append(moves)
            if len(calls) == 1:
                raise PermissionError('scanning')
            real(moves)
        with (patch.object(bundle, 'commit_moves', side_effect=once),
              patch.object(bundle, 'fingerprint', wraps=bundle.fingerprint) as verify,
              patch.object(bundle.time, 'sleep') as sleep):
            worker.replace_transactionally(self.target, replacement)
        sleep.assert_called_once_with(2)
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(self.target.read_bytes(), b'new')

    def test_locked_forever_keeps_old_pair_and_error(self):
        self.old_onedir()
        replacement = self.stage_zip(True)
        with (patch.object(bundle, 'commit_moves', side_effect=PermissionError('scanning')) as commit,
              patch.object(bundle.time, 'sleep') as sleep, self.assertRaises(PermissionError) as caught):
            worker.replace_transactionally(self.target, replacement)
        self.assertEqual(sleep.call_args_list, [call(n) for n in (2, 4, 8, 16, 32)])
        self.assertEqual(commit.call_count, 6)
        self.assertIn('antivirus is still scanning', worker.friendly(caught.exception).problem)
        self.assertEqual(self.target.read_bytes(), b'old')
        self.assertEqual((self.target.parent / '_internal/obsolete.dll').read_bytes(), b'old DLL')

    def test_transaction_failure_after_first_move_rolls_back(self):
        self.old_onedir()
        with self.assertRaises(OSError):
            bundle.commit_moves([(self.target.parent / '_internal', self.stage / 'old', False),
                                 (self.stage / 'missing', self.target, True)])
        self.assertEqual((self.target.parent / '_internal/obsolete.dll').read_bytes(), b'old DLL')
        self.assertFalse((self.stage / 'old').exists())
        self.assertEqual(self.target.read_bytes(), b'old')

    def test_altered_staging_during_retry_never_installed(self):
        replacement = self.stage_zip(True)
        def tamper(_):
            (replacement.parent / '_internal/sub/runtime.dll').write_bytes(b'different')
        with (patch.object(bundle, 'commit_moves', side_effect=PermissionError('scanning')) as commit,
              patch.object(bundle.time, 'sleep', side_effect=tamper),
              self.assertRaisesRegex(ValueError, 'failed verification')):
            worker.replace_transactionally(self.target, replacement)
        self.assertEqual(commit.call_count, 1)
        self.assertEqual(self.target.read_bytes(), b'old')
