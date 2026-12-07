"""Package the built launcher for self-update without publishing anything."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parent
EXE = 'g6-installer.exe'


def version(file):
    match = re.search(r'''^APP_VERSION = (["'])(\d+\.\d+\.\d+)\1\s*$''',
                      (ROOT / 'src' / file).read_text(encoding='utf-8'), re.MULTILINE)
    if not match:
        raise ValueError(f'Cannot read APP_VERSION in src/{file}')
    return match[2]


def exe_version(exe):
    result = subprocess.run([str(exe), '--cli', '--version'], capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or '').strip()
        raise ValueError(f'{exe.name} --cli --version exited {result.returncode}: {detail}')
    reported = result.stdout.strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', reported):
        raise ValueError(f'Unexpected {exe.name} --cli --version output: {reported!r}')
    return reported


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path, nargs='?', default=ROOT / 'dist' / EXE)
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    parser.add_argument('--tag', help='assert release tag/version (vX.Y.Z or X.Y.Z) matches source and EXE')
    args = parser.parse_args()
    if not args.exe.is_file():
        parser.error(f'Launcher executable not found: {args.exe}')
    try:
        gui, cli = version('launcher.py'), version('Get-HeyListen.py')
        built = exe_version(args.exe)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        parser.error(str(error))
    if gui != cli:
        parser.error(f'APP_VERSION mismatch: launcher.py={gui}, Get-HeyListen.py={cli}')
    if built != gui:
        parser.error(f'Built EXE version mismatch: {args.exe.name}={built}, source APP_VERSION={gui}')
    if args.tag:
        match = re.fullmatch(r'v?(\d+\.\d+\.\d+)', args.tag.strip())
        if not match:
            parser.error(f'Invalid --tag value (expected vX.Y.Z or X.Y.Z): {args.tag!r}')
        if match[1] != built:
            parser.error(f'Release tag mismatch: --tag={args.tag} expects {match[1]}, built EXE is {built}')
    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.out / 'g6-installer.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.write(args.exe, EXE)
    with archive.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    (args.out / 'SHA256SUMS.txt').write_bytes(f'{digest}  {archive.name}\r\n'.encode('ascii'))


if __name__ == '__main__':
    main()
