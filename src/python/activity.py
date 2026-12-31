from datetime import datetime
from pathlib import Path

from csv_headers import ACTIVITY_HEADER as HEADER
from input_counts import InputCounts
from sample_log import SampleLog


class ActivityLog(SampleLog):
    def __init__(self, path: Path):
        super().__init__(path, HEADER)
        self.counter = InputCounts()

    def start(self, tick: float) -> None:
        self.lastTick = tick
        self.counter.start()

    def sample(self, timestamp: float, tick: float, closing=False):
        if not self.counter.available:
            return None
        if closing:
            self.counter.stop()
        counts = self.counter.take()
        seconds = max(0, tick - self.lastTick)
        self.lastTick = tick
        if closing and all(value == 0 for value in counts.values()):
            return

        # 文件保留实际采样时长和原始次数，界面按每秒换算。
        row = (datetime.fromtimestamp(timestamp).isoformat(" ", timespec="milliseconds"),
               f"{seconds:.3f}", counts["keys"], counts["clicks"], counts["wheel"], counts["moves"],
               counts["rapidClicks"])
        rates = {key: None if value is None else round(value / seconds, 1) if seconds else 0
                 for key, value in counts.items()}
        return self.append(row, {"timestamp": timestamp, **rates})
