"""PyInstaller layout and the Windows commit boundary for a launcher update."""
import ctypes
from ctypes import wintypes
import hashlib
from pathlib import Path
import shutil
import sys
import time


def is_file_lock(exc):
    return isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (32, 33)


def retry_locked(operation):
    for delay in (2, 4, 8, 16, 32, None):
        try:
            return operation()
        except OSError as exc:
            if delay is None or not is_file_lock(exc):
                raise
            time.sleep(delay)


def fingerprint(exe, internal):
    def digest(path):
        with path.open('rb') as f:
            return hashlib.file_digest(f, 'sha256').hexdigest()
    result = {'exe': digest(exe)}
    if internal:
        for path in internal.rglob('*'):
            if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('reparse point in launcher bundle')
            if path.is_file():
                result['_internal/' + path.relative_to(internal).as_posix()] = digest(path)
    return result


def running_internal(exe):
    # A onefile exe may sit next to someone else's _internal. Its actual
    # PyInstaller contents directory is the temporary _MEI... extraction.
    directory = Path(exe).parent / '_internal'
    contents = getattr(sys, '_MEIPASS', None)
    return directory if contents and Path(contents).resolve() == directory.resolve() else None


def copy_helper(source, stage):
    helper = stage / 'update-helper.exe'
    internal = running_internal(source)
    if internal:
        shutil.copytree(internal, stage / '_internal', copy_function=lambda a, b: retry_locked(lambda: shutil.copy2(a, b)))
    retry_locked(lambda: shutil.copy2(source, helper))
    return helper


def commit_moves(moves):
    """Commit related same-volume renames together, or leave all paths intact.

    The install root often also contains Game/ and saves. It cannot itself be
    renamed. On a volume without Windows transactional rename support, fail
    closed rather than leave an executable paired with the wrong DLLs.
    """
    ktm = ctypes.WinDLL('ktmw32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    handle = wintypes.HANDLE
    ktm.CreateTransaction.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPWSTR]
    ktm.CreateTransaction.restype = handle
    ktm.CommitTransaction.argtypes = [handle]
    ktm.RollbackTransaction.argtypes = [handle]
    kernel.CloseHandle.argtypes = [handle]
    move = kernel.MoveFileTransactedW
    move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD, handle]
    tx = ktm.CreateTransaction(None, None, 0, 0, 0, 0, None)
    if tx == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for source, dest, replace_existing in moves:
            if not move(str(source), str(dest), None, None, int(replace_existing), tx):
                raise ctypes.WinError(ctypes.get_last_error())
        if not ktm.CommitTransaction(tx):
            raise ctypes.WinError(ctypes.get_last_error())
    except BaseException:
        ktm.RollbackTransaction(tx)
        raise
    finally:
        kernel.CloseHandle(tx)
