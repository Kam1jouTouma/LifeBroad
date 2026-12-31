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
from program import ProcessNode


def tree(second, *processes):
    children = [ProcessNode(pid, 0, name) for pid, name in processes]
    return ProcessNode(None, None, "", children, timestamp=1700000000 + second)


class RecordTests(unittest.TestCase):
    def setUp(self):
        foreground = patch.object(main, "getForegroundKey", return_value=None)
        foreground.start()
        self.addCleanup(foreground.stop)
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        paths = patch.object(records, "getPath", lambda key: self.folder / getPath(key).name)
        clock = patch.object(records, "time")
        paths.start()
        self.addCleanup(paths.stop)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.at(0)
        self.log = records.RunLog()
        self.addCleanup(self.log.lock.close)
        self.addCleanup(self.log.writer.shutdown)

    def at(self, second):
        self.clock.monotonic.return_value = second
        self.clock.time.return_value = 1700000000 + second

    def read(self, name):
        return read_day_csv(self.folder, name, 1700000000)

    def sample(self, trees, windows):
        stopped = Mock()
        stopped.wait.side_effect = [False] * (len(trees) - 1) + [True]
        with patch.object(main.program, "getProcessTree", side_effect=trees[1:]), \
             patch.object(main, "getWindows", side_effect=windows):
            changes = main.getActivityChanges(trees[0], stopped, self.log)
            for current in trees[1:]:
                self.at(current.timestamp - 1700000000)
                next(changes)
            self.assertEqual(list(changes), [])

    def test_baseline_reopen_and_title_change(self):
        old = (1, "old.exe")
        app = (2, "app.exe")
        title = '文件, "A"'
        self.sample(
            [tree(0, old), tree(1, old, app), tree(2, old, app), tree(4),
             tree(6, app), tree(10)],
            [{(1, 10): "原窗口"}, {(1, 10): "改名", (1, 11): "新窗口", (2, 20): "启动"},
             {(2, 20): title}, {}, {(2, 20): title}, {}]
        )
        self.log.close()
        runs = self.read("runs.csv")
        self.assertEqual(len(runs), 5)
        self.assertTrue(all(row["结束时间"] for row in runs))
        self.assertEqual({row["状态"] for row in runs}, {"已退出", "已关闭"})
        totals = {(row["进程名"], row["窗口标题"]): (row["运行次数"], row["总时长(秒)"])
                  for row in self.read("totals.csv")}
        self.assertEqual(totals, {("old.exe", "新窗口"): ("1", "1.000"),
                                  ("app.exe", ""): ("2", "7.000"),
                                  ("app.exe", title): ("2", "7.000")})

    def test_checkpoint_close_and_restart(self):
        app = (2, "same.exe")
        self.sample([tree(0), tree(1, app), tree(299, app)], [{}, {}, {}])
        self.assertFalse(self.log.runs.exists())
        self.assertFalse(self.log.archive.days())
        for second in (300, 600):
            self.sample([tree(second - 1, app), tree(second, app)], [{}, {}])
            self.log.writer.submit(lambda: None).result(timeout=5)
            rows = self.read("runs.csv")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["状态"], "运行中")
            self.assertEqual(rows[0]["结束时间"], "")
            self.assertEqual(float(rows[0]["时长(秒)"]), second - 1)

        self.at(605)
        self.log.close()
        self.assertEqual(self.read("runs.csv")[0]["状态"], "监测结束")
        self.log = records.RunLog()
        self.addCleanup(self.log.lock.close)
        self.addCleanup(self.log.writer.shutdown)
        self.sample([tree(610), tree(611, app, (3, "same.exe")), tree(614)], [{}, {}, {}])
        self.log.close()
        total, = self.read("totals.csv")
        self.assertEqual((total["运行次数"], total["总时长(秒)"]), ("3", "610.000"))

    def test_reuse_handles_and_retry_close(self):
        self.sample([tree(0), tree(1, (1, "a.exe")), tree(3, (1, "b.exe"), (2, "c.exe"))],
                    [{}, {(1, 10): "A"}, {(2, 10): "C"}])
        with self.assertRaises(RuntimeError):
            records.RunLog()
        self.at(5)
        with patch.object(Path, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.log.close()
        self.at(15)
        self.log.close()
        rows = self.read("runs.csv")
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(row["时长(秒)"] == "2.000" for row in rows))
        self.assertEqual({row["窗口标题"]: row["状态"] for row in rows if row["HWND"]},
                         {"A": "已关闭", "C": "监测结束"})

    def test_interrupted_checkpoint(self):
        self.sample([tree(0), tree(2, (1, "app.exe")), tree(300, (1, "app.exe"))],
                    [{}, {}, {}])
        self.log.writer.shutdown()
        self.log.lock.close()
        self.at(1000)
        records.RunLog().close()
        row, = self.read("runs.csv")
        self.assertEqual((row["状态"], row["时长(秒)"]), ("监测中断", "298.000"))

    def test_console_interrupt_saves_before_exit(self):
        stopped = Mock()
        stopped.wait.side_effect = [False, KeyboardInterrupt]
        with patch.object(main, "RunLog", return_value=self.log), \
             patch.object(self.log, "startInput"), \
             patch.object(self.log, "startAudio"), \
             patch.object(main.program, "getProcessTree", side_effect=[tree(0), tree(1, (1, "app.exe"))]), \
             patch.object(main, "getWindows", side_effect=[{}, {(1, 10): "窗口"}]):
            with self.assertRaises(KeyboardInterrupt):
                main.main(output=Mock(), stopped=stopped)
        rows = self.read("runs.csv")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["状态"] == "监测结束" for row in rows))
