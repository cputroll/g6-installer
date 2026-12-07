from pathlib import Path
from runpy import run_path
from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct,
    StringTable, VarFileInfo, VarStruct, VSVersionInfo)

src = Path(SPECPATH) / 'src'
read_version = run_path(str(src.parent / 'package-release.py'))['version']
version = read_version('launcher.py')
if version != read_version('Get-HeyListen.py'):
    raise ValueError('APP_VERSION mismatch between GUI and CLI')
file_version = version + '.0'
parts = tuple(map(int, file_version.split('.')))
fields = {'FileDescription': 'G6 Installer', 'ProductName': 'G6 Installer',
          'FileVersion': file_version, 'ProductVersion': file_version, 'InternalName': 'g6-installer',
          'OriginalFilename': 'g6-installer.exe', 'CompanyName': '', 'LegalCopyright': ''}
resource = VSVersionInfo(ffi=FixedFileInfo(filevers=parts, prodvers=parts, fileType=1), kids=[
    StringFileInfo([StringTable('040904B0', [StringStruct(k, v) for k, v in fields.items()])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
version_file = Path(workpath) / 'launcher-version.txt'
version_file.write_text(str(resource), encoding='utf-8')
import sysconfig
packages = Path(sysconfig.get_path('purelib'))
datas, binaries, hidden = collect_all('curl_cffi')
datas += [(str(src / 'Get-HeyListen.py'), '.'), (str(Path(SPECPATH) / 'assets/keyart-bg.png'), 'assets')]
binaries += [(str(src.parent / 'vendor/SDL2-2.30.10/SDL2.dll'), '.'),
             (str(packages / 'sdl2dll/dll/SDL2_ttf.dll'), '.'),
             (str(packages / 'sdl2dll/dll/SDL2_image.dll'), '.')]
a = Analysis([str(src / 'Get-HeyListen.py')], pathex=[str(src)],
             datas=datas, binaries=binaries, hiddenimports=hidden + ['launcher', 'install_scan_windows', 'game_channel', 'build_flags'])
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [], name='g6-installer',
          console=False, icon=str(Path(SPECPATH) / 'assets/g6-installer.ico'), version=str(version_file))
