"""Fresh-install DLSS FG policy for a private LARP v1.2.0 install stage."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
import zipfile

import larp_framegen
import larp_nvidia

SETTINGS = Path('data/7952987A/settings.ini')
RECEIPT = '.g6-sm86.json'
NATIVE_RECEIPT = '.g6-native-fg.json'
REQUIREMENTS = ('Auto-enable requires Windows 10/11 x64, Direct3D 12, HAGS on and NVIDIA '
                'R580+ (CUDA 13+). Offline single-player only: anti-cheat may block unofficial DLLs.')
# The tagged renderer delay-imports winmm and loads an adjacent winmm by full
# path; it does not import version.dll. Use upstream's first alternative alone.
PROXY = 'alternatives/winmm.dll'
ROOT_ITEMS = ('winmm.dll', 'dlssg_sm86.ini', 'dlssg_sm86')


def graphics_reason(xml, names):
    """Use active per-adapter state, not the HAGS registry preference for next boot."""
    wanted = {name.casefold() for name in names}
    found = set()
    for dev in xml.iter('DisplayDevice'):
        name = dev.findtext('CardName', '').casefold()
        if dev.findtext('VendorID', '').lower() != '0x10de' or name not in wanted:
            continue
        found.add(name)
        if dev.findtext('DDIVersion') != '12':
            return 'Direct3D 12 is unavailable or could not be verified.'
        if not re.search(r'\bEnabled:True\b', dev.findtext('HardwareSchedulingAttributes', ''), re.I):
            return 'HAGS is off or unverified. Enable hardware-accelerated GPU scheduling and restart Windows.'
        # Windows 32.0.15.8180 -> NVIDIA 581.80. R580 is the CUDA 13 driver floor.
        m = re.fullmatch(r'\d+\.\d+\.\d*(\d)\.(\d{4})', dev.findtext('DriverVersion', ''))
        if not m or int(m[1] + m[2]) < 58000:
            return 'NVIDIA driver R580 or newer (CUDA 13+) is required.'
    if not found or found != wanted:
        return 'Windows could not verify the detected NVIDIA adapter.'
    return None


def windows_x64():
    return (os.name == 'nt' and sys.getwindowsversion().major == 10 and
            platform.machine().lower() in ('amd64', 'x86_64') and sys.maxsize > 2**32)


def prerequisite_reason(game, hint, tmp):
    if not windows_x64():
        return 'Windows 10 or 11 x64 is required.'
    # This release emulates offline Xbox networking (v1.2.0 xnetworking.rs).
    # Do not put the proxy beside another title/launcher, or assume a missing game is safe.
    manifest = game / 'MicrosoftGame.Config'
    try:
        if manifest.resolve() != manifest or manifest.stat().st_size > 1024 * 1024:
            raise ValueError
        title = ET.parse(manifest)
        if (title.findtext('TitleId') != '7952987A' or not (game / 'game_scarlett_master.exe').is_file() or
                not any(e.get('Name') == 'game_scarlett_master.exe' for e in title.iter('Executable'))):
            raise ValueError
    except (OSError, ValueError, ET.ParseError):
        return 'The supported offline single-player Xbox title could not be verified.'
    try:
        report = tmp / 'gpu.xml'
        system = larp_nvidia._system32_dir()
        subprocess.run([str(system / 'dxdiag.exe'), '/whql:off', '/x', str(report)],
                       cwd=system, env=larp_nvidia._safe_subprocess_env(system), timeout=45, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if report.stat().st_size > 16 * 1024 * 1024:
            raise ValueError
        return graphics_reason(ET.parse(report), hint.gpu_names)
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError):
        return 'Windows could not verify Direct3D 12, HAGS and the NVIDIA driver.'


def unpack(archive, dest, spec):
    # Only constant, pinned member names become paths; ignore docs and all other proxies.
    names = set(spec.core_members + spec.optional_members) - {'version.dll', 'manifest.json'} | {PROXY}
    hashes = {}
    with zipfile.ZipFile(archive) as z:
        entries = z.namelist()
        if (len(entries) > 256 or len(set(entries)) != len(entries) or not names.issubset(entries) or
                any(n.startswith('dlssg_sm86/') and not n.endswith('/') and n not in names for n in entries) or
                sum(z.getinfo(n).file_size for n in names) > 384 * 1024**2):
            raise ValueError('Unexpected SM86 package layout.')
        for n in sorted(names):
            target = dest / ('winmm.dll' if n == PROXY else n)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, target.open('xb') as out:
                digest = hashlib.sha256()
                while chunk := src.read(1024**2):
                    out.write(chunk)
                    digest.update(chunk)
            if target.suffix == '.dll':  # User-editable settings are not managed.
                hashes[target.relative_to(dest).as_posix()] = digest.hexdigest()
    return hashes


def prepare(stage, game, session, download):
    """Return (enabled, status). A failed optional download never publishes a partial add-on."""
    hint = larp_framegen.frame_generation_hint()
    if not hint.auto_enable_dlss_fg:
        return False, None
    if (stage / SETTINGS).exists():
        return False, 'Existing LARP frame-generation settings left unchanged.'
    spec = hint.sm86_release
    native = hint.family == larp_framegen.RtxFamily.RTX_50 and spec is None
    if not native and not (hint.family == larp_framegen.RtxFamily.RTX_30 and spec == larp_framegen.SM86_RELEASE):
        return False, 'Frame generation left off: unrecognized GPU or release policy.'
    dest = stage / 'bin'
    enabled = False
    hashes = {}
    with tempfile.TemporaryDirectory(dir=stage.parent) as work:
        tmp = Path(work)
        reason = prerequisite_reason(game, hint, tmp)
        if native:
            if not reason and not (dest / 'dlss/nvngx_dlssg.dll').is_file():
                reason = 'The native DLSS frame-generation library is missing.'
            message = (f'Fresh profile: frame generation left off. {reason}' if reason else
                       'Fresh profile: native DLSS frame generation set to 2x (NGX). No SM86 add-on installed.')
            with (stage / NATIVE_RECEIPT).open('x', encoding='utf-8') as out:
                json.dump({'message': message}, out)
            return not reason, message + tier_note(hint) + ' ' + REQUIREMENTS
        if not reason and any((dest / n).exists() for n in (*ROOT_ITEMS, 'version.dll')):
            reason = 'An existing proxy or SM86 file would conflict; nothing was replaced.'
        if not reason:
            archive = tmp / 'sm86.zip'
            try:
                download(session, archive, asset=spec.archive)
                hashes = unpack(archive, tmp / 'files', spec)
            except ValueError as exc:
                reason = str(exc)
            except Exception:
                # Transport and archive errors vary across curl-cffi releases; do not
                # expose signed redirect URLs or attempt to install an incomplete zip.
                reason = 'The SM86 package could not be downloaded or unpacked.'
            else:
                # Stage is private under the install lock. Any promotion failure aborts
                # the entire unpublished runtime, including an already moved item.
                for n in ROOT_ITEMS:
                    (tmp / 'files' / n).rename(dest / n)
                enabled = True
    message = ('Fresh profile: DLSS frame generation set to 2x (NGX, SM86 v0.4.3).'
               if enabled else f'Fresh profile: frame generation left off. {reason}')
    with (stage / RECEIPT).open('x', encoding='utf-8') as out:
        json.dump({'archive_sha256': spec.archive.sha256 if enabled else None, 'message': message, 'files': hashes}, out)
    return enabled, message + tier_note(hint) + ' ' + REQUIREMENTS


def reuse_status(root):
    """Never repair an existing runtime; distinguish a matching install from a changed one."""
    receipt = root / RECEIPT
    if not receipt.exists():
        return None
    warning = 'Existing SM86 installation could not be verified; all files were left unchanged.'
    try:
        if receipt.resolve() != receipt or receipt.stat().st_size > 4096:
            return warning
        info = json.loads(receipt.read_text('utf-8'))
        if info['archive_sha256'] is None:
            return None  # Previously skipped; still no changes to existing settings.
        spec = larp_framegen.SM86_RELEASE
        expected = {'winmm.dll'} | {n for n in spec.core_members + spec.optional_members
                                    if n.startswith('dlssg_sm86/') and n.endswith('.dll')}
        if info['archive_sha256'] != spec.archive.sha256 or set(info['files']) != expected:
            return warning
        for n in expected:
            p = root / 'bin' / n
            if p.resolve() != p or not p.is_file():
                return warning
            with p.open('rb') as src:
                if hashlib.file_digest(src, 'sha256').hexdigest() != info['files'][n]:
                    return warning
        if not (root / 'bin/dlssg_sm86.ini').is_file():
            return warning
    except (OSError, KeyError, ValueError, TypeError):
        return warning
    return None


def tier_note(hint):
    tier = getattr(hint, 'shader_heap_tier', None)
    return f' Recommended shader heap: {tier.target_mb} MB.' if tier and tier.target_mb else ''


def guide(root, hint):
    message = str(hint)
    if getattr(hint, 'auto_enable_dlss_fg', False):
        native = hint.family == larp_framegen.RtxFamily.RTX_50
        mode = 'RTX 50-series: native DLSS 2x' if native else 'RTX 30-series: SM86 DLSS 2x'
        message = (f'{mode} can be enabled on a fresh install after the prerequisite checks.' if not root.exists()
                   else 'Existing LARP install: frame-generation settings are left unchanged.')
        path = root / (NATIVE_RECEIPT if native else RECEIPT)
        try:
            if path.resolve() == path and path.stat().st_size <= 4096:
                value = json.loads(path.read_text('utf-8')).get('message')
                if isinstance(value, str):
                    message = value
        except (OSError, ValueError, AttributeError):
            pass
    return message + tier_note(hint)
