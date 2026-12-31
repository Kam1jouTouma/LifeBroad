import json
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


START = 1700000000


def tree(second, *children):
    return ProcessNode(None, None, "", list(children), timestamp=START + second)


class BlacklistTests(unittest.TestCase):
    def setUp(self):
        foreground = patch.object(main, "getForegroundKey", return_value=None)
        foreground.start()
        self.addCleanup(foreground.stop)
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        config = self.folder / "blacklist.json"
        config.write_text(json.dumps({"processes": ["  SkIp.EXE  "], "windows": [" Private ", " 私密 "]}),
                          encoding="utf-8")
        path = patch.object(records, "getPath", lambda key: self.folder / getPath(key).name)
        path.start()
        self.addCleanup(path.stop)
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

    def sample(self, trees, windows):
        stopped = Mock()
        stopped.wait.side_effect = [False] * (len(trees) - 1) + [True]
        with patch.object(main.program, "getProcessTree", side_effect=trees[1:]), \
             patch.object(main, "getWindows", side_effect=windows):
            changes = main.getActivityChanges(trees[0], stopped, self.log)
            samples = []
            for current in trees[1:]:
                self.at(current.timestamp - START)
                samples.append(next(changes))
            self.assertEqual(list(changes), [])
        self.log.close()
        return samples

    def read(self, name):
        return read_day_csv(self.folder, name, START)

    def test_process_and_window_matches_keep_visible_children_and_siblings(self):
        baseline = ProcessNode(1, 0, "baseline.exe")
        child = ProcessNode(3, 2, "skip.exe.helper")
        blocked = ProcessNode(2, 0, " skip.exe ", [child])
        (added, _, started), (_, exited, stopped) = self.sample(
            [tree(0, baseline), tree(1, baseline, blocked), tree(4)],
            [{(1, 10): "基准窗口"},
             {(1, 10): "基准窗口", (2, 20): "所属窗口", (3, 30): " pRiVaTe ",
              (3, 31): "Private Draft"}, {}],
        )
        self.assertEqual(list(main.getProcessPids(added)), [3])
        self.assertCountEqual(main.getProcessPids(exited), [1, 3])
        self.assertEqual(started["processes"]["added"], [(3, "skip.exe.helper")])
        self.assertEqual(started["windows"]["added"], [(3, "Private Draft", 31)])
        self.assertCountEqual(stopped["processes"]["exited"], [1, 3])
        self.assertCountEqual(stopped["windows"]["exited"], [10, 31])

        self.assertCountEqual(
            [(row["进程名"], row["窗口标题"], row["时长(秒)"]) for row in self.read("runs.csv")],
            [("skip.exe.helper", "", "3.000"), ("skip.exe.helper", "Private Draft", "3.000")],
        )
        self.assertCountEqual(
            [(row["进程名"], row["窗口标题"], row["运行次数"]) for row in self.read("totals.csv")],
            [("skip.exe.helper", "", "1"), ("skip.exe.helper", "Private Draft", "1")],
        )

    def test_rename_into_and_out_of_blacklist_starts_new_visible_interval(self):
        app = ProcessNode(1, 0, "app.exe")
        samples = self.sample(
            [tree(0, app), tree(1, app), tree(3, app), tree(5, app), tree(8, app)],
            [{}, {(1, 10): "公开"}, {(1, 10): "私密"}, {(1, 10): "恢复公开"}, {}],
        )
        hidden = samples[1][2]["windows"]
        self.assertEqual(hidden, {"added": [], "exited": [10], "renamed": []})
        shown = samples[2][2]["windows"]
        self.assertEqual(shown, {"added": [(1, "恢复公开", 10)], "exited": [], "renamed": []})
        self.assertCountEqual(
            [(row["窗口标题"], row["时长(秒)"]) for row in self.read("runs.csv")],
            [("公开", "2.000"), ("恢复公开", "3.000")],
        )
        self.assertCountEqual(
            [(row["窗口标题"], row["总时长(秒)"]) for row in self.read("totals.csv")],
            [("公开", "2.000"), ("恢复公开", "3.000")],
        )

    def test_reused_pid_and_window_follow_the_current_process_name(self):
        blocked = ProcessNode(1, 0, "skip.exe")
        visible = ProcessNode(1, 0, "app.exe")
        window = {(1, 10): "窗口"}
        (_, _, shown), (_, _, hidden) = self.sample(
            [tree(0, blocked), tree(2, visible), tree(5, blocked)],
            [window, window, window],
        )
        self.assertEqual(shown["processes"], {"added": [(1, "app.exe")], "exited": []})
        self.assertEqual(shown["windows"]["added"], [(1, "窗口", 10)])
        self.assertEqual(hidden["processes"], {"added": [], "exited": [1]})
        self.assertEqual(hidden["windows"]["exited"], [10])
        self.assertCountEqual(
            [(row["进程名"], row["窗口标题"], row["时长(秒)"]) for row in self.read("runs.csv")],
            [("app.exe", "", "3.000"), ("app.exe", "窗口", "3.000")],
        )

    def test_live_save_purges_session_and_unblocking_restarts_timer(self):
        app = ProcessNode(1, 0, "Editor.exe")
        helper = ProcessNode(2, 0, "helper.exe")
        windows = {(1, 10): "编辑器"}
        trees = [tree(1, app, helper), tree(300, app), tree(301, app), tree(302, app)]
        with patch.object(main, "getProcessSnapshots", return_value=iter(trees)), \
             patch.object(main, "getWindows", side_effect=[{}] + [windows] * 4):
            samples = main.getActivityChanges(tree(0), Mock(), self.log)
            self.at(1)
            next(samples)
            self.at(300)
            next(samples)
            self.log.writer.submit(lambda: None).result(timeout=5)
            self.assertEqual(len(self.read("runs.csv")), 3)
            rules = self.log.setBlacklist(["editor.exe", " EDITOR.EXE ", "helper.exe"], [])
            self.assertEqual(rules["processes"], ["editor.exe", "helper.exe"])
            self.log.writer.submit(lambda: None).result(timeout=5)
            self.assertEqual(self.read("runs.csv"), [])
            self.assertEqual(self.read("totals.csv"), [])
            self.log.setBlacklist(["helper.exe"], [])
            self.at(301)
            _, _, current = next(samples)
            self.assertEqual(current["processes"]["added"], [(1, "Editor.exe")])
            self.assertEqual(current["windows"]["added"], [(1, "编辑器", 10)])
            self.at(302)
            next(samples)
        self.log.close()
        self.assertEqual([r["时长(秒)"] for r in self.read("runs.csv")], ["1.000", "1.000"])
        saved = json.loads((self.folder / "blacklist.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"processes": ["helper.exe"], "windows": []})

    def test_failed_config_write_keeps_previous_rules(self):
        before = self.log.blacklistPath.read_bytes()
        with patch.object(Path, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.log.setBlacklist([], [])
        self.assertTrue(self.log.blacklist.blocks("skip.exe"))
        self.assertEqual(self.log.blacklistPath.read_bytes(), before)
