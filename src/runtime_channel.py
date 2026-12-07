"""Runtime pointers and state are independent of the Xbox content channel."""
from pathlib import Path

import game_channel
import larp_upstream

RUNTIMES = {
    'larp': (larp_upstream.URL, 'bin/larp.exe'),
    'cnf': ('runtime-channel.json', 'bin/larp.exe'),
    'victory': (None, None),  # Add a verified channel and launch adapter before enabling.
}


def selected(config, folder):
    saved = config.get('runtime')
    if saved in RUNTIMES and RUNTIMES[saved][0]:
        return 'cnf' if saved == 'larp' and not larp_upstream.supported() else saved
    if (Path(folder) / 'runtimes/cnf/bin/larp.exe').is_file():
        return 'cnf'  # An existing install without a saved choice keeps its current runtime.
    return 'larp' if larp_upstream.supported() else 'cnf'


def channel_url(name):
    if name == 'larp':
        return larp_upstream.URL
    pointer, _ = RUNTIMES[name]
    if not pointer:
        raise ValueError(f'{name} is not available yet.')
    return game_channel.CHANNEL_URL.rsplit('/', 1)[0] + '/' + pointer


def directory(folder, name):
    channel_url(name)
    root = Path(folder).resolve() / 'runtimes' / (larp_upstream.VERSION_DIR if name == 'larp' else name)
    if root.resolve() != root:
        raise ValueError('Unsafe runtime installation directory.')
    return root


def install(folder, name, session, parse, assemble, dry_run=False):
    root = directory(folder, name)
    if name == 'larp':
        return larp_upstream.install(folder, root, session, dry_run)
    with game_channel.install_lock(root):
        pointer = game_channel.fetch_bytes(session, channel_url(name), 16384)
        data, revision, digest = game_channel.resolve_info(
            lambda url: game_channel.fetch_bytes(session, url), *game_channel.load_state(root),
            pointer_data=pointer, manifest_prefix=f'runtime-{name}-manifest-')
        manifest = parse(data.decode('utf-8-sig'))
        paths = {entry['path'].lower() for entry in manifest['files']}
        if (manifest['version'] != 2 or RUNTIMES[name][1] not in paths
                or any(path.startswith('.heylisten-') for path in paths)):
            raise ValueError(f'Invalid {name} runtime manifest.')
        assemble(manifest, root)
        if not dry_run:
            game_channel.save_state(root, revision, digest)
