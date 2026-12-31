"""读取默认音频设备的峰值，按秒汇总音频活跃度。"""

import ctypes
import logging
import time
from datetime import datetime
from math import sqrt
from pathlib import Path
from threading import Event, Lock, Thread

from csv_headers import AUDIO_HEADER as HEADER
from project_paths import getPath
from sample_log import SampleLog


POLL_SECONDS = 0.05
# 阈值只用于 CSV 的“活跃读数”，不参与电平强度的计算。
ACTIVE_LEVEL = ctypes.c_float(0.01).value


def levelPercent(level: float) -> float:
    # 麦克风的小信号可能低于 0.05%，只保留一位小数会误显示为静音。
    return round(level * 100, 3 if level < 0.001 else 2 if level < 0.01 else 1)


def loadMeter():
    dll = ctypes.CDLL(str(getPath("audio_meter_dll")))
    handle = ctypes.c_void_p
    dll.AudioMeterOpen.argtypes = [ctypes.POINTER(handle)]
    dll.AudioMeterOpen.restype = ctypes.c_int
    openInput = getattr(dll, "AudioMeterOpenInput", None)
    if openInput is not None:
        openInput.argtypes = [ctypes.POINTER(handle)]
        openInput.restype = ctypes.c_int
    dll.AudioMeterRefresh.argtypes = [handle]
    dll.AudioMeterRefresh.restype = ctypes.c_int
    dll.AudioMeterRead.argtypes = [handle, ctypes.POINTER(ctypes.c_float)]
    dll.AudioMeterRead.restype = ctypes.c_int
    dll.AudioMeterClose.argtypes = [handle]
    dll.AudioMeterClose.restype = None
    return dll


class AudioMeter:
    def __init__(self, inputDevice: bool = False):
        self.inputDevice = inputDevice
        self.guard = Lock()
        self.stopped = Event()
        direction = "input" if inputDevice else "output"
        self.thread = Thread(target=self.listen, name=f"LifeBroad audio {direction}", daemon=True)
        self.failed = False
        self.valid = self.active = 0
        self.peak = self.sumSquares = 0.0

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopped.set()
        if self.thread.is_alive():
            self.thread.join()

    def add(self, level: float) -> None:
        if not 0 <= level <= 1:
            return
        with self.guard:
            self.valid += 1
            self.active += level >= ACTIVE_LEVEL
            self.sumSquares += level * level
            self.peak = max(self.peak, level)

    def take(self) -> tuple:
        with self.guard:
            # 对本轮电平读数取均方根，持续的小声音不会再占满量程。
            intensity = sqrt(self.sumSquares / self.valid) if self.valid else None
            result = self.valid, self.active, self.peak, intensity
            self.valid = self.active = 0
            self.peak = self.sumSquares = 0.0
        return result

    def listen(self) -> None:
        # COM 接口的创建、轮询、设备切换和释放均在同一线程。
        handle = ctypes.c_void_p()
        try:
            dll = loadMeter()
            openMeter = dll.AudioMeterOpenInput if self.inputDevice else dll.AudioMeterOpen
            if not openMeter(ctypes.byref(handle)):
                raise OSError("无法初始化音频电平计")
            try:
                level = ctypes.c_float()
                nextRead = time.monotonic()
                nextRefresh = nextRead
                connected = False
                while not self.stopped.is_set():
                    now = time.monotonic()
                    if now >= nextRefresh:
                        connected = dll.AudioMeterRefresh(handle)
                        nextRefresh = now + 1
                    if connected:
                        status = dll.AudioMeterRead(handle, ctypes.byref(level))
                        if status > 0:
                            self.add(level.value)
                        elif status == 0:
                            connected = False
                        # -1 表示输入流尚无新数据，保留连接，不补零。
                    # 设备断开时只等待下一轮重连。休眠恢复后不补造过去的读数。
                    nextRead = nextRead + POLL_SECONDS if connected else nextRefresh
                    if nextRead <= now:
                        nextRead = now + POLL_SECONDS
                    self.stopped.wait(max(0, nextRead - time.monotonic()))
            finally:
                dll.AudioMeterClose(handle)
        except (OSError, AttributeError):
            self.failed = True
            direction = "输入" if self.inputDevice else "输出"
            logging.exception("音频%s电平采集不可用，请检查 AudioMeter.dll", direction)


class AudioLog(SampleLog):
    def __init__(self, path: Path, inputDevice: bool = False):
        super().__init__(path, HEADER)
        self.meter = AudioMeter(inputDevice)

    def start(self, tick: float) -> None:
        self.lastTick = tick
        self.meter.start()

    def sample(self, timestamp: float, tick: float, closing=False):
        if closing:
            self.meter.stop()
        valid, active, peak, intensity = self.meter.take()
        seconds = max(0, tick - self.lastTick)
        self.lastTick = tick
        if not valid and (closing or self.meter.failed):
            return None
        # 没有设备读数与设备静音分开表示。缺失区间保留时间，数值留空。
        strength = levelPercent(intensity) if valid else None
        maximum = levelPercent(peak) if valid else None
        row = (datetime.fromtimestamp(timestamp).isoformat(" ", timespec="milliseconds"),
               f"{seconds:.3f}", valid, active if valid else None, strength, maximum)
        return self.append(row, {"timestamp": timestamp, "active": strength, "peak": maximum})
