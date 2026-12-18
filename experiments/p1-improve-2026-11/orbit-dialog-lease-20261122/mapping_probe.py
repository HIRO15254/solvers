"""Check whether Windows share-read-only pins bytes against an existing mapping."""
import ctypes
from ctypes import wintypes
import mmap
import os
from pathlib import Path

assert os.name == 'nt'
p = Path('runs/p1-wave4-lease/mapping-test.bin').resolve()
assert not Path('runs/p1-continuation/stop').exists()
p.write_bytes(b'original')
k = ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k.CreateFileW.restype = wintypes.HANDLE
k.CloseHandle.argtypes = [wintypes.HANDLE]
k.CloseHandle.restype = wintypes.BOOL
with p.open('r+b') as f:
    m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_WRITE)
h = k.CreateFileW(str(p), 0x80000000, 1, None, 3, 0x80, None)
try:
    assert h == ctypes.c_void_p(-1).value, 'writable mapping did not block lease'
    error = ctypes.get_last_error()
    assert error == 32, error
    print('existing writable mapping: lease refused with WinError', error)
finally:
    if h != ctypes.c_void_p(-1).value:
        k.CloseHandle(h)
    m.close()
h = k.CreateFileW(str(p), 0x80000000, 1, None, 3, 0x80, None)
try:
    assert h != ctypes.c_void_p(-1).value, ctypes.get_last_error()
    print('after mapping closed: lease acquired')
finally:
    if h != ctypes.c_void_p(-1).value:
        k.CloseHandle(h)
    p.unlink()
