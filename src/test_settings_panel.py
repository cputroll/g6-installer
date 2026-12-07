"""Offline tests: exercise the real Settings navigation and capture argv without executing a game."""
import codecs
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import launcher
import larp_runtime
from larp_nvidia import ShaderHeapResult, ShaderHeapStatus
from runtime_options import options
from runtime_settings import Ini, Settings


class SettingsPanel(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.config=self.folder/'launcher.json'
        for key,val in [('CONFIG',self.config),('STATE_DIR',self.folder)]:
            self.enterContext(patch.object(launcher,key,val))
        self.enterContext(patch.object(launcher,'resolve_game_folder',return_value=self.folder))
        self.enterContext(patch.object(launcher.LauncherUI,'check_updates'))
        self.enterContext(patch.object(launcher.larp_upstream,'supported',return_value=True))
        self.game=self.folder/'Game'/launcher.GAME_EXE
        self.game.parent.mkdir(); self.game.touch()
        self.roots={n:launcher.runtime_channel.directory(self.folder,n) for n in ('cnf','larp')}
        for name,root in self.roots.items():
            (root/'bin/dlss').mkdir(parents=True); (root/'bin/larp.exe').touch()
            (root/'data/7952987A').mkdir(parents=True)
            if name=='larp':
                (root/'bin/dlss/nvngx_dlss.dll').touch(); (root/'bin/launch.ps1').touch()
                (root/'game-dir.txt').write_text(str(self.game.parent))
        self.config.write_text('{"runtime":"larp"}')
        self.ui=launcher.LauncherUI(); self.ui.set_screen('settings')

    def pick(self,text):
        self.ui.focus=next(i for i,v in enumerate(self.ui.buttons()) if v==text or v.startswith(text+': '))
        self.ui.action('accept')

    def test_gui_writes_native_values_resyncs_runtime_and_preserves_external_changes(self):
        root=self.roots['larp']; path=root/'data/7952987A/settings.ini'
        path.write_bytes(b'; header\r\n[picture]\r\nupscaler_mode = quality ; own\r\n[untested]\r\nupscaler_mode = keep\r\n')
        original=path.read_bytes(); self.pick('Performance'); self.assertEqual(path.read_bytes(),original)
        self.assertIn('Upscaler quality: Quality',self.ui.buttons())
        self.pick('Upscaler quality'); path.write_bytes(original+b'other = private\r\n'); self.pick('Balanced')
        self.assertEqual(path.read_bytes(),original.replace(b'quality ; own',b'balanced ; own')+b'other = private\r\n')
        self.pick('Frame generation'); self.pick('2x'); self.pick('Frame generator'); self.pick('DLSS')
        d=Ini(path); self.assertEqual(d.get('picture','frame_generation'),'2x'); self.assertEqual(d.get('picture','frame_generator'),'dlss')
        self.ui.action('back'); self.pick('Display'); self.pick('Console profile'); self.pick('Series X'); self.ui.action('back')
        self.pick('Runtime'); self.assertNotIn('Audio & haptics',self.ui.buttons())
        self.pick('Display'); self.assertIn('Console profile: Series X',self.ui.buttons()); self.assertNotIn('Display mode: Windowed',self.ui.buttons())
        self.pick('Console profile'); self.pick('Series S'); self.pick('Resolution'); self.pick('1280x720')
        self.assertEqual(Ini(self.roots['cnf']/'options.ini').get('','resolution'),'1280x720')
        self.ui.action('back'); self.pick('Runtime'); self.pick('Display'); self.assertIn('Console profile: Series X',self.ui.buttons())

    def test_env_saved_to_json_survives_popen_without_touching_parent_or_driver(self):
        self.pick('Audio & haptics'); self.pick('Lock audio heap'); self.pick('On'); self.pick('DualSense USB haptics'); self.pick('Off')
        settings=self.ui.runtime_settings
        o=next(o for o in settings.rows if o.key=='LARP_HAPTICS_GAIN_DB')
        self.ui.editing=o; self.ui.change_runtime_option('-3.5')
        root=self.roots['larp']; config=json.loads(self.config.read_bytes())
        self.assertEqual(config['runtime_options']['larp'],{'LARP_AUDIO_LOCK':'1','LARP_DS_HAPTICS':'0','LARP_HAPTICS_GAIN_DB':'-3.5'})
        with (patch.dict(os.environ,{'LARP_SDL_PATH':'unrelated','LARP_AUDIO_LOCK':'0'}),
              patch.object(launcher.larp_upstream,'verify',return_value=root/'bin/larp.exe'),
              patch('larp_nvidia.check_shader_heap',return_value=ShaderHeapResult('ready',status=ShaderHeapStatus.ALREADY_READY)) as check,
              patch.object(larp_runtime.subprocess,'Popen') as spawn):
            larp_runtime.launch(self.folder,'larp',config=config)
            check.assert_called_once(); argv=spawn.call_args.args[0]; kw=spawn.call_args.kwargs
            self.assertEqual(argv,[str(root/'bin/larp.exe'),'run',str(self.game),'--execute','--console','series-s','--','-skipToIIS'])
            self.assertEqual(kw['cwd'],root); self.assertNotIn('LARP_SDL_PATH',kw['env'])
            self.assertEqual(os.environ['LARP_AUDIO_LOCK'],'0'); self.assertEqual(kw['env']['LARP_DATA_DIR'],str(root/'data'))
            for k,v in config['runtime_options']['larp'].items(): self.assertEqual(kw['env'][k],v)
        for profile in ('series-x','series-s'):
            o=next(o for o in settings.rows if o.key=='console'); settings.write(o,profile)
            self.assertEqual(Ini(root/'data/7952987A/menu_style.ini').get('','console'),profile)
            argv,_=larp_runtime.configured_command(root/'bin/larp.exe',self.game,'larp',config)
            self.assertNotIn('--console',argv)  # run.rs: no CLI override = use native menu choice.

    def test_cnf_options_and_bindings_reach_process(self):
        root=self.roots['cnf']; (root/'options.ini').write_text('; custom\nresolution = 1664x936\nstream_budget = 2000\nframe_rate = 40\nlicenses = vcp\n')
        (root/'bindings.ini').write_bytes(b'# input\nB = R, Backspace\nInvertY = 0\n')
        cfg={'runtime_options':{'cnf':{'console':'series-s','skip_intro':'0'}}}
        s=Settings(root,'cnf',cfg); s.write(next(o for o in s.rows if o.key=='InvertY'),'1')
        self.assertEqual((root/'bindings.ini').read_bytes(),b'# input\nB = R, Backspace\nInvertY = 1\n')
        args,env=larp_runtime.configured_command(root/'bin/larp.exe',self.game,'cnf',cfg)
        self.assertEqual(args[-4:],['--console','series-s','--stream-budget','2000'])
        self.assertEqual(env['LARP_FRAME_RATE'],'40'); self.assertEqual(env['LARP_RESOLUTION'],'1664x936')
        self.assertEqual(env['LARP_MNK_BINDINGS'],str(root/'bindings.ini')); self.assertEqual(env['LARP_OWNED'],'9PLVSSH8849X')
        self.assertEqual(env['LARP_DLSS_PATH'],str(root/'bin/dlss')); self.assertEqual(env['LARP_FSR_PATH'],str(root/'bin/fsr'))

    def test_presets_controls_encoding_and_f10_restore(self):
        root=self.roots['larp']; path=root/'data/7952987A/controls.ini'; s=Settings(root,'larp',{})
        path.write_bytes(codecs.BOM_UTF16_LE+'# mine\r\nsensitivity = 2.5\r\nA = Ctrl\r\n'.encode('utf-16-le'))
        rows={o.key:o for o in s.rows}; s.write(rows['profile'],'classic')
        self.assertTrue(path.read_bytes().startswith(codecs.BOM_UTF16_LE)); self.assertFalse((root/'controls.ini').exists())
        d=Ini(path); self.assertEqual(d.get('','sprint'),'SPACE'); self.assertIsNone(d.get('','a')); self.assertEqual(d.get('','sensitivity'),'2.5')
        s.write(rows['sprint'],'Mouse4'); self.assertEqual(Ini(path).get('','profile'),'custom')
        s.write(rows['texture_detail'],'full'); s.write(rows['graphics_preset'],'performance'); self.assertEqual(s.value(rows['texture_detail']),'2 levels down')
        s.write(rows['graphics_preset'],'restore'); self.assertEqual(s.value(rows['texture_detail']),'full'); self.assertEqual(s.value(rows['upscaler_mode']),'default')

    def test_missing_runtime_setup_and_playing_guard(self):
        self.ui.state=launcher.State.PLAYING; self.pick('Performance'); self.pick('Frame generation')
        self.assertEqual(self.ui.screen,'runtime-group'); self.assertIn('Quit the game',self.ui.status)
        self.ui.action('back'); self.ui.state=launcher.State.READY; (self.roots['larp']/'bin/larp.exe').unlink()
        with patch.object(self.ui,'start_operation') as setup:
            self.pick('Display'); setup.assert_called_once_with(runtime_only='larp')

    def test_cnf_update_preserves_existing_ini_even_if_manifest_has_new_defaults(self):
        root=self.roots['cnf']; source=self.folder/'templates'; source.mkdir()
        for name in ('options.ini','bindings.ini'):
            (root/name).write_bytes(b'; personal configuration\r\n')
            (source/name).write_bytes(b'; new shipped defaults\n')
        pack=runpy.run_path(str(Path(__file__).with_name('pack-game.py')))['pack']
        manifest=pack(source,self.folder/'bundles',exact=True)
        install=runpy.run_path(str(Path(__file__).with_name('Get-HeyListen.py')))['install_game']
        with patch.dict(install.__globals__,{'log':lambda *a,**kw:None}):
            install(None,manifest,root,seed_only=('options.ini','bindings.ini'))
        for name in ('options.ini','bindings.ini'):
            self.assertEqual((root/name).read_bytes(),b'; personal configuration\r\n')

    def test_empty_key_edit_keeps_newline_and_next_option(self):
        path=self.roots['larp']/'controls.ini'; path.write_bytes(b'walk = \r\ninvert_y = 1\r\n')
        s=Settings(self.roots['larp'],'larp',{}); s.write(next(o for o in s.rows if o.key=='walk'),'G')
        self.assertIn(b'walk = G\r\ninvert_y = 1\r\n',path.read_bytes())

    def test_invalid_env_and_files_never_written(self):
        s=Settings(self.roots['larp'],'larp',{}); rows={o.key:o for o in s.rows}
        for key,value in [('LARP_HAPTICS_GAIN_DB','NaN'),('LARP_HDR_MAX_NITS','10001'),('LARP_DS_LIGHTBAR','pink'),('sprint','W\ngamma=0'),('pipeline_cache_dir','relative'),('heap','2048')]:
            with self.subTest(key=key),self.assertRaises(ValueError): s.write(rows[key],value)
        self.assertFalse((self.roots['larp']/'controls.ini').exists()); self.assertEqual(s.config,{})
        for name in ('larp','cnf'):
            keys=[o.key for o in options(name)]; self.assertEqual(len(keys),len(set(keys)))


if __name__=='__main__': unittest.main()
