import csv
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock

from csv_storage import compressCsv


class SampleLog:
    """保留最近 60 次采样，存档线程只追加尚未写入的采样。"""

    def __init__(self, path: Path, header: list):
        self.path = path
        self.header = header
        self.recent = deque(maxlen=60)
        self.pending = []
        self.guard = Lock()
        self.compressionChecked = False

    def append(self, row: tuple, point: dict) -> list:
        with self.guard:
            self.pending.append(row)
        self.recent.append(point)
        return list(self.recent)

    def batches(self):
        grouped = defaultdict(list)
        with self.guard:
            for row in self.pending:
                grouped[row[0][:10]].append(row)
        return grouped

    def discardBatch(self, day, count):
        # 写包期间采样线程仍可追加，只移除本批已落盘的行。
        with self.guard:
            remaining = []
            for row in self.pending:
                if count and row[0][:10] == day:
                    count -= 1
                else:
                    remaining.append(row)
            self.pending = remaining

    def flush(self) -> None:
        with self.guard:
            batch = self.pending.copy()
        if not batch:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8-sig", newline="") as file:
            begin = file.tell()
            if not self.compressionChecked or not begin:
                compressCsv(file)
                self.compressionChecked = True
            try:
                writer = csv.writer(file)
                if not begin:
                    writer.writerow(self.header)
                writer.writerows(batch)
                file.flush()
            except OSError:
                file.truncate(begin)
                raise
        with self.guard:
            del self.pending[:len(batch)]
