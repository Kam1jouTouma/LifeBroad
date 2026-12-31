"""分块比较主屏的像素变化。样本只用于内存中的前后比较。"""

import logging
import time
from datetime import datetime
from math import expm1
from pathlib import Path
from threading import Event, Thread

import screen_capture
from csv_headers import SCREEN_HEADER as HEADER
from sample_log import SampleLog
from screen_grid import screenGrid


STATUS = {"baseline": "建立基准", "ok": "正常", "error": "未获取"}


def formatBlockScores(scores: list) -> str:
    # 静止块通常很多，每个零只用一个字符，仍按原顺序保留每一块。
    return " ".join("0" if value == 0 else str(value) for value in scores)


class BlockMean:
    def __init__(self, values: bytes):
        self.previous = values
        self.mean = None
        self.retained = 1.0

    def compare(self, values: bytes, alpha: float) -> float:
        # 静止期间只累计旧均值的保留比例，下一次变化时再合并更新。
        if values == self.previous:
            self.retained *= 1 - alpha
            return 0.0
        if self.mean is None:
            self.mean = list(self.previous)

        total = 0.0
        for i, value in enumerate(values):
            previous = self.previous[i]
            mean = previous + self.retained * (self.mean[i] - previous)
            delta = value - mean
            short = abs(value - previous) - 2
            if short > 0:
                # 忽略两个色阶以内的抖动，限制旧画面在切换后的残留影响。
                long = max(0, abs(delta) - 2)
                total += 0.7 * short + 0.3 * min(long, 2 * short)
            self.mean[i] = mean + alpha * delta
        self.previous = values
        self.retained = 1.0
        return total * 100 / (253 * len(values))


class ScreenSampler:
    def __init__(self, settings: dict):
        self.settings = settings
        self.size = None
        self.history = {}

    def sample(self, seconds: float):
        size = screen_capture.getScreenSize()
        settings = self.settings
        cursor = screen_capture.getCursorPosition() if settings["mode"] == "cursor" else None
        blocks = screenGrid(settings, size, cursor)["blocks"]
        if size != self.size or seconds > 3 * settings["interval"]:
            self.history.clear()
            self.size = size

        # 指针移动时，先在上轮原坐标结算该时段，再为新位置建基准。
        # 两个布局的相同矩形只采一次，沿用其长期均值。
        regions = list(self.history)
        regions.extend(rect for rect in blocks if rect not in self.history)
        samples = dict(zip(regions, screen_capture.captureBlocks(regions, settings["color"])))
        scores = []
        total = None
        if self.history:
            alpha = -expm1(-seconds / settings["baseline"])
            area = size[0] * size[1]
            total = 0.0
            for rect, block in self.history.items():
                score = block.compare(samples[rect], alpha)
                left, top, right, bottom = rect
                # 块数与面积各占一半，中心加密时仍保留外围大块的影响。
                weight = (1 / len(self.history) + (right - left) * (bottom - top) / area) / 2
                total += score * weight
                scores.append(round(score, 3))
            total = round(total, 3)
        self.history = {rect: self.history.get(rect) or BlockMean(samples[rect]) for rect in blocks}
        return total, scores


class ScreenLog(SampleLog):
    def __init__(self, path: Path):
        super().__init__(path, HEADER)
        self.thread = None
        self.stopped = Event()
        self.latest = None
        self.samples = []

    def start(self, settings: dict) -> None:
        if settings["enabled"] is not True or self.thread is not None:
            return
        self.latest = {"timestamp": time.time(), "status": "waiting", "active": None,
                       "interval": settings["interval"]}
        self.stopped.clear()
        self.thread = Thread(target=self.listen, args=(settings,), name="LifeBroad screen", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.thread is not None:
            self.stopped.set()
            self.thread.join()
            self.thread = None
            self.latest = None

    def listen(self, settings: dict) -> None:
        sampler = ScreenSampler(settings)
        lastTick = None
        previous = None
        while not self.stopped.is_set():
            tick = time.monotonic()
            seconds = tick - lastTick if lastTick is not None else 0
            try:
                active, scores = sampler.sample(seconds)
                status = "baseline" if active is None else "ok"
            except (OSError, ValueError):
                if self.latest is None or self.latest["status"] != "error":
                    logging.exception("屏幕分块采样失败，下轮重试")
                sampler.history.clear()
                active, scores, status = None, [], "error"

            if self.stopped.is_set():
                break
            timestamp = time.time()
            row = (datetime.fromtimestamp(timestamp).isoformat(" ", timespec="milliseconds"),
                   f"{seconds:.3f}", STATUS[status], settings["blocks"], settings["mode"],
                   settings["strength"], settings["color"], settings["baseline"], active,
                   formatBlockScores(scores))
            # 仅发布已完成的样本快照。主循环刷新时不重复计入同一条读数。
            point = {"timestamp": timestamp, "active": active, "status": status,
                     "interval": settings["interval"],
                     "start": previous if status == "ok" else None}
            self.samples = self.append(row, point)
            self.latest = point
            previous = timestamp
            lastTick = tick
            # 慢采样或从休眠恢复时跳过错过的时刻，不补帧。
            delay = tick + settings["interval"] - time.monotonic()
            self.stopped.wait(delay if delay > 0 else settings["interval"])
