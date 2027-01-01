import csv
import logging
import os
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Optional

from activity import ActivityLog
from audio_meter import AudioLog
from blacklist import Blacklist
from csv_storage import compressCsv
from csv_headers import HEADERS, RUN_HEADER, TOTAL_HEADER
from day_archive import DayArchive
from project_paths import getPath
from screen_activity import ScreenLog
from screen_settings import loadSettings, normalizeSettings, saveSettings


SAVE_INTERVAL = 5 * 60


def formatTime(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).isoformat(" ", timespec="milliseconds")


@dataclass
class Run:
    pid: int
    name: str
    start: float
    startTick: float
    hwnd: Optional[int] = None
    title: str = ""

    def row(self, timestamp: float, tick: float, status: str, kind=None) -> list:
        if kind is None:
            kind = "进程" if self.hwnd is None else "窗口"
        end = "" if status == "运行中" else formatTime(timestamp)
        seconds = max(0, tick - self.startTick)
        return [kind, self.name, self.title, self.pid, self.hwnd, formatTime(self.start),
                end, f"{seconds:.3f}", status]


def writeCsv(path: Path, header: list, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 先写完同目录临时文件，避免中途失败清空原存档。
    file = NamedTemporaryFile("w+", dir=path.parent, encoding="utf-8-sig", newline="", delete=False)
    temp = Path(file.name)
    try:
        with file:
            # 替换后沿用临时文件的属性，因此在写新快照前设置压缩。
            compressCsv(file)
            writer = csv.writer(file)
            writer.writerow(header)
            writer.writerows(rows)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class RunLog:
    def __init__(self):
        self.runs = getPath("runs")
        self.totals = getPath("totals")
        self.runs.parent.mkdir(parents=True, exist_ok=True)
        # 防止控制台和界面同时覆盖同一份历史。Windows 在句柄关闭时自动删除锁文件。
        try:
            self.lock = open(self.runs.with_suffix(".lock"), "x",
                             opener=lambda path, flags: os.open(path, flags | os.O_TEMPORARY))
        except FileExistsError:
            raise RuntimeError(f"已有 LifeBroad 实例正在记录：{self.runs}") from None
        self.processes: dict[int, Run] = {}
        self.windows: dict[int, Run] = {}
        self.foreground: Optional[Run] = None
        self.recent = deque(maxlen=50)
        self.activity = None
        self.audio = None
        self.audioInput = None
        self.finalRows = None
        self.guard = Lock()
        self.ruleChanges = []
        try:
            self.blacklistPath = getPath("blacklist")
            self.blacklist = Blacklist.load(self.blacklistPath)
            self.screenSettingsPath = getPath("screen_settings")
            self.screenSettings = loadSettings(self.screenSettingsPath)
            self.screen = ScreenLog(getPath("screen"))
            self.history = []
            self.archive = DayArchive(getPath("days"))
            self.archive.migrate({key: getPath(key) for key in HEADERS})
            self.archive.recover()
        except Exception:
            self.lock.close()
            raise
        self.nextSave = time.monotonic() + SAVE_INTERVAL
        self.writer = ThreadPoolExecutor(max_workers=1)
        self.hasCheckpoint = False

    def startInput(self) -> None:
        self.activity = ActivityLog(getPath("activity"))
        self.activity.start(time.monotonic())

    def startAudio(self) -> None:
        self.audio = AudioLog(getPath("audio"))
        self.audioInput = AudioLog(getPath("audio_input"), inputDevice=True)
        tick = time.monotonic()
        self.audio.start(tick)
        self.audioInput.start(tick)

    def startScreen(self) -> None:
        with self.guard:
            if self.finalRows is None:
                self.screen.start(self.screenSettings)

    def setScreenSettings(self, settings) -> dict:
        settings = normalizeSettings(settings)
        with self.guard:
            if self.finalRows is not None:
                raise RuntimeError("正在关闭，无法修改屏幕设置")
            if self.screenSettings["enabled"] and not settings["enabled"]:
                # 即使设置文件被占用，关闭操作也必须先让本次采样停下。
                self.screen.stop()
                self.screenSettings = dict(self.screenSettings, enabled=False)
            saved = saveSettings(self.screenSettingsPath, settings)
            if saved["enabled"] and saved != self.screenSettings:
                self.screen.stop()
                self.screen.start(saved)
            self.screenSettings = saved
            return saved.copy()

    def setBlacklist(self, processes: list, windows: list) -> dict:
        rules = Blacklist(processes, windows)
        with self.guard:
            if self.finalRows is not None:
                raise RuntimeError("正在关闭，无法修改黑名单")
            rules.save(self.blacklistPath)
            self.blacklist = rules
            self.ruleChanges.append(rules)
            # 已存的往次历史保留。本次会话的运行中和已结束条目一起排除。
            for active in (self.processes, self.windows):
                for key, run in list(active.items()):
                    if rules.blocks(run.name, run.title):
                        del active[key]
            if self.foreground and rules.blocks(self.foreground.name, self.foreground.title):
                self.foreground = None
            self.recent = deque((item for item in self.recent
                                 if not rules.blocks(item["name"], item["title"])), maxlen=50)
            self.history = [row for row in self.history if not rules.blocks(row[1], row[2])]
            if self.hasCheckpoint:
                timestamp = time.time()
                self.writer.submit(self.checkpoint, self.snapshot(timestamp, time.monotonic(), "运行中"), timestamp)
            return rules.entries()

    def replayDays(self) -> list:
        # 只在打开和手动刷新回放时补一次快照，等待磁盘的过程不占用采样锁。
        with self.guard:
            if self.finalRows is not None:
                return []
            timestamp = time.time()
            rows = self.snapshot(timestamp, time.monotonic(), "运行中")
            pending = any(log and log.pending for log in self.logs().values())
            saving = None
            if rows or pending:
                self.hasCheckpoint = True
                saving = self.writer.submit(self.save, rows, timestamp)
        if saving:
            saving.result()
        return self.archive.days()

    def replayFiles(self, day):
        with self.guard:
            if self.finalRows is not None:
                return {}
            reading = self.writer.submit(self.archive.read, day)
        return reading.result()

    def updateForeground(self, focus, timestamp: float, tick: float) -> list:
        current = self.foreground
        if current and (current.pid, current.hwnd, current.name, current.title) != focus:
            self.history.append(current.row(timestamp, tick, "已切换", "前台"))
            self.recent[0].update(end=timestamp, seconds=max(0, tick - current.startTick))
            self.foreground = None
        if focus and self.foreground is None:
            pid, hwnd, name, title = focus
            self.foreground = Run(pid, name, timestamp, tick, hwnd, title)
            self.recent.appendleft(dict(pid=pid, hwnd=hwnd, name=name, title=title,
                                        start=timestamp, end=None, seconds=0))
        if self.foreground:
            self.recent[0]["seconds"] = max(0, tick - self.foreground.startTick)
        return [item.copy() for item in self.recent]

    def update(self, changes: dict, names: dict, focus=None) -> None:
        timestamp = changes["timestamp"]
        tick = time.monotonic()
        processes = changes["processes"]
        windows = changes["windows"]

        # 先处理退出，首轮基准里的 PID 和 HWND 没有对应的计时记录。
        for active, keys, status in (
            (self.processes, processes["exited"], "已退出"),
            (self.windows, windows["exited"], "已关闭")
        ):
            for key in keys:
                run = active.pop(key, None)
                if run is not None:
                    self.history.append(run.row(timestamp, tick, status))

        for pid, name in processes["added"]:
            self.processes[pid] = Run(pid, name, timestamp, tick)
        for pid, title, hwnd in windows["added"]:
            self.windows[hwnd] = Run(pid, names.get(pid, ""), timestamp, tick, hwnd, title)
        for hwnd, title in windows["renamed"]:
            if hwnd in self.windows:
                self.windows[hwnd].title = title

        changes["foreground"] = self.updateForeground(focus, timestamp, tick)
        changes["activity"] = self.activity.sample(timestamp, tick) if self.activity else None
        changes["audio"] = self.audio.sample(timestamp, tick) if self.audio else None
        changes["audioInput"] = self.audioInput.sample(timestamp, tick) if self.audioInput else None
        changes["screen"] = self.screen.latest
        changes["screenSamples"] = self.screen.samples

        if tick >= self.nextSave:
            self.writer.submit(self.checkpoint, self.snapshot(timestamp, tick, "运行中"), timestamp)
            self.hasCheckpoint = True
            self.nextSave = tick + SAVE_INTERVAL

    def snapshot(self, timestamp: float, tick: float, status: str) -> list:
        rows = self.history.copy()
        for active in (self.processes, self.windows):
            rows.extend(run.row(timestamp, tick, status) for run in active.values())
        if self.foreground:
            rows.append(self.foreground.row(timestamp, tick, status, "前台"))
        return rows

    def logs(self):
        return {"activity": self.activity, "audio": self.audio, "audio_input": self.audioInput,
                "screen": self.screen}

    def save(self, rows: list, timestamp: float) -> None:
        # 后台等待写入的快照可能早于最近一次黑名单修改。
        rules = self.blacklist
        rows = [row for row in rows if not rules.blocks(row[1], row[2])]
        self.archive.save(rows, self.logs(), timestamp)

    def checkpoint(self, rows: list, timestamp=None) -> None:
        try:
            self.save(rows, time.time() if timestamp is None else timestamp)
        except OSError:
            logging.exception("定时存档失败，记录仍保留在内存中")

    def cancelStartup(self) -> None:
        # 界面初始化失败，采样尚未启动。释放存档锁，不创建或改写当天的日期包。
        self.writer.shutdown(wait=True)
        self.lock.close()

    def close(self) -> None:
        with self.guard:
            if self.finalRows is None:
                timestamp, tick = time.time(), time.monotonic()
                self.screen.stop()
                if self.activity:
                    self.activity.sample(timestamp, tick, closing=True)
                if self.audio:
                    self.audio.sample(timestamp, tick, closing=True)
                if self.audioInput:
                    self.audioInput.sample(timestamp, tick, closing=True)
                self.finalRows = self.snapshot(timestamp, tick, "监测结束")
                self.finalTime = timestamp
                self.writer.shutdown(wait=True)
        self.save(self.finalRows, self.finalTime)
        self.lock.close()
