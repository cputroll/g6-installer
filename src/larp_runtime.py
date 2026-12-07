"""Launch adapters for installed runtimes; game content is shared."""
from pathlib import Path
import os
import subprocess

import runtime_channel
import larp_upstream
from runtime_settings import Settings, safe, validated

GAME_EXE = 'game_scarlett_master.exe'


def target(folder, name='cnf'):
    spec = runtime_channel.RUNTIMES.get(name)
    if not spec or not spec[1]:
        return None
    root = runtime_channel.directory(folder, name)
    if name == 'larp' and not all((root / path).is_file() for path in
                                  ('bin/launch.ps1', 'bin/dlss/nvngx_dlss.dll', 'game-dir.txt')):
        return None
    exe = root / spec[1]
    return exe if exe.is_file() else None


def configured_command(exe, game, name, config):
    """Mirror the stock path setup, but pass only supported user options to this child."""
    root = exe.parent.parent
    settings = Settings(root,name,config)
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith('LARP_')}
    env.update(LARP_CACHE_DIR=str(root/'cache'), LARP_DATA_DIR=str(root/'data'),
               LARP_DLSS_PATH=str(exe.parent/'dlss'), LARP_FSR_PATH=str(exe.parent/'fsr'))
    for o in settings.rows:
        if o.store=='env':
            value = validated(o,settings.value(o))
            if value!='default': env[o.key]=value
    args = [str(exe),'run',str(game),'--execute']
    opts = settings.doc('options')
    picture = settings.doc('picture')
    if name=='cnf' or picture.get('picture','frame_rate') is None:
        rate = opts.get('','frame_rate','60')
        if rate not in ('30','40','60'): raise ValueError('Invalid frame_rate in options.ini.')
        env['LARP_FRAME_RATE'] = rate
    if name=='larp':
        # v1.2.0 run.rs consumes menu_style.ini itself when --console is absent.
        # Keep the old G6 Series S default only until the player/F10 sets a console.
        if settings.doc('menu').get('','console') not in ('series-s','series-x'):
            args += ['--console','series-s']
    else:
        configured_game = opts.get('','game_dir')
        if configured_game and Path(configured_game).resolve()!=game.parent:
            raise ValueError('CNF options.ini points to another game folder; left unchanged.')
        rows = {o.key:o for o in settings.rows}
        args += ['--console',validated(rows['console'],settings.value(rows['console']))]
        resolution = validated(rows['resolution'],settings.value(rows['resolution']))
        if resolution!='default': env['LARP_RESOLUTION']=resolution
        bindings = safe(root/'bindings.ini')
        if bindings.is_file() and validated(rows['cnf_input'],settings.value(rows['cnf_input']))=='bindings':
            env['LARP_MNK_BINDINGS']=str(bindings)
        owned = {'ultimate':'9PN4LLBR8RCH','vcp':'9PLVSSH8849X'}  # cnf/bin/options.ps1
        licenses = opts.get('','licenses','all').lower()
        selected = list(owned) if licenses=='all' else [] if licenses=='none' else [v.strip() for v in licenses.split(',')]
        if any(v not in owned for v in selected): raise ValueError('Invalid owned add-on in CNF options.ini.')
        if selected: env['LARP_OWNED'] = ','.join(owned[v] for v in dict.fromkeys(selected))
    budget = opts.get('','stream_budget','default')
    if budget!='default':
        if not budget.isascii() or not budget.isdecimal() or not 1 <= int(budget) <= 9999999: raise ValueError('Invalid stream_budget in options.ini.')
        args += ['--stream-budget',budget]
    skip = next(o for o in settings.rows if o.key=='skip_intro')
    if validated(skip,settings.value(skip))=='1': args += ['--','-skipToIIS']
    return args, env


def launch(folder, name='cnf', status=None, *, config=None):
    exe = target(folder, name)
    game = Path(folder).resolve() / 'Game' / GAME_EXE
    if not exe or not game.is_file():
        raise OSError('Install the selected runtime and game before playing.')
    if name == 'larp':
        if not larp_upstream.supported():
            raise OSError('This LARP build requires NVIDIA RTX. Select CNF in Settings.')
        root = exe.parent.parent
        larp_upstream.check_game_dir(root, game.parent)
        exe = larp_upstream.verify(root)
        from larp_nvidia import ShaderHeapStatus, check_shader_heap
        result = check_shader_heap(exe, larp_upstream.EXE_SHA256)
        if result.status not in (ShaderHeapStatus.ALREADY_READY, ShaderHeapStatus.NOT_NEEDED):
            if result.status == ShaderHeapStatus.NEEDS_ADMIN_SETUP:
                reason = 'An administrator must configure the NVIDIA graphics profile before LARP can start.'
            else:
                reason = 'G6 could not verify the NVIDIA graphics profile required by LARP.'
            message = f'{reason} Game not started. You can select CNF in Settings.'
            if status:
                status(message)
            raise OSError(message)
        if status:
            status(str(result))
    if config is not None:  # Both G6 entry points supply launcher.json, even for a fresh install.
        root = exe.parent.parent
        if name == 'larp': larp_upstream.migrate_start_baseline(root)
        args, env = configured_command(exe,game,name,config)
        for d in ('cache','data','logs'): safe(root/d).mkdir(exist_ok=True)
        log = safe(root/'logs/play.log')
        with log.open('wb') as out:
            return subprocess.Popen(args,cwd=root,env=env,stdout=out,stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if name == 'larp':  # Explicit stock/diagnostic invocation without launcher configuration.
        ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        return subprocess.Popen([str(ps), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                                 str(root / 'bin/launch.ps1'), '-SeriesS'], cwd=root,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return subprocess.Popen([str(exe), 'run', str(game), '--execute'], cwd=exe.parent)
