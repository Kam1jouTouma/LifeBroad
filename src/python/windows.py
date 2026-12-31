import ctypes
from ctypes import wintypes


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
_EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_EnumWindowsProc, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, wintypes.LPDWORD]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int


def getForegroundKey():
    """返回前台窗口的 (PID, HWND)，标题只从同轮过滤后的窗口列表中取。"""
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    if hwnd and user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
        return pid.value, hwnd
    return None


def getWindows() -> dict[tuple[int, int], str]:
    """采集有标题的可见顶层窗口，用 (PID, HWND) 区分窗口。"""
    handles = []

    @_EnumWindowsProc
    def collect(hwnd, _):
        handles.append(hwnd)
        return True

    if not user32.EnumWindows(collect, 0):
        raise ctypes.WinError(ctypes.get_last_error())

    windows = {}
    for hwnd in handles:
        if not user32.IsWindowVisible(hwnd):
            continue
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            continue

        title = ctypes.create_unicode_buffer(length + 1)
        if not user32.GetWindowTextW(hwnd, title, len(title)):
            continue
        pid = wintypes.DWORD()
        if user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
            windows[pid.value, hwnd] = title.value
    return windows


def getWindowChanges(previous: dict, current: dict) -> dict:
    """标题变化只更新原窗口的文字，不重新计时。"""
    added = sorted(current.keys() - previous.keys())
    exited = previous.keys() - current.keys()
    shared = previous.keys() & current.keys()
    return {
        "added": [(pid, current[pid, hwnd], hwnd) for pid, hwnd in added],
        "exited": [hwnd for _, hwnd in exited],
        "renamed": [
            (hwnd, current[pid, hwnd]) for pid, hwnd in shared
            if current[pid, hwnd] != previous[pid, hwnd]
        ]
    }
