"""让 Windows 透明压缩本项目的 CSV，保留普通 CSV 的读写方式。"""

import ctypes
import os
import stat
from ctypes import wintypes


if os.name == "nt":
    import msvcrt

    _control = ctypes.WinDLL("kernel32", use_last_error=True).DeviceIoControl
    _control.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                         wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPVOID]
    _control.restype = wintypes.BOOL
    FSCTL_SET_COMPRESSION = 0x0009C040
    COMPRESSION_FORMAT_DEFAULT = 1


def compressCsv(file) -> bool:
    """在写入前用已有的读写句柄设置压缩。不支持时继续写普通 CSV。"""
    if os.name != "nt":
        return False
    try:
        fd = file.fileno()
        attributes = os.fstat(fd).st_file_attributes
        if attributes & stat.FILE_ATTRIBUTE_COMPRESSED:
            return True
        if attributes & stat.FILE_ATTRIBUTE_ENCRYPTED:
            return False
        mode = wintypes.USHORT(COMPRESSION_FORMAT_DEFAULT)
        returned = wintypes.DWORD()
        return bool(_control(msvcrt.get_osfhandle(fd), FSCTL_SET_COMPRESSION,
                             ctypes.byref(mode), ctypes.sizeof(mode), None, 0,
                             ctypes.byref(returned), None))
    except OSError:
        return False
