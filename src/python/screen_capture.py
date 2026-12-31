"""按需从 Windows 主屏取样，每个区域只输出 8×8 个采样点。"""

import ctypes
from contextlib import contextmanager
from ctypes import wintypes


_sampleSide = 8
_maxBlocks = 1024
_sampleBytes = _sampleSide * _sampleSide * 4
_colorOnColor = 3
_screenCopy = 0x00CC0020 | 0x40000000  # SRCCOPY | CAPTUREBLT
_perMonitorAware = -3


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG),
                ("height", wintypes.LONG), ("planes", wintypes.WORD),
                ("bitCount", wintypes.WORD), ("compression", wintypes.DWORD),
                ("imageSize", wintypes.DWORD), ("xPelsPerMeter", wintypes.LONG),
                ("yPelsPerMeter", wintypes.LONG), ("colorsUsed", wintypes.DWORD),
                ("colorsImportant", wintypes.DWORD)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("header", _BitmapInfoHeader), ("colors", wintypes.DWORD * 1)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.GetPhysicalCursorPos.argtypes = [wintypes.LPPOINT]
user32.GetPhysicalCursorPos.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int

_setThreadDpi = getattr(user32, "SetThreadDpiAwarenessContext", None)
if _setThreadDpi is not None:
    _setThreadDpi.argtypes = [ctypes.c_void_p]
    _setThreadDpi.restype = ctypes.c_void_p

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(_BitmapInfo), wintypes.UINT,
                                 ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetStretchBltMode.restype = ctypes.c_int
gdi32.StretchBlt.argtypes = ([wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC] +
                             [ctypes.c_int] * 4 + [wintypes.DWORD])
gdi32.StretchBlt.restype = wintypes.BOOL
gdi32.GdiFlush.argtypes = []
gdi32.GdiFlush.restype = wintypes.BOOL


def _require(result, operation):
    if not result:
        raise OSError(f"{operation} 失败")
    return result


@contextmanager
def _physicalDpi():
    if _setThreadDpi is None:
        raise OSError("当前 Windows 版本不支持线程 DPI 上下文")
    previous = _require(_setThreadDpi(_perMonitorAware), "SetThreadDpiAwarenessContext")
    try:
        yield
    finally:
        _require(_setThreadDpi(previous), "恢复线程 DPI 上下文")


def _screenSize() -> tuple[int, int]:
    monitor = _require(user32.MonitorFromPoint(wintypes.POINT(0, 0), 1), "MonitorFromPoint")
    info = _MonitorInfo(ctypes.sizeof(_MonitorInfo))
    _require(user32.GetMonitorInfoW(monitor, ctypes.byref(info)), "GetMonitorInfoW")
    bounds = info.monitor
    return bounds.right - bounds.left, bounds.bottom - bounds.top


def getScreenSize() -> tuple[int, int]:
    """返回主屏的物理像素宽高。"""
    with _physicalDpi():
        return _screenSize()


def getCursorPosition() -> tuple[int, int]:
    """返回以主屏左上角为原点的物理坐标，可超出主屏。"""
    point = wintypes.POINT()
    _require(user32.GetPhysicalCursorPos(ctypes.byref(point)), "GetPhysicalCursorPos")
    return point.x, point.y


def _selectBitmap(dc, bitmap):
    previous = gdi32.SelectObject(dc, bitmap)
    if not previous or previous == ctypes.c_void_p(-1).value:
        raise OSError("SelectObject 失败")
    return previous


def _captureFromDC(source, blocks: tuple[tuple[int, int, int, int], ...]) -> bytes:
    target = _require(gdi32.CreateCompatibleDC(source), "CreateCompatibleDC")
    bitmap = None
    previous = None
    try:
        # 负高度使 DIB 从顶行开始。纵向排列可让每块的 BGRA 数据连续存放。
        info = _BitmapInfo(_BitmapInfoHeader(ctypes.sizeof(_BitmapInfoHeader), _sampleSide,
                                              -_sampleSide * len(blocks), 1, 32))
        pixels = ctypes.c_void_p()
        bitmap = _require(gdi32.CreateDIBSection(target, ctypes.byref(info), 0,
                                                 ctypes.byref(pixels), None, 0), "CreateDIBSection")
        _require(pixels.value, "CreateDIBSection 像素地址")
        previous = _selectBitmap(target, bitmap)
        _require(gdi32.SetStretchBltMode(target, _colorOnColor), "SetStretchBltMode")
        for index, (left, top, right, bottom) in enumerate(blocks):
            _require(gdi32.StretchBlt(target, 0, index * _sampleSide, _sampleSide, _sampleSide,
                                     source, left, top, right - left, bottom - top, _screenCopy),
                     "StretchBlt")
        _require(gdi32.GdiFlush(), "GdiFlush")
        return ctypes.string_at(pixels, len(blocks) * _sampleBytes)
    finally:
        try:
            if previous:
                _selectBitmap(target, previous)
        finally:
            try:
                _require(gdi32.DeleteDC(target), "DeleteDC")
            finally:
                if bitmap:
                    _require(gdi32.DeleteObject(bitmap), "DeleteObject")


def _toRgb(block: bytes) -> bytes:
    rgb = bytearray(_sampleSide * _sampleSide * 3)
    rgb[0::3] = block[2::4]
    rgb[1::3] = block[1::4]
    rgb[2::3] = block[0::4]
    return bytes(rgb)


def _toGray(block: bytes) -> bytes:
    return bytes((299 * red + 587 * green + 114 * blue + 500) // 1000
                 for blue, green, red in zip(block[0::4], block[1::4], block[2::4]))


def captureBlocks(blocks: list[tuple[int, int, int, int]], color: str) -> list[bytes]:
    """采样主屏右下开区间，每块按行返回 64 字节 gray 或 192 字节 rgb。"""
    if color not in ("gray", "rgb"):
        raise ValueError("采样颜色必须为 gray 或 rgb")
    regions = tuple(tuple(block) for block in blocks[:_maxBlocks + 1])
    if len(regions) > _maxBlocks:
        raise ValueError("单次最多采样 1024 个区域")
    if not regions:
        return []

    with _physicalDpi():
        width, height = _screenSize()
        for region in regions:
            if len(region) != 4 or any(type(edge) is not int for edge in region):
                raise ValueError("采样区域必须包含四个整数坐标")
            left, top, right, bottom = region
            if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                raise ValueError("采样区域必须在主屏范围内，且宽高为正")
            if region == (0, 0, width, height):
                raise ValueError("单个采样区域不可覆盖整个主屏")

        source = _require(user32.GetDC(None), "GetDC")
        try:
            samples = _captureFromDC(source, regions)
        finally:
            _require(user32.ReleaseDC(None, source), "ReleaseDC")

    convert = _toGray if color == "gray" else _toRgb
    return [convert(samples[start:start + _sampleBytes])
            for start in range(0, len(samples), _sampleBytes)]
