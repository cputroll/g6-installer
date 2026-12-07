"""Safe fail-closed first-launch NVIDIA shader-heap check for pinned upstream larp.exe.

Detects Windows NVIDIA adapters and VRAM without PATH or environment fallbacks,
validates the pinned ``larp.exe`` binary against its expected SHA-256 digest,
and inspects the current driver profile via read-only ``larp.exe nv-profile``.

This module never executes elevated commands or mutates NVIDIA driver profiles.
When an eligible NVIDIA GPU lacks the required shader heap, it reports an
explicit ``ShaderHeapStatus.NEEDS_ADMIN_SETUP`` status with the exact target
tier (1024 or 2048 MiB) and manual command rather than implying automatic setup.
"""
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import hmac
import logging
import math
import os
from pathlib import Path
import re
import stat
import subprocess

logger = logging.getLogger(__name__)

KNOWN_PROFILE_NAME = 'Larp (shader heap)'
NVIDIA_VENDOR_ID = 0x10DE
DXGI_ADAPTER_FLAG_SOFTWARE = 0x2

# VRAM thresholds in MiB (accounting for DXGI WDDM reservation below physical VRAM):
#   >= 11 GiB (12 / 16 / 24 / 32 GB cards, incl. RTX 3090 24 GB) -> 2048 MiB
#   7..11 GiB (8 / 10 GB cards)                                  -> 1024 MiB
#   < 7 GiB                                                      -> not needed (driver default)
HIGH_VRAM_MIN_MIB = 11_264
MID_VRAM_MIN_MIB = 7_168
MAX_REASONABLE_VRAM_MIB = 1_048_576

MANUAL_SETUP_ARGS = {
    1024: 'nv-profile --mb 1024',
    2048: 'nv-profile --mb 2048',
}

MAX_LARP_EXE_BYTES = 128 * 1024 * 1024
NVIDIA_SMI_TIMEOUT_SEC = 10
QUERY_TIMEOUT_SEC = 15

_SHA256_RE = re.compile(r'^[0-9a-fA-F]{64}$')
_NO_PROFILE_RE = re.compile(r'(?im)^larp\.exe:\s+in no profile,\s+shader heap not set\b')
_IN_PROFILE_MB_RE = re.compile(
    r'(?im)^larp\.exe:\s+profile\s+"([^"]+)",\s+shader heap\s+(\d+)\s+MiB\b'
)
_IN_PROFILE_UNSET_RE = re.compile(
    r'(?im)^larp\.exe:\s+profile\s+"([^"]+)",\s+shader heap not set\b'
)

_CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)
_FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
_STATUS_DLL_NOT_FOUND = {0xC0000135, -1073741515}


class ShaderHeapStatus(StrEnum):
    """Structured outcome of read-only NVIDIA shader-heap verification."""
    ALREADY_READY = 'already_ready'
    NOT_NEEDED = 'not_needed'
    NEEDS_ADMIN_SETUP = 'needs_admin_setup'
    UNABLE_TO_VERIFY = 'unable_to_verify'


class ShaderHeapResult(str):
    """Backwards-compatible ``str`` carrying structured verification fields."""

    status: ShaderHeapStatus
    target_mb: int | None
    current_mb: int | None
    profile_name: str | None
    gpu_name: str | None
    vram_mib: int | None
    recommended_args: str | None
    detail: str | None

    def __new__(
        cls,
        message: str,
        *,
        status: ShaderHeapStatus,
        target_mb: int | None = None,
        current_mb: int | None = None,
        profile_name: str | None = None,
        gpu_name: str | None = None,
        vram_mib: int | None = None,
        recommended_args: str | None = None,
        detail: str | None = None,
    ) -> 'ShaderHeapResult':
        obj = super().__new__(cls, message)
        obj.status = ShaderHeapStatus(status)
        obj.target_mb = target_mb
        obj.current_mb = current_mb
        obj.profile_name = profile_name
        obj.gpu_name = gpu_name
        obj.vram_mib = vram_mib
        obj.recommended_args = recommended_args
        obj.detail = detail
        return obj

    @property
    def message(self) -> str:
        return str(self)

    def __repr__(self) -> str:
        return (
            f'ShaderHeapResult(status={self.status.value!r}, target_mb={self.target_mb!r}, '
            f'current_mb={self.current_mb!r}, profile_name={self.profile_name!r}, '
            f'recommended_args={self.recommended_args!r}, message={str(self)!r})'
        )


@dataclass(frozen=True)
class GpuDetection:
    """Result of Windows GPU / VRAM detection."""
    status: str  # 'nvidia', 'no_nvidia', 'unknown'
    name: str | None = None
    vram_mib: int | None = None
    source: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class ProfileState:
    """Parsed result of read-only ``larp.exe nv-profile``."""
    status: str  # 'no_profile', 'in_profile', 'no_nvidia_driver', 'unknown'
    profile_name: str | None = None
    heap_mb: int | None = None
    raw_output: str = ''
    detail: str | None = None


class _TrustedPathError(OSError):
    """Raised internally when a trusted Windows system directory cannot be resolved."""


class _IntegrityError(ValueError):
    """Raised internally when the target binary fails validation or SHA-256 pinning."""


class _GUID(ctypes.Structure):
    _fields_ = [
        ('Data1', wintypes.DWORD),
        ('Data2', wintypes.WORD),
        ('Data3', wintypes.WORD),
        ('Data4', ctypes.c_ubyte * 8),
    ]


class _LUID(ctypes.Structure):
    _fields_ = [
        ('LowPart', wintypes.DWORD),
        ('HighPart', wintypes.LONG),
    ]


class _DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ('Description', wintypes.WCHAR * 128),
        ('VendorId', wintypes.UINT),
        ('DeviceId', wintypes.UINT),
        ('SubSysId', wintypes.UINT),
        ('Revision', wintypes.UINT),
        ('DedicatedVideoMemory', ctypes.c_size_t),
        ('DedicatedSystemMemory', ctypes.c_size_t),
        ('SharedSystemMemory', ctypes.c_size_t),
        ('AdapterLuid', _LUID),
        ('Flags', wintypes.UINT),
    ]


_IID_IDXGIFACTORY1 = _GUID(
    0x770AAE78, 0xF26F, 0x4DBA,
    (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87),
)
_FOLDERID_PROGRAM_FILES = _GUID(
    0x905E63B6, 0xC1BF, 0x494E,
    (ctypes.c_ubyte * 8)(0xB2, 0x9C, 0x65, 0xB7, 0x32, 0xD3, 0xD2, 0x1A),
)


def _is_reparse_or_symlink(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, 'st_file_attributes', 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _ancestors_have_no_reparse(path: Path) -> bool:
    """True if every non-root ancestor directory exists and is not a symlink/reparse point."""
    for parent in path.parents:
        if parent == parent.parent:
            continue
        try:
            pst = os.lstat(parent)
        except OSError:
            return False
        if not stat.S_ISDIR(pst.st_mode) or _is_reparse_or_symlink(pst):
            return False
    return True


def _is_plain_directory(path: Path) -> bool:
    """True if path is an absolute non-UNC directory with no symlink/reparse point components."""
    try:
        if not path.is_absolute() or str(path).startswith('\\\\'):
            return False
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or _is_reparse_or_symlink(st):
        return False
    return _ancestors_have_no_reparse(path)


def _is_plain_regular_file(path: Path) -> bool:
    """True if path is an absolute non-UNC regular file with no symlink/reparse components."""
    try:
        if not path.is_absolute() or str(path).startswith('\\\\'):
            return False
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or _is_reparse_or_symlink(st):
        return False
    return _ancestors_have_no_reparse(path)


def _system32_dir() -> Path:
    """Return the trusted Windows System32 directory via GetSystemDirectoryW.

    Fails closed without falling back to environment variables or hardcoded paths.
    """
    if os.name != 'nt':
        raise _TrustedPathError('trusted System32 lookup requires Windows')
    try:
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.GetSystemDirectoryW.argtypes = (wintypes.LPWSTR, wintypes.UINT)
        k32.GetSystemDirectoryW.restype = wintypes.UINT
        buf = ctypes.create_unicode_buffer(32768)
        length = k32.GetSystemDirectoryW(buf, len(buf))
    except OSError as exc:
        raise _TrustedPathError(f'GetSystemDirectoryW failed: {exc}') from exc

    if not (0 < length < len(buf)):
        err = ctypes.get_last_error()
        raise _TrustedPathError(
            f'GetSystemDirectoryW returned invalid length {length} (Win32 error {err})'
        )

    candidate = Path(buf.value)
    if not _is_plain_directory(candidate):
        raise _TrustedPathError(f'resolved System32 path is not a plain directory: {candidate}')
    return candidate


def _program_files_dir(system32: Path) -> Path | None:
    """Return the trusted Program Files directory via SHGetKnownFolderPath (no env fallback)."""
    if os.name != 'nt':
        return None
    shell32_path = system32 / 'shell32.dll'
    ole32_path = system32 / 'ole32.dll'
    if not (_is_plain_regular_file(shell32_path) and _is_plain_regular_file(ole32_path)):
        return None
    try:
        shell32 = ctypes.WinDLL(str(shell32_path), use_last_error=True)
        ole32 = ctypes.WinDLL(str(ole32_path), use_last_error=True)
        shell32.SHGetKnownFolderPath.argtypes = (
            ctypes.POINTER(_GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(wintypes.LPWSTR),
        )
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
        ptr = wintypes.LPWSTR()
        hr = shell32.SHGetKnownFolderPath(
            ctypes.byref(_FOLDERID_PROGRAM_FILES), 0, None, ctypes.byref(ptr),
        )
        if hr == 0 and ptr.value:
            try:
                candidate = Path(ptr.value)
                if _is_plain_directory(candidate):
                    return candidate
            finally:
                ole32.CoTaskMemFree(ptr)
    except OSError:
        return None
    return None


def _safe_subprocess_env(system32: Path) -> dict[str, str]:
    """Return a clean environment preserving Windows DRS vars while locking PATH/SystemRoot."""
    locked = {'PATH', 'SYSTEMROOT', 'WINDIR'}
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith('LARP_') and k.upper() not in locked
    }
    win_root = str(system32.parent)
    env['PATH'] = f'{system32};{win_root}'
    env['SystemRoot'] = win_root
    env['WINDIR'] = win_root
    return env


def _trusted_nvidia_smi_paths(system32: Path | None = None) -> list[Path]:
    """Return trusted absolute candidate paths for NVIDIA's nvidia-smi.exe."""
    sys32 = system32 if system32 is not None else _system32_dir()
    candidates = [sys32 / 'nvidia-smi.exe']
    pf = _program_files_dir(sys32)
    if pf is not None:
        candidates.append(pf / 'NVIDIA Corporation' / 'NVSMI' / 'nvidia-smi.exe')
    return candidates


def parse_nvidia_smi_output(text: str) -> tuple[list[tuple[str, int]], str | None]:
    """Parse ``nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits``.

    Returns ``(valid_gpus, first_name_without_vram)``.
    """
    valid: list[tuple[str, int]] = []
    seen_without_vram: str | None = None
    for raw_line in (text or '').splitlines():
        line = raw_line.strip()
        if not line or ',' not in line:
            continue
        name_part, mem_part = line.rsplit(',', 1)
        name = name_part.strip()
        mem_str = mem_part.strip()
        if not name:
            continue
        try:
            mem_val = float(mem_str)
        except ValueError:
            if seen_without_vram is None:
                seen_without_vram = name
            continue
        if not math.isfinite(mem_val) or mem_val <= 0 or mem_val > MAX_REASONABLE_VRAM_MIB:
            if seen_without_vram is None:
                seen_without_vram = name
            continue
        valid.append((name, int(round(mem_val))))
    return valid, seen_without_vram


def _detect_via_nvidia_smi() -> GpuDetection | None:
    """Query vendor nvidia-smi from a trusted absolute path (no PATH search)."""
    try:
        system32 = _system32_dir()
    except OSError as exc:
        logger.warning('failing trusted System32 lookup before nvidia-smi: %s', exc)
        return None
    smi_path = next((p for p in _trusted_nvidia_smi_paths(system32) if _is_plain_regular_file(p)), None)
    if smi_path is None:
        return None
    try:
        proc = subprocess.run(
            [str(smi_path), '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'],
            cwd=str(system32),
            env=_safe_subprocess_env(system32),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=NVIDIA_SMI_TIMEOUT_SEC,
            creationflags=_CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning('failing nvidia-smi query at %s: %s', smi_path, exc)
        return None
    if proc.returncode != 0:
        logger.warning('failing nvidia-smi query with exit code %s', proc.returncode)
        return None
    valid, seen_without_vram = parse_nvidia_smi_output(proc.stdout)
    if valid:
        best_name, best_vram = max(valid, key=lambda item: item[1])
        return GpuDetection(
            status='nvidia',
            name=best_name,
            vram_mib=best_vram,
            source='nvidia-smi',
        )
    if seen_without_vram:
        return GpuDetection(
            status='unknown',
            name=seen_without_vram,
            vram_mib=None,
            source='nvidia-smi',
            detail='nvidia-smi reported an NVIDIA GPU without numeric VRAM',
        )
    return None


def _enumerate_dxgi_adapters() -> list[tuple[str, int, int, int]]:
    """Enumerate Windows DXGI adapters as ``(name, vendor_id, vram_mib, flags)``."""
    if os.name != 'nt':
        raise _TrustedPathError('DXGI adapter enumeration requires Windows')
    dxgi_path = _system32_dir() / 'dxgi.dll'
    if not _is_plain_regular_file(dxgi_path):
        raise _TrustedPathError(f'trusted dxgi.dll not found: {dxgi_path}')
    dxgi = ctypes.WinDLL(str(dxgi_path))
    dxgi.CreateDXGIFactory1.argtypes = (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    dxgi.CreateDXGIFactory1.restype = ctypes.c_long

    factory = ctypes.c_void_p()
    hr = dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFACTORY1), ctypes.byref(factory))
    if hr < 0 or not factory.value:
        raise OSError(f'CreateDXGIFactory1 failed with HRESULT 0x{hr & 0xFFFFFFFF:08X}')

    adapters: list[tuple[str, int, int, int]] = []
    vtbl = ctypes.cast(
        ctypes.cast(factory, ctypes.POINTER(ctypes.c_void_p))[0],
        ctypes.POINTER(ctypes.c_void_p),
    )
    release_factory = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtbl[2])
    enum_adapters1 = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
    )(vtbl[12])
    try:
        index = 0
        while True:
            adapter = ctypes.c_void_p()
            hr_enum = enum_adapters1(factory, index, ctypes.byref(adapter))
            if hr_enum != 0 or not adapter.value:
                break
            avtbl = ctypes.cast(
                ctypes.cast(adapter, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            release_adapter = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(avtbl[2])
            get_desc1 = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_DXGI_ADAPTER_DESC1)
            )(avtbl[10])
            try:
                desc = _DXGI_ADAPTER_DESC1()
                if get_desc1(adapter, ctypes.byref(desc)) == 0:
                    vram_mib = int(desc.DedicatedVideoMemory) // (1024 * 1024)
                    adapters.append((
                        str(desc.Description).strip(),
                        int(desc.VendorId),
                        vram_mib,
                        int(desc.Flags),
                    ))
            finally:
                release_adapter(adapter)
            index += 1
    finally:
        release_factory(factory)
    return adapters


def _detect_via_dxgi() -> GpuDetection:
    """Inspect Windows hardware display adapters via trusted System32 dxgi.dll."""
    try:
        adapters = _enumerate_dxgi_adapters()
    except OSError as exc:
        logger.warning('failing DXGI adapter enumeration: %s', exc)
        return GpuDetection(status='unknown', source='dxgi', detail=str(exc))

    hw_adapters = [
        (name, vendor_id, vram_mib)
        for name, vendor_id, vram_mib, flags in adapters
        if not (flags & DXGI_ADAPTER_FLAG_SOFTWARE)
    ]
    if not hw_adapters:
        return GpuDetection(
            status='unknown',
            source='dxgi',
            detail='no hardware display adapters reported by DXGI',
        )

    nvidia = [(name, vram_mib) for name, vid, vram_mib in hw_adapters if vid == NVIDIA_VENDOR_ID]
    if nvidia:
        best_name, best_vram = max(nvidia, key=lambda item: item[1])
        if 0 < best_vram <= MAX_REASONABLE_VRAM_MIB:
            return GpuDetection(
                status='nvidia',
                name=best_name or 'NVIDIA GPU',
                vram_mib=best_vram,
                source='dxgi',
            )
        return GpuDetection(
            status='unknown',
            name=best_name or 'NVIDIA GPU',
            vram_mib=None,
            source='dxgi',
            detail='DXGI reported NVIDIA adapter without valid dedicated VRAM',
        )

    other_name = hw_adapters[0][0] or 'non-NVIDIA GPU'
    return GpuDetection(
        status='no_nvidia',
        name=other_name,
        vram_mib=None,
        source='dxgi',
        detail=f'detected only non-NVIDIA hardware adapter ({other_name})',
    )


def detect_nvidia_gpu() -> GpuDetection:
    """Detect NVIDIA adapter and VRAM using trusted nvidia-smi with DXGI fallback."""
    smi = _detect_via_nvidia_smi()
    if smi is not None and smi.status == 'nvidia' and smi.vram_mib:
        return smi

    dxgi = _detect_via_dxgi()
    if dxgi.status == 'nvidia' and dxgi.vram_mib:
        return dxgi

    if smi is not None and smi.name:
        return GpuDetection(
            status='unknown',
            name=smi.name,
            vram_mib=None,
            source=smi.source,
            detail='NVIDIA GPU detected but VRAM could not be determined',
        )
    return dxgi


def choose_target_mb(vram_mib: int | None) -> int | None:
    """Choose the upstream shader-heap tier (2048 or 1024 MiB) or None if below threshold."""
    if vram_mib is None or not isinstance(vram_mib, int) or isinstance(vram_mib, bool):
        return None
    if vram_mib >= HIGH_VRAM_MIN_MIB:
        return 2048
    if vram_mib >= MID_VRAM_MIN_MIB:
        return 1024
    return None


def parse_nv_profile_output(text: str) -> ProfileState:
    """Parse output from read-only ``larp.exe nv-profile``."""
    output = (text or '').strip()
    lower = output.lower()
    if (
        'nvapi64.dll is not on this pc' in lower
        or 'no nvidia driver' in lower
        or 'no nvidia card in use' in lower
    ):
        return ProfileState(status='no_nvidia_driver', raw_output=output)

    matches: list[ProfileState] = []
    for _ in _NO_PROFILE_RE.finditer(output):
        matches.append(
            ProfileState(status='no_profile', profile_name=None, heap_mb=None, raw_output=output)
        )
    for match in _IN_PROFILE_MB_RE.finditer(output):
        matches.append(
            ProfileState(
                status='in_profile',
                profile_name=match.group(1),
                heap_mb=int(match.group(2)),
                raw_output=output,
            )
        )
    for match_unset in _IN_PROFILE_UNSET_RE.finditer(output):
        matches.append(
            ProfileState(
                status='in_profile',
                profile_name=match_unset.group(1),
                heap_mb=None,
                raw_output=output,
            )
        )

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        return ProfileState(
            status='unknown',
            raw_output=output,
            detail='ambiguous nv-profile output',
        )

    return ProfileState(
        status='unknown',
        raw_output=output,
        detail='unrecognized nv-profile output',
    )


def _validate_inputs(exe: Path | str, expected_sha256: str) -> tuple[Path, str]:
    """Validate exe path shape and pinned SHA-256 hex before any file I/O."""
    if not isinstance(expected_sha256, str):
        raise _IntegrityError('expected_sha256 must be a 64-character hex SHA-256 string')
    normalized_sha = expected_sha256.strip().lower()
    if not _SHA256_RE.fullmatch(normalized_sha):
        raise _IntegrityError('expected_sha256 must be a valid 64-character hex SHA-256 digest')

    try:
        exe_path = Path(exe)
    except TypeError as exc:
        raise _IntegrityError('larp.exe path must be a Path or string') from exc

    if not exe_path.is_absolute() or str(exe_path).startswith('\\\\'):
        raise _IntegrityError('larp.exe path must be a local absolute path')
    if exe_path.name.casefold() != 'larp.exe':
        raise _IntegrityError('only the pinned larp.exe executable is permitted')
    return exe_path, normalized_sha


def _verify_larp_exe(exe_path: Path, expected_sha256: str) -> None:
    """Verify ``exe_path`` is a plain regular file matching the compiled-in SHA-256."""
    if not _is_plain_regular_file(exe_path):
        raise _IntegrityError(
            f'pinned larp.exe is missing or not a plain regular file: {exe_path}'
        )

    digest = hashlib.sha256()
    total = 0
    try:
        with exe_path.open('rb') as stream:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_LARP_EXE_BYTES:
                    raise _IntegrityError('larp.exe exceeds maximum allowed size')
                digest.update(chunk)
    except _IntegrityError:
        raise
    except OSError as exc:
        raise _IntegrityError(f'could not read larp.exe: {exc}') from exc

    actual = digest.hexdigest().lower()
    if not hmac.compare_digest(actual, expected_sha256):
        raise _IntegrityError(
            f'larp.exe SHA-256 mismatch (expected {expected_sha256[:12]}..., got {actual[:12]}...)'
        )


def query_nv_profile(exe_path: Path, timeout_sec: int = QUERY_TIMEOUT_SEC) -> ProfileState:
    """Run strictly read-only ``larp.exe nv-profile`` from a trusted working directory."""
    if os.name != 'nt':
        return ProfileState(status='unknown', detail='nv-profile inspection requires Windows')
    if (
        not exe_path.is_absolute()
        or str(exe_path).startswith('\\\\')
        or exe_path.name.casefold() != 'larp.exe'
    ):
        return ProfileState(status='unknown', detail='refused to query non-larp.exe path')
    try:
        system32 = _system32_dir()
    except OSError as exc:
        return ProfileState(status='unknown', detail=f'trusted System32 lookup failed: {exc}')

    try:
        proc = subprocess.run(
            [str(exe_path), 'nv-profile'],
            cwd=str(system32),
            env=_safe_subprocess_env(system32),
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout_sec,
            creationflags=_CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except subprocess.TimeoutExpired:
        return ProfileState(
            status='unknown',
            detail=f'nv-profile query timed out after {timeout_sec}s',
        )
    except OSError as exc:
        return ProfileState(status='unknown', detail=f'failed to run larp.exe nv-profile: {exc}')

    if proc.returncode in _STATUS_DLL_NOT_FOUND:
        return ProfileState(
            status='unknown',
            raw_output=(proc.stderr or proc.stdout or '').strip(),
            detail='missing system Visual C++ runtime DLLs in System32 (STATUS_DLL_NOT_FOUND)',
        )

    combined = '\n'.join(part for part in (proc.stdout, proc.stderr) if part).strip()
    parsed = parse_nv_profile_output(combined)
    if parsed.status == 'no_nvidia_driver':
        return parsed
    if proc.returncode != 0:
        return ProfileState(
            status='unknown',
            raw_output=combined,
            detail=f'larp.exe nv-profile exited with code {proc.returncode}',
        )
    return parsed


def check_shader_heap(exe: Path | str, expected_sha256: str) -> ShaderHeapResult:
    """Inspect NVIDIA shader-heap readiness for ``larp.exe`` without elevating or mutating.

    Returns a ``ShaderHeapResult`` (a backwards-compatible ``str`` carrying a
    ``ShaderHeapStatus`` enum in ``.status`` and structured metadata) and never
    raises for ordinary operational or verification failures.
    """
    try:
        if os.name != 'nt':
            return ShaderHeapResult(
                'NVIDIA shader heap verification failed: Windows is required.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                detail='Windows is required',
            )

        try:
            exe_path, pinned_sha = _validate_inputs(exe, expected_sha256)
        except _IntegrityError as exc:
            logger.warning('rejecting invalid NVIDIA check inputs: %s', exc)
            return ShaderHeapResult(
                f'NVIDIA shader heap verification failed: {exc}.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                detail=str(exc),
            )

        try:
            _system32_dir()
        except OSError as exc:
            logger.warning('failing trusted System32 lookup: %s', exc)
            return ShaderHeapResult(
                f'NVIDIA shader heap verification failed: {exc}.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                detail=str(exc),
            )

        gpu = detect_nvidia_gpu()
        if gpu.status == 'no_nvidia':
            logger.info('skipping NVIDIA shader heap check: no NVIDIA GPU detected')
            return ShaderHeapResult(
                'NVIDIA shader heap setup not needed: no NVIDIA GPU detected.',
                status=ShaderHeapStatus.NOT_NEEDED,
                gpu_name=gpu.name,
                detail=gpu.detail,
            )
        if gpu.status != 'nvidia' or gpu.vram_mib is None:
            reason = gpu.detail or 'could not determine GPU vendor or VRAM'
            logger.warning('failing NVIDIA GPU/VRAM detection: %s', reason)
            return ShaderHeapResult(
                f'NVIDIA shader heap verification failed: {reason}.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                gpu_name=gpu.name,
                detail=reason,
            )

        target_mb = choose_target_mb(gpu.vram_mib)
        if target_mb is None:
            logger.info(
                'skipping NVIDIA shader heap requirement for %s (%s MiB VRAM)',
                gpu.name, gpu.vram_mib,
            )
            return ShaderHeapResult(
                f'NVIDIA shader heap setup not needed: detected {gpu.name} '
                f'({gpu.vram_mib} MiB VRAM), below the 8 GB threshold.',
                status=ShaderHeapStatus.NOT_NEEDED,
                gpu_name=gpu.name,
                vram_mib=gpu.vram_mib,
                detail='GPU VRAM is below the 8 GB shader-heap threshold',
            )

        try:
            _verify_larp_exe(exe_path, pinned_sha)
        except _IntegrityError as exc:
            logger.warning('failing larp.exe integrity verification: %s', exc)
            return ShaderHeapResult(
                f'NVIDIA shader heap verification failed: {exc}.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                target_mb=target_mb,
                gpu_name=gpu.name,
                vram_mib=gpu.vram_mib,
                detail=str(exc),
            )

        profile = query_nv_profile(exe_path)
        if profile.status == 'no_nvidia_driver':
            reason = (
                f'detected {gpu.name}, but no active NVIDIA driver (nvapi64.dll) '
                'was available to verify the profile'
            )
            logger.warning('failing NVIDIA profile inspection: %s', reason)
            return ShaderHeapResult(
                f'NVIDIA shader heap verification failed: {reason}.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                target_mb=target_mb,
                gpu_name=gpu.name,
                vram_mib=gpu.vram_mib,
                detail=reason,
            )

        if profile.status == 'unknown':
            reason = profile.detail or 'could not read current NVIDIA profile state'
            logger.warning('failing NVIDIA profile inspection: %s', reason)
            return ShaderHeapResult(
                f'NVIDIA shader heap verification failed: {reason}.',
                status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                target_mb=target_mb,
                gpu_name=gpu.name,
                vram_mib=gpu.vram_mib,
                detail=reason,
            )

        if profile.status == 'in_profile':
            if profile.heap_mb is not None and profile.heap_mb >= target_mb:
                logger.info(
                    'keeping existing NVIDIA shader heap %s MiB in profile %s',
                    profile.heap_mb, profile.profile_name,
                )
                return ShaderHeapResult(
                    f'NVIDIA shader heap already ready: {profile.heap_mb} MiB '
                    f'in profile "{profile.profile_name}" (target {target_mb} MiB).',
                    status=ShaderHeapStatus.ALREADY_READY,
                    target_mb=target_mb,
                    current_mb=profile.heap_mb,
                    profile_name=profile.profile_name,
                    gpu_name=gpu.name,
                    vram_mib=gpu.vram_mib,
                )
            if profile.profile_name != KNOWN_PROFILE_NAME:
                current_desc = (
                    f'{profile.heap_mb} MiB'
                    if profile.heap_mb is not None
                    else 'unset (driver default 512 MiB)'
                )
                reason = (
                    f'larp.exe is assigned to unknown profile "{profile.profile_name}" '
                    f'with shader heap {current_desc} (target {target_mb} MiB); left untouched'
                )
                logger.warning('refusing unknown NVIDIA profile %s for larp.exe', profile.profile_name)
                return ShaderHeapResult(
                    f'NVIDIA shader heap verification failed: {reason}.',
                    status=ShaderHeapStatus.UNABLE_TO_VERIFY,
                    target_mb=target_mb,
                    current_mb=profile.heap_mb,
                    profile_name=profile.profile_name,
                    gpu_name=gpu.name,
                    vram_mib=gpu.vram_mib,
                    detail=reason,
                )

        recommended_args = MANUAL_SETUP_ARGS[target_mb]
        if profile.status == 'in_profile' and profile.heap_mb is not None:
            current_desc = f'currently {profile.heap_mb} MiB in "{profile.profile_name}"'
        elif profile.status == 'in_profile':
            current_desc = f'currently unset in "{profile.profile_name}"'
        else:
            current_desc = 'no NVIDIA profile configured'

        detail = f'administrator setup required for {target_mb} MiB tier ({current_desc})'
        logger.info(
            'requiring manual administrator NVIDIA shader heap setup %s MiB for %s (%s MiB VRAM)',
            target_mb, gpu.name, gpu.vram_mib,
        )
        return ShaderHeapResult(
            f'NVIDIA shader heap setup failed: administrator setup required '
            f'(target {target_mb} MiB for {gpu.name}, {gpu.vram_mib} MiB VRAM; {current_desc}). '
            f'No automatic change was made; run "larp.exe {recommended_args}" as administrator.',
            status=ShaderHeapStatus.NEEDS_ADMIN_SETUP,
            target_mb=target_mb,
            current_mb=profile.heap_mb,
            profile_name=profile.profile_name,
            gpu_name=gpu.name,
            vram_mib=gpu.vram_mib,
            recommended_args=recommended_args,
            detail=detail,
        )
    except Exception as exc:  # noqa: BLE001 - public contract forbids raising on ordinary failure
        logger.warning('failing NVIDIA shader heap check unexpectedly: %s', exc)
        return ShaderHeapResult(
            f'NVIDIA shader heap verification failed: {exc}.',
            status=ShaderHeapStatus.UNABLE_TO_VERIFY,
            detail=str(exc),
        )


def ensure_shader_heap(exe: Path | str, expected_sha256: str) -> ShaderHeapResult:
    """Backwards-compatible entrypoint returning a ``ShaderHeapResult`` (``str`` subclass)."""
    return check_shader_heap(exe, expected_sha256)
