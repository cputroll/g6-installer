"""Install the official, immutable Windows NVIDIA FULL release beside stock CNF."""
import ctypes
import hashlib
import ntpath
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile
from functools import lru_cache
from pathlib import Path, PureWindowsPath

import game_channel
import larp_sm86
from runtime_settings import Ini, safe

VERSION_DIR = 'larp-1.2.0'
URL = 'https://github.com/gamingwithhomie/larp/releases/download/v1.2.0/larp-v1.2.0-windows-FULL.zip'
SIZE = 133344743
ZIP_SHA256 = '07b2714965ba22cd8380d6c37f1d84743de2919976a6185d3be79d4a0a95bfd2'
EXE_SHA256 = '8750a433b0a6b7b1a24f8a7018af4ca3f3584f69a8a2834fe90326324d1951de'
ADAPTER_SHA256 = '29d0daf926e38817fcd42614f31805c5ac777a50415fb04cbb67a76faa99ba5e'
DLSS_SHA256 = 'd00b5b0ab29c3ca101b70c3a5ecb3a01b7ef33766a3383a28a18623083e6123e'
MAX_UNPACKED = 384 * 1024 * 1024
# v1.2.0 crates/larp-game/src/settings.rs, Page::Picture (not options.ini).
STANDARD_SIZES = {(3840, 2160), (2560, 1440), (1920, 1080), (1664, 936), (1280, 720)}
PICTURE_DEFAULTS = 'upscaler = dlss\nupscaler_mode = performance\nframe_generation = off\n'
# v1.2.0 apps/larp/src/run.rs + crates/larp-hle/src/settings.rs (menu_style.ini).
MENU_DEFAULTS = 'display_mode = borderless\n'
_OLD_BASELINE = (
    '; Scoped LARP v1.2.0 start baseline for GTA VI (Series S / 1080p / FG off / title upscaler).',
    r'; Read from LARP_DATA_DIR\7952987A\settings.ini by bin\larp.exe; editable live via F10 in game.',
    '[picture]', 'resolution = 1920x1080', 'upscaler = off', 'frame_generation = off',
)
_reserved = getattr(ntpath, 'isreserved', lambda name: PureWindowsPath(name).is_reserved())


def _display_devices():
    if os.name != 'nt':
        return
    class Display(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_uint32), ('name', ctypes.c_wchar * 32),
                    ('description', ctypes.c_wchar * 128), ('flags', ctypes.c_uint32),
                    ('device_id', ctypes.c_wchar * 128), ('key', ctypes.c_wchar * 128)]
    enum = ctypes.windll.user32.EnumDisplayDevicesW
    for index in range(128):
        dev = Display(cb=ctypes.sizeof(Display))
        if not enum(None, index, ctypes.byref(dev), 0):
            break
        yield dev


@lru_cache(maxsize=1)
def supported():
    """Check all enumerated display adapters, including a secondary RTX on hybrid PCs."""
    return any('VEN_10DE' in dev.device_id.upper() and re.search(r'\bRTX\b', dev.description, re.I)
               for dev in _display_devices())


class _DisplayMode(ctypes.Structure):
    """DEVMODEW display layout; unused consecutive fields grouped by native type."""
    _fields_ = [('device', ctypes.c_wchar * 32), ('spec', ctypes.c_uint16),
                ('driver', ctypes.c_uint16), ('size', ctypes.c_uint16), ('extra', ctypes.c_uint16),
                ('fields', ctypes.c_uint32), ('display_union', ctypes.c_uint32 * 4),
                ('print_fields', ctypes.c_int16 * 5), ('form', ctypes.c_wchar * 32),
                ('log_pixels', ctypes.c_uint16), ('bits_per_pixel', ctypes.c_uint32),
                ('width', ctypes.c_uint32), ('height', ctypes.c_uint32), ('tail', ctypes.c_uint32 * 10)]


def _primary_display_size():
    """Current physical pixels, not DPI-virtualized window coordinates."""
    try:
        for dev in _display_devices():
            if dev.flags & 0x4:  # DISPLAY_DEVICE_PRIMARY_DEVICE
                mode = _DisplayMode(size=ctypes.sizeof(_DisplayMode))
                if ctypes.windll.user32.EnumDisplaySettingsW(dev.name, -1, ctypes.byref(mode)):
                    return mode.width, mode.height
                break
    except (AttributeError, OSError):
        pass  # Display service unavailable; let Series S choose its preset.
    return None


def checked_file(root, relative, digest):
    path = root / relative
    if path.resolve() != path or not path.is_file():
        raise ValueError(f'Missing or unsafe LARP file: {relative}. Stock CNF is still available.')
    with path.open('rb') as src:
        if hashlib.file_digest(src, 'sha256').hexdigest() != digest:
            raise ValueError(f'LARP verification failed: {relative}. Existing files were left in place.')
    return path


def verify(root):
    exe = checked_file(root, 'bin/larp.exe', EXE_SHA256)
    checked_file(root, 'bin/launch.ps1', ADAPTER_SHA256)
    checked_file(root, 'bin/dlss/nvngx_dlss.dll', DLSS_SHA256)
    return exe


def check_game_dir(root, game):
    path = root / 'game-dir.txt'
    if (path.resolve() != path or not path.is_file() or path.stat().st_size > 32768 or
            Path(path.read_text(encoding='utf-8-sig').strip()) != game):
        raise ValueError('The existing LARP game-dir.txt does not point to this Game folder. Left unchanged.')


def download(session, archive, *, asset=None):
    url, expected, sha, name = ((URL, SIZE, ZIP_SHA256, 'Upstream LARP') if asset is None else
                                (asset.url, asset.size, asset.sha256, 'SM86'))
    deadline = time.monotonic() + 600
    response = session.get(url, stream=True, timeout=(10, 90))
    try:
        response.raise_for_status()
        digest, size = hashlib.sha256(), 0
        with archive.open('xb') as out:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                size += len(chunk)
                if time.monotonic() > deadline:
                    raise ValueError(f'{name} download timed out.')
                if size > expected:
                    raise ValueError(f'{name} download exceeds its pinned size.')
                digest.update(chunk)
                out.write(chunk)
        if size != expected or digest.hexdigest() != sha:
            raise ValueError(f'{name} download did not match its pinned size and SHA-256.')
    finally:
        response.close()


def extract(archive, dest):
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        if len(entries) > 512 or sum(i.file_size for i in entries) > MAX_UNPACKED:
            raise ValueError('LARP archive exceeds extraction limits.')
        seen = set()
        for entry in entries:
            parts = entry.filename.removesuffix('/').split('/')
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if (parts[0] != 'Larp' or kind not in (0, stat.S_IFDIR, stat.S_IFREG) or
                    entry.external_attr & 0x400 or entry.file_size > 128 * 1024 * 1024 or
                    any(not p or p.endswith(('.', ' ')) or re.search(r'[<>:"\\|?*\x00-\x1f]', p)
                        or _reserved(p) for p in parts)):
                raise ValueError('Unsafe entry in LARP archive.')
            key = '/'.join(parts).casefold()
            if key in seen:
                raise ValueError('Duplicate entry in LARP archive.')
            seen.add(key)
            target = dest.joinpath(*parts[1:])
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(entry) as src, target.open('xb') as out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)


def migrate_start_baseline(root):
    """Upgrade only the untouched, launcher-authored pre-DLSS picture baseline."""
    path = safe(root / larp_sm86.SETTINGS)
    if not path.is_file() or path.stat().st_size > 1024: return
    try: doc = Ini(path)
    except UnicodeError: return  # An unrelated config in another encoding isn't our baseline.
    if tuple(line.rstrip('\r\n') for line in doc.lines) != _OLD_BASELINE: return
    size = _primary_display_size()
    if size not in STANDARD_SIZES: return  # Don't guess the player's resolution.
    doc.lines.pop(0)  # The old comment explicitly describes 1080p with upscaling off.
    doc.change('picture', 'resolution', f'{size[0]}x{size[1]}')
    doc.change('picture', 'upscaler', 'dlss')
    doc.change('picture', 'upscaler_mode', 'performance')
    doc.save()


def initial_settings(root, dlss_fg=False):
    settings = root / larp_sm86.SETTINGS
    menu = settings.with_name('menu_style.ini')
    if settings.resolve() != settings or menu.resolve() != menu:
        raise ValueError('Unsafe LARP settings path.')
    settings.parent.mkdir(parents=True, exist_ok=True)
    try:
        with settings.open('x', encoding='ascii') as out:
            size = _primary_display_size()
            resolution = f'resolution = {size[0]}x{size[1]}\n' if size in STANDARD_SIZES else ''
            picture = (PICTURE_DEFAULTS.replace('frame_generation = off',
                       'frame_generation = 2x\nframe_generator = dlss') if dlss_fg else PICTURE_DEFAULTS)
            out.write('[picture]\n' + resolution + picture)
    except FileExistsError:
        pass  # Never replace or merge user settings.
    try:
        with menu.open('x', encoding='ascii') as out:
            out.write(MENU_DEFAULTS)
    except FileExistsError:
        pass  # Never replace or merge user menu settings.


def install(folder, root, session, dry_run):
    if not supported():
        raise ValueError('This LARP build requires an NVIDIA RTX GPU. Select CNF for this PC.')
    if dry_run:
        return
    game = Path(folder).resolve() / 'Game'
    if game.resolve() != game:
        raise ValueError('Unsafe Game directory.')
    with game_channel.state_lock(root.parent, name='.g6-larp-install.lock'):
        if root.exists():
            verify(root)
            check_game_dir(root, game)
            migrate_start_baseline(root)
            return larp_sm86.reuse_status(root)
        with tempfile.TemporaryDirectory(prefix='.g6-larp-', dir=root.parent) as tmp:
            stage = Path(tmp) / 'runtime'
            archive = Path(tmp) / 'release.zip'
            download(session, archive)
            extract(archive, stage)
            verify(stage)
            # PowerShell 5.1 reads UTF-8 reliably with a BOM, also for non-ASCII game paths.
            (stage / 'game-dir.txt').write_text(str(game) + '\n', encoding='utf-8-sig')
            enabled, message = larp_sm86.prepare(stage, game, session, download)
            initial_settings(stage, dlss_fg=enabled)
            stage.rename(root)
            return message
