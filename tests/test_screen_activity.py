import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath
from archive_helpers import read_archived_csv, read_day_csv

sys.path.insert(0, str(getPath("python")))
import records
import screen_activity
import screen_capture
from screen_activity import BlockMean, ScreenSampler
from screen_grid import previewScreen, screenGrid
from screen_settings import DEFAULTS, loadSettings, saveSettings


class ScreenActivityTests(unittest.TestCase):
    def setUp(self):
        # 所有用例都禁止实际读取桌面。
        self.size = self.replace(screen_capture, "getScreenSize", return_value=(1920, 1080))
        self.cursor = self.replace(screen_capture, "getCursorPosition", return_value=(960, 540))
        self.capture = self.replace(screen_capture, "captureBlocks")

    def replace(self, obj, name, **kwargs):
        replacement = patch.object(obj, name, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def runLog(self):
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.folder = Path(folder.name)
        self.addCleanup(folder.cleanup)
        self.replace(records, "getPath", side_effect=lambda key: Path(folder.name) / getPath(key).name)
        log = records.RunLog()
        self.addCleanup(log.lock.close)
        self.addCleanup(log.writer.shutdown)
        self.addCleanup(log.screen.stop)
        return log

    def test_grid_covers_screen_exactly_even_at_edges_and_non_square_counts(self):
        for count in (4, 5, 19, 63, 64, 65, 127, 256):
            for mode in ("uniform", "center", "cursor"):
                for cursor in [(0, 0), (761, 432), (2020, -1)]:
                    settings = dict(DEFAULTS, mode=mode, blocks=count, strength=3)
                    grid = screenGrid(settings, (1919, 1079), cursor)
                    blocks = grid["blocks"]
                    self.assertEqual(len(blocks), count)
                    x = y = 0
                    for left, top, right, bottom in blocks:
                        self.assertEqual((left, top), (x, y))
                        self.assertGreater(right, left)
                        self.assertGreater(bottom, top)
                        if right == 1919:
                            x, y = 0, bottom
                        else:
                            x = right
                    self.assertEqual((x, y), (0, 1079))

    def test_preview_uses_the_sampling_layout_but_never_reads_cursor_or_pixels(self):
        uniform = previewScreen(dict(DEFAULTS, mode="uniform"), 0, 1)
        self.assertEqual(uniform["blocks"][0], (0, 0, 240, 135))
        self.assertEqual(uniform["blocks"][-1], (1680, 945, 1920, 1080))
        self.assertIsNone(uniform["focus"])
        center = dict(DEFAULTS, mode="center")
        grid = previewScreen(center, 0, 0)
        self.assertEqual(grid["focus"], (960, 540))
        widths = [r - l for l, _, r, _ in grid["blocks"][:8]]
        self.assertTrue(widths[0] > widths[1] > widths[2] > widths[3])
        self.assertEqual(widths, list(reversed(widths)))
        strong = previewScreen(dict(center, strength=3), .5, .5)
        self.assertGreater(strong["blocks"][0][2], widths[0])
        moving = dict(DEFAULTS, mode="cursor", enabled=True)
        self.assertEqual(previewScreen(moving, .5, .5), grid)
        self.assertEqual(previewScreen(moving, .25, .8),
                         screenGrid(moving, (1920, 1080), (480, 864)))
        self.capture.assert_not_called()
        self.cursor.assert_not_called()

    def test_long_mean_is_updated_after_scoring_and_static_intervals_decay(self):
        block = BlockMean(bytes([0]))
        self.assertAlmostEqual(block.compare(bytes([255]), .5), 100)
        self.assertEqual(block.compare(bytes([255]), .5), 0)
        self.assertEqual(block.compare(bytes([255]), .5), 0)
        long = 255 * (1 - .5 ** 3)
        self.assertAlmostEqual(block.compare(bytes([0]), .5), 70 + 30 * (long - 2) / 253)
        self.assertEqual(block.compare(bytes([2]), .5), 0)
        # 灰度均值相同但位置发生交换时，逐点比较仍能识别变化。
        swapped = BlockMean(bytes([0, 255]))
        self.assertAlmostEqual(swapped.compare(bytes([255, 0]), .1), 100)

    def test_per_block_color_change_weighting_and_rebaseline(self):
        sampler = ScreenSampler(dict(DEFAULTS, enabled=True, color="rgb", mode="center"))
        black, red = bytes(192), bytes([255, 0, 0]) * 64
        self.capture.side_effect = [[black] * 64, [red] + [black] * 63, [red] * 64, [black] * 64]
        self.assertEqual(sampler.sample(0), (None, []))
        blocks, color = self.capture.call_args.args
        self.assertEqual(color, "rgb")
        self.assertEqual(len(blocks), 64)
        total, scores = sampler.sample(5)
        self.assertEqual(scores, [33.333] + [0] * 63)
        _, _, w, h = blocks[0]
        self.assertEqual(total, round(100 / 3 * (1 / 64 + w * h / (1920 * 1080)) / 2, 3))
        self.assertEqual(sampler.sample(40), (None, []))
        self.size.return_value = (1280, 720)
        self.assertEqual(sampler.sample(5), (None, []))
        self.cursor.assert_not_called()

    def test_moving_pointer_does_not_compare_different_physical_pixels(self):
        self.capture.side_effect = lambda blocks, color: [
            bytes([sum(rect) % 256]) * 64 for rect in blocks
        ]
        sampler = ScreenSampler(dict(DEFAULTS, enabled=True, mode="cursor"))
        sampler.sample(0)
        self.cursor.return_value = (177, 309)
        self.assertEqual(sampler.sample(5), (0, [0] * 64))
        regions = self.capture.call_args.args[0]
        self.assertTrue(64 < len(regions) <= 128)
        self.assertEqual(len(set(regions)), len(regions))
        self.cursor.return_value = (1919, 0)
        self.capture.side_effect = lambda blocks, color: [bytes(64)] * len(blocks)
        self.assertGreater(sampler.sample(5)[0], 0)
        self.assertEqual(sampler.sample(5)[0], 0)
        self.assertEqual(len(self.capture.call_args.args[0]), 64)

    def test_default_off_no_worker_no_screen_file(self):
        log = self.runLog()
        log.startScreen()
        self.assertIsNone(log.screen.thread)
        self.assertFalse(log.screenSettingsPath.exists())
        log.setScreenSettings(dict(DEFAULTS, mode="cursor", color="rgb"))
        log.close()
        self.assertFalse(log.screen.path.exists())
        self.assertTrue(all("screen" not in log.archive.read(day) for day in log.archive.days()))
        self.size.assert_not_called()
        self.cursor.assert_not_called()
        self.capture.assert_not_called()
        with self.assertRaises(RuntimeError):
            log.setScreenSettings(dict(DEFAULTS, enabled=True))

    def test_live_switch_persistence_failure_and_pending_rows_survive_stop(self):
        log = self.runLog()
        saved = Event()
        original = log.screen.append

        def append(*args):
            original(*args)
            saved.set()

        self.capture.return_value = [bytes(64)] * 64
        enabled = dict(DEFAULTS, enabled=True)
        with patch("screen_settings.writeSettings", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                log.setScreenSettings(enabled)
        self.capture.assert_not_called()
        with patch.object(log.screen, "append", side_effect=append):
            log.setScreenSettings(enabled)
            self.assertTrue(saved.wait(3))
        self.assertEqual(loadSettings(log.screenSettingsPath), enabled)
        with patch("screen_settings.writeSettings", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                log.setScreenSettings(DEFAULTS)
        self.assertFalse(log.screenSettings["enabled"])
        self.assertIsNone(log.screen.thread)
        self.assertIsNone(log.screen.latest)
        log.setScreenSettings(DEFAULTS)
        log.close()
        self.assertEqual(loadSettings(log.screenSettingsPath), DEFAULTS)
        row, = read_archived_csv(self.folder, "screen.csv")
        self.assertEqual(row["状态"], "建立基准")
        self.assertEqual(row["活跃度(%)"], "")

    def test_restart_honors_saved_opt_in_and_stop_discards_inflight_read(self):
        log = self.runLog()
        saveSettings(log.screenSettingsPath, dict(DEFAULTS, enabled=True, mode="cursor"))
        log.close()
        restarted = records.RunLog()
        self.addCleanup(restarted.close)
        reading = Event()

        def capture(blocks, color):
            reading.set()
            restarted.screen.stopped.wait(3)
            return [bytes(64)] * len(blocks)

        self.capture.side_effect = capture
        restarted.startScreen()
        self.assertTrue(reading.wait(3))
        restarted.setScreenSettings(DEFAULTS)
        self.assertEqual(self.capture.call_count, 1)
        self.cursor.assert_called_once()
        self.assertFalse(restarted.screen.pending)
        self.assertIsNone(restarted.screen.thread)

    def test_five_second_schedule_missing_reading_recovery_and_csv(self):
        log = self.runLog()
        meter = log.screen
        black = [bytes(64)] * 64
        self.capture.side_effect = [black, OSError("测试失败"), black, [bytes([255] * 64)] * 64]
        clock = self.replace(screen_activity, "time")
        clock.monotonic.side_effect = [0, .1, 5, 5.1, 10, 10.1, 15, 15.1]
        clock.time.side_effect = [1700000100, 1700000105, 1700000110, 1700000115]

        def wait(delay):
            self.assertAlmostEqual(delay, 4.9)
            if self.capture.call_count == 4:
                meter.stopped.set()

        with patch.object(meter.stopped, "wait", side_effect=wait), self.assertLogs(level="ERROR"):
            meter.listen(dict(DEFAULTS, enabled=True, interval=5))
        self.assertEqual(meter.latest, {"timestamp": 1700000115, "active": 100, "status": "ok",
                                        "interval": 5, "start": 1700000110})
        for timestamp in (1700000115, 1700000116):
            changes = {"timestamp": timestamp, "processes": {"added": [], "exited": []},
                       "windows": {"added": [], "exited": [], "renamed": []}}
            log.update(changes, {})
            self.assertEqual(changes["screen"], meter.latest)
            self.assertEqual([p["timestamp"] for p in changes["screenSamples"]],
                             [1700000100, 1700000105, 1700000110, 1700000115])
            self.assertEqual([p["start"] for p in changes["screenSamples"]],
                             [None, None, None, 1700000110])
        log.checkpoint([])
        log.close()
        rows = read_day_csv(self.folder, "screen.csv", 1700000100)
        self.assertEqual([row["状态"] for row in rows], ["建立基准", "未获取", "建立基准", "正常"])
        self.assertEqual([row["活跃度(%)"] for row in rows], ["", "", "", "100.0"])
        self.assertEqual(rows[-1]["各块活跃度(%)"].split(), ["100.0"] * 64)
        self.assertEqual(rows[-1]["采样秒数"], "5.000")


if __name__ == "__main__":
    unittest.main()
