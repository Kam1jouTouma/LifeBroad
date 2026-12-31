"""仅按 Windows 消息类别累加次数，不读取键值、文字或鼠标位置。"""

import ctypes
import logging
import time
from ctypes import wintypes
from threading import Event, Lock, Thread


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LastInputInfo)]
user32.GetLastInputInfo.restype = wintypes.BOOL
_Callback = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _Callback, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [wintypes.LPMSG, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.argtypes = [wintypes.LPMSG, wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT = 0x0012
RAPID_CLICK_NS = 500_000_000
EVENTS = {
    0x0100: "keys", 0x0104: "keys",  # 普通按下、系统按下
    0x0201: "clicks", 0x0204: "clicks", 0x0207: "clicks", 0x020B: "clicks",
    0x020A: "wheel", 0x020E: "wheel",
    0x0200: "moves"
}


def lastInputTick():
    """只用于辨别采样间隔内是否有输入，不把时间戳写入存档。"""
    info = _LastInputInfo(ctypes.sizeof(_LastInputInfo))
    return info.tick if user32.GetLastInputInfo(ctypes.byref(info)) else None


class InputCounts:
    def __init__(self):
        self.guard = Lock()
        self.counts = dict.fromkeys(("keys", "clicks", "rapidClicks", "wheel", "moves"), 0)
        self.lastClickNs = None
        self.received = False
        self.lastInput = None
        self.ready = Event()
        self.available = False
        self.thread = Thread(target=self.listen, name="LifeBroad input counts", daemon=True)

    def start(self) -> bool:
        self.thread.start()
        self.ready.wait()
        return self.available

    def count(self, message: int) -> None:
        with self.guard:
            # 释放事件也表明采集正常，但不能算作一次按下。
            self.received = True
            category = EVENTS.get(message)
            if category:
                self.counts[category] += 1
            if category == "clicks":
                # 连点是总点击的子集。跨秒保留上一次按下时间，避免采样边界打断连点。
                now = time.monotonic_ns()
                if self.lastClickNs is not None and now - self.lastClickNs <= RAPID_CLICK_NS:
                    self.counts["rapidClicks"] += 1
                self.lastClickNs = now

    def take(self) -> dict:
        with self.guard:
            current = lastInputTick()
            missed = (not self.received and current is not None and
                      self.lastInput is not None and current != self.lastInput)
            self.lastInput = current
            self.received = False
            counts = self.counts
            self.counts = dict.fromkeys(counts, 0)
        # 系统检测到活动，但没有收到任何消息时，不能推测操作类型和次数。
        return dict.fromkeys(counts, None) if missed else counts

    def listen(self) -> None:
        @_Callback
        def onMessage(code, message, data):
            # data 原样传递，不解引用，不保留单次事件。
            if code == 0:
                self.count(message)
            return user32.CallNextHookEx(None, code, message, data)

        hooks = []
        try:
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            module = kernel32.GetModuleHandleW(None)
            for kind in (WH_KEYBOARD_LL, WH_MOUSE_LL):
                hook = user32.SetWindowsHookExW(kind, onMessage, module, 0)
                if not hook:
                    raise ctypes.WinError(ctypes.get_last_error())
                hooks.append(hook)
            self.lastInput = lastInputTick()
            self.available = True
            self.ready.set()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        except OSError:
            logging.exception("操作频率采集不可用")
        finally:
            self.available = False
            for hook in hooks:
                user32.UnhookWindowsHookEx(hook)
            self.ready.set()

    def stop(self) -> None:
        if self.thread.is_alive():
            if not user32.PostThreadMessageW(self.thread.native_id, WM_QUIT, 0, 0) and self.thread.is_alive():
                raise ctypes.WinError(ctypes.get_last_error())
            self.thread.join()
