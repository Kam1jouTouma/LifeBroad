import csv
import json
import sys
import unittest
from datetime import datetime
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "python"))
from csv_headers import ACTIVITY_HEADER, LEGACY_ACTIVITY_HEADER, AUDIO_HEADER, RUN_HEADER, SCREEN_HEADER
from replay import loadReplay


DAY = "2026-12-30"
MIDNIGHT = datetime.fromisoformat(DAY).timestamp()


def csvBytes(header, *rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def at(clock):
    return f"{DAY} {clock}"


class ReplayTests(unittest.TestCase):
    def testValidatesCalendarDateAndKeepsEmptyDay(self):
        for day in ("2026-2-1", "20261230", "2026-W53-3", "2026-02-29", "2026-12-30 "):
            with self.subTest(day=day), self.assertRaises(ValueError):
                loadReplay(day, {})
        result = loadReplay(DAY, {"runs": csvBytes(RUN_HEADER)})
        self.assertEqual(result, {
            "day": DAY, "start": None, "end": None, "runs": [], "activity": [],
            "audio": [], "audioInput": [], "screen": [], "skipped": 0,
            "summary": {"foregroundSeconds": 0, "topApps": [], "keys": None,
                        "clicks": None, "switches": 0, "unknown": 0},
        })

    def testClipsRunsAndCountsForegroundUnions(self):
        result = loadReplay(DAY, {"runs": csvBytes(
            RUN_HEADER,
            ["前台", "beta.exe", "网页", 22, 202, at("00:00:04"), at("00:00:12"), 8.25, "已切换"],
            ["前台", "alpha.exe", "文档,\n第 1 页", 11, 101, at("00:00:02"), at("00:00:06"),
             4, "已切换"],
            ["前台", "alpha.exe", "", 11, 101, "2026-12-29 23:59:58", at("00:00:03"), 5.0, "已切换"],
            ["前台", "delta.exe", "", 44, 404, at("00:00:15"), at("00:00:16"), 1, "已切换"],
            ["前台", "gamma.exe", "", 33, 303, at("00:00:12"), at("00:00:15"), 3, "已切换"],
            ["进程", "alpha.exe", "", 11, "", at("23:59:59.750"), "", 2.25, "运行中"],
            ["窗口", "beta.exe", "", 22, 202, at("20:00:00"), "", 9.375, "监测中断"],
            ["进程", "yesterday.exe", "", 55, "", "2026-12-29 23:59:58", at("00:00:00"),
             2, "已退出"],
            ["进程", "tomorrow.exe", "", 66, "", "2026-12-31 00:00:00", "", 4, "运行中"],
        )})

        runs = result["runs"]
        self.assertEqual(runs[0], ["前台", "alpha.exe", "", 11, 101,
                                  MIDNIGHT, MIDNIGHT + 3, 3, "已切换"])
        self.assertEqual(runs[1][2], "文档,\n第 1 页")
        self.assertEqual(runs[2][-2], 8.25)
        self.assertEqual(runs[-2][-3:], [MIDNIGHT + 72009.375, 9.375, "监测中断"])
        self.assertEqual(runs[-1], ["进程", "alpha.exe", "", 11, None,
                                   MIDNIGHT + 86399.75, MIDNIGHT + 86400, .25, "运行中"])
        self.assertEqual((result["start"], result["end"]), (MIDNIGHT, MIDNIGHT + 86400))
        self.assertEqual(result["summary"]["foregroundSeconds"], 16)
        self.assertEqual(result["summary"]["switches"], 5)
        self.assertEqual(result["summary"]["topApps"], [["beta.exe", 8], ["alpha.exe", 6], ["gamma.exe", 3]])

    def testPreservesMissingSamplesAndActualTotals(self):
        result = loadReplay(DAY, {
            "activity": csvBytes(
                LEGACY_ACTIVITY_HEADER,
                [at("00:00:04"), 2.5, 3, 1, "", 0],
                [at("00:00:02"), 1, "", "", "", ""],
                [at("00:00:03"), 0, 1, 0, 0, 0],
                [at("00:00:01"), 1, 0, 0, 0, 0],
                ["2026-12-31 00:00:00", 1, 1, 1, 1, 1],
            ),
            "audio": csvBytes(AUDIO_HEADER, [at("00:00:06"), 1, 0, "", "", ""],
                              [at("00:00:05"), 1, 21, 0, 0.0, 0.0]),
            "audio_input": csvBytes(AUDIO_HEADER, [at("00:00:05"), 1, 20, 0, 0.025, 0.035]),
            "screen": csvBytes(
                SCREEN_HEADER,
                [at("00:00:03.250"), 5, "正常", 128, "center", 2.2, "gray", 60, 0, "0 0"],
                [at("00:00:00.125"), 0, "建立基准", 128, "center", 2.2, "gray", 60, "", ""],
                [at("00:00:07.750"), 5, "未获取", 128, "center", 2.2, "gray", 60, "", ""],
            ),
        })
        self.assertEqual(result["activity"], [
            [MIDNIGHT + 1, 0, 0, 0, 0], [MIDNIGHT + 2, None, None, None, None],
            [MIDNIGHT + 3, None, 0, 0, 0], [MIDNIGHT + 4, 1.2, 0.4, None, 0],
        ])
        self.assertEqual(result["audio"], [[MIDNIGHT + 5, 0, 0], [MIDNIGHT + 6, None, None]])
        self.assertEqual(result["audioInput"], [[MIDNIGHT + 5, 0.025, 0.035]])
        self.assertEqual(result["screen"], [
            [MIDNIGHT + 0.125, None, "baseline", None], [MIDNIGHT + 3.25, 0, "ok", MIDNIGHT],
            [MIDNIGHT + 7.75, None, "error", None],
        ])
        self.assertEqual((result["start"], result["end"]), (MIDNIGHT, MIDNIGHT + 7.75))
        self.assertEqual(result["summary"]["keys"], 4)
        self.assertEqual(result["summary"]["clicks"], 1)
        self.assertEqual(result["summary"]["unknown"], 2)
        self.assertEqual(result["skipped"], 0)
        json.dumps(result, ensure_ascii=False, allow_nan=False)

    def testSkipsBadRowsAndKeepsValidSiblings(self):
        result = loadReplay(DAY, {
            "runs": csvBytes(
                RUN_HEADER,
                ["进程", "bad.exe", "", 22, "", at("00:00:04"), at("00:00:02"), 3, "已退出"],
                ["进程", "bad.exe", "", "pid", "", at("00:00:04"), at("00:00:06"), 2, "已退出"],
                ["进程", "bad.exe", "", 22, "", at("00:00:04"), "", "NaN", "运行中"],
                ["进程", "good.exe", "", 22, "", at("00:00:04"), at("00:00:05"), 1, "已退出"],
            ),
            "activity": csvBytes(
                LEGACY_ACTIVITY_HEADER,
                ["2026-12-30", 1, 2, 1, 0, 0],
                [at("00:00:04"), 1, -2, 1, 0, 0],
                [at("00:00:04"), 1, "", "", "", ""],
                [at("00:00:04"), 1, ""],
            ),
            "audio": csvBytes(AUDIO_HEADER, [at("00:00:06"), 1, 1, 0, "Infinity", ""]),
            "audio_input": csvBytes(["invalid header"], [at("00:00:06"), 1, 0, "", "", ""]),
            "screen": csvBytes(SCREEN_HEADER, [at("00:00:04"), 1, "未知状态", 128,
                                              "center", 2.2, "gray", 60, "", ""]),
        })
        self.assertEqual(len(result["runs"]), 1)
        self.assertEqual(result["activity"], [[MIDNIGHT + 4, None, None, None, None]])
        self.assertEqual(result["summary"]["keys"], None)
        self.assertEqual(result["summary"]["clicks"], None)
        self.assertEqual(result["summary"]["unknown"], 1)
        self.assertEqual(result["skipped"], 9)

    def testMixedClickHistoryKeepsTotalAndDoesNotInventRapidClicks(self):
        result = loadReplay(DAY, {"activity": csvBytes(
            ACTIVITY_HEADER, [at("00:01:01"), 1, 0, 3, 0, 1, ""],
            [at("00:01:03"), 2, 2, 6, 1, 10, 4])})
        self.assertEqual(result["activity"], [[MIDNIGHT + 61, 0, 3, 0, 1],
                                             [MIDNIGHT + 63, 1, 3, .5, 5, 2]])
        self.assertEqual(result["summary"]["unknown"], 0)
        self.assertEqual(result["summary"]["clicks"], 9)


if __name__ == "__main__":
    unittest.main()
