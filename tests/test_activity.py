import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath
from archive_helpers import read_day_csv

sys.path.insert(0, str(getPath("python")))
import main
import records
from activity import ActivityLog, HEADER
from input_counts import InputCounts
from program import ProcessNode


START = 1700000000


class ActivityTests(unittest.TestCase):
    def setUp(self):
        lastInput = patch("input_counts.lastInputTick", return_value=100)
        self.lastInput = lastInput.start()
        self.addCleanup(lastInput.stop)
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        paths = patch.object(records, "getPath", lambda key: self.folder / getPath(key).name)
        paths.start()
        self.addCleanup(paths.stop)
        clock = patch.object(records, "time")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.at(0)
        self.log = records.RunLog()
        self.addCleanup(self.log.lock.close)
        self.addCleanup(self.log.writer.shutdown)

    def at(self, second):
        self.clock.monotonic.return_value = second
        self.clock.time.return_value = START + second

    def read(self, name):
        return read_day_csv(self.folder, name, START)

    def test_existing_foreground_switch_rename_blacklist_and_close(self):
        self.log.setBlacklist(["hidden.exe"], ["私密"])
        processes = [ProcessNode(1, 0, "Editor.exe"), ProcessNode(2, 0, "hidden.exe")]
        trees = [ProcessNode(None, None, "", processes, START + i) for i in range(9)]
        a, b, hidden = (1, 10), (1, 11), (2, 12)
        windows = [{a: title, b: "文档 B", hidden: "不显示"} for title in
                   ["文档 A"] * 4 + ["改名", "私密", "文档 A", "文档 A", "文档 A"]]
        with patch.object(main, "getProcessSnapshots", return_value=iter(trees[1:])), \
             patch.object(main, "getWindows", side_effect=windows), \
             patch.object(main, "getForegroundKey", side_effect=[a, a, b, a, a, hidden, None, b]):
            changes = main.getActivityChanges(trees[0], Mock(), self.log)
            samples = []
            for i in range(1, 9):
                self.at(i)
                samples.append(next(changes)[2])
        self.assertEqual(samples[0]["windows"]["added"], [])
        self.assertEqual(samples[0]["foreground"][0]["title"], "文档 A")
        self.assertEqual(samples[1]["foreground"][0]["seconds"], 1)
        self.assertEqual(samples[2]["foreground"][1]["end"], START + 3)
        for sample in samples[4:7]:
            self.assertTrue(all(item["end"] is not None for item in sample["foreground"]))
        self.at(10)
        self.log.close()
        rows = [row for row in self.read("runs.csv") if row["类型"] == "前台"]
        self.assertEqual([(r["窗口标题"], float(r["时长(秒)"])) for r in rows],
                         [("文档 A", 2), ("文档 B", 1), ("改名", 1), ("文档 B", 2)])
        self.assertEqual(rows[-1]["状态"], "监测结束")
        self.assertEqual([r["总时长(秒)"] for r in self.read("totals.csv")
                          if r["类型"] == "前台" and r["窗口标题"] == "文档 B"], ["3.000"])

    def test_blacklist_removes_active_and_finished_focus(self):
        focus = (1, 10, "editor.exe", "文档 A")
        self.log.updateForeground(focus, START + 1, 1)
        self.log.updateForeground(None, START + 3, 3)
        self.log.updateForeground(focus, START + 5, 5)
        self.log.setBlacklist([], ["文档 A"])
        self.assertFalse(self.log.recent)
        self.at(8)
        self.log.close()
        self.assertEqual(self.read("runs.csv"), [])

    def test_counts_reset_and_archive_retries_do_not_duplicate(self):
        counter = InputCounts()
        counter.available = True
        with patch("activity.InputCounts", return_value=counter), patch.object(counter, "start"):
            self.log.startInput()
        with patch("input_counts.time.monotonic_ns", side_effect=[0, 100_000_000]):
            for message in (0x100, 0x104, 0x101, 0x201, 0x204, 0x202, 0x20A, 0x200, 0x200):
                counter.count(message)
        changes = {"processes": {"added": [], "exited": []},
                   "windows": {"added": [], "exited": [], "renamed": []}}
        for second in range(1, 301):
            self.at(second)
            changes["timestamp"] = START + second
            self.log.update(changes, {})
            if second == 1:
                self.assertEqual(changes["activity"], [
                    dict(timestamp=START + 1, keys=2, clicks=2, wheel=1, moves=2, rapidClicks=1)])
        self.log.writer.submit(lambda: None).result(timeout=5)
        self.assertEqual(len(changes["activity"]), 60)
        self.assertEqual(len(self.read("activity.csv")), 300)
        counter.count(0x100)
        self.at(300.5)
        with patch.object(Path, "open", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.log.close()
        self.at(320)
        self.log.close()
        rows = self.read("activity.csv")
        self.assertEqual(len(rows), 301)
        self.assertEqual(list(rows[0]), HEADER)
        self.assertEqual(list(rows[0].values())[2:], ["2", "2", "1", "2", "1"])
        self.assertEqual(list(rows[1].values())[2:], ["0"] * 5)
        self.assertEqual(list(rows[-1].values())[1:], ["0.500", "1", "0", "0", "0", "0"])

    def test_rapid_clicks_follow_mouse_presses_across_samples(self):
        counter = InputCounts()
        presses = [0, 500_000_000, 1_000_000_001, 1_000_000_002]
        with patch("input_counts.time.monotonic_ns", side_effect=presses) as clock:
            counter.count(0x201)
            first = counter.take()
            counter.count(0x202)
            counter.count(0x100)
            counter.count(0x20A)
            counter.count(0x204)
            boundary = counter.take()
            counter.count(0x207)
            afterPause = counter.take()
            counter.count(0x20B)
            resumed = counter.take()
            idle = counter.take()

        self.assertEqual(clock.call_count, len(presses))
        self.assertEqual([(counts["clicks"], counts["rapidClicks"]) for counts in
                          (first, boundary, afterPause, resumed, idle)],
                         [(1, 0), (1, 1), (1, 0), (1, 1), (0, 0)])

    def test_unavailable_is_not_zero(self):
        log = ActivityLog(self.folder / "activity.csv")
        self.assertIsNone(log.sample(START, 1))
        log.flush()
        self.assertFalse(log.path.exists())

    def test_missing_events_are_not_idle_or_invented_counts(self):
        log = ActivityLog(self.folder / "activity.csv")
        log.counter.available = True
        log.counter.lastInput = 100
        log.lastTick = 0
        self.lastInput.side_effect = [100, 200, 300, 400, 500]
        self.assertEqual(log.sample(START + 1, 1)[-1]["keys"], 0)
        unknown = log.sample(START + 2, 2)[-1]
        for key in ("keys", "clicks", "wheel", "moves", "rapidClicks"):
            self.assertIsNone(unknown[key])
        log.counter.count(0x101)  # 只有按键释放，确实没有按下。
        self.assertEqual(log.sample(START + 3, 3)[-1]["keys"], 0)
        log.counter.count(0x100)
        log.counter.count(0x201)
        recovered = log.sample(START + 4, 4)[-1]
        self.assertEqual((recovered["keys"], recovered["clicks"], recovered["rapidClicks"]),
                         (1, 1, 0))
        log.sample(START + 5, 5, closing=True)
        log.flush()
        with log.path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual([list(row.values())[2:] for row in rows], [
            ["0"] * 5, [""] * 5, ["0"] * 5, ["1", "1", "0", "0", "0"], [""] * 5
        ])

    def test_failed_last_input_query_does_not_invent_activity(self):
        counter = InputCounts()
        counter.lastInput = 100
        self.lastInput.side_effect = [None, 200, 200]
        for _ in range(3):
            self.assertEqual(counter.take(), dict(keys=0, clicks=0, moves=0, wheel=0, rapidClicks=0))
