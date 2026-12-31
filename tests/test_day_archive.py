import sys
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath

sys.path.insert(0, str(getPath("python")))
import records
from day_archive import DayArchive, HEADERS, csvBytes, csvRows
from csv_headers import LEGACY_ACTIVITY_HEADER
from sample_log import SampleLog


FIRST_DAY = "2026-12-30"
SECOND_DAY = "2026-12-31"
BEFORE = FIRST_DAY + " 23:59:58.000"
MIDNIGHT = SECOND_DAY + " 00:00:00.000"
AFTER = SECOND_DAY + " 00:00:01.000"


def timestamp(value):
    return datetime.fromisoformat(value).timestamp()


def run(name, start, end, seconds, status="已退出"):
    return ["进程", name, "", 42, "", start, end, seconds, status]


class DayArchiveTests(unittest.TestCase):
    def setUp(self):
        getPath("build").mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.archive = DayArchive(self.folder / "days")

    def read(self, day, key="runs"):
        return list(csvRows(key, self.archive.read(day)[key]))

    def testSplitAtMidnightConservesRecordedDuration(self):
        rows = [
            run("cross.exe", BEFORE, AFTER, "4.001"),
            run("ends.exe", BEFORE, MIDNIGHT, "2.123"),
            run("starts.exe", MIDNIGHT, AFTER, "1.234"),
            run("active.exe", BEFORE, "", "3.000", "运行中"),
        ]
        self.archive.save(rows, {}, timestamp(AFTER))
        self.assertEqual(self.archive.days(), [SECOND_DAY, FIRST_DAY])
        first = {row[1]: row for row in self.read(FIRST_DAY)}
        second = {row[1]: row for row in self.read(SECOND_DAY)}
        self.assertEqual(first["cross.exe"][5:], [BEFORE, MIDNIGHT, "2.667", "跨日延续"])
        self.assertEqual(second["cross.exe"][5:], [MIDNIGHT, AFTER, "1.334", "已退出"])
        self.assertEqual(sum(Decimal(day["cross.exe"][7]) for day in (first, second)), Decimal("4.001"))
        self.assertEqual(first["ends.exe"], [str(value) for value in rows[1]])
        self.assertNotIn("ends.exe", second)
        self.assertEqual(second["starts.exe"], [str(value) for value in rows[2]])
        self.assertNotIn("starts.exe", first)
        self.assertEqual(first["active.exe"][5:], [BEFORE, MIDNIGHT, "2.000", "跨日延续"])
        self.assertEqual(second["active.exe"][5:], [MIDNIGHT, "", "1.000", "运行中"])
        total = next(row for row in self.read(SECOND_DAY, "totals") if row[1] == "cross.exe")
        self.assertEqual(total[3:], ["1", "1.334"])

    def testRetryOnlyAppendsSamplesAfterTheirDayCommits(self):
        measurements = {
            "activity": [2, 1, 0, 0, 0],
            "audio": [2, 0, 0, 0],
            "audio_input": [2, 1, 0.5, 1],
            "screen": ["正常", 128, "center", 2.2, "gray", 60, 0, "0 0"],
        }
        logs = {}
        for key, values in measurements.items():
            log = logs[key] = SampleLog(self.folder / f"{key}.csv", HEADERS[key])
            log.append((BEFORE, "3.000", *values), {})
            log.append((MIDNIGHT, "3.000", *values), {})
        rows = [run("cross.exe", BEFORE, AFTER, "3.000")]
        write = self.archive.write

        def failSecondDay(day, files):
            if day == SECOND_DAY:
                raise PermissionError("blocked second day")
            write(day, files)

        with patch.object(self.archive, "write", side_effect=failSecondDay):
            with self.assertRaises(PermissionError):
                self.archive.save(rows, logs, timestamp(AFTER))
        self.assertEqual(self.archive.days(), [FIRST_DAY])
        for key, log in logs.items():
            self.assertEqual(list(log.batches()), [SECOND_DAY])
            self.assertEqual([row[0] for row in self.read(FIRST_DAY, key)], [BEFORE])

        for _ in range(2):
            self.archive.save(rows, logs, timestamp(AFTER))
        for day, ended in ((FIRST_DAY, BEFORE), (SECOND_DAY, MIDNIGHT)):
            self.assertEqual(len(self.read(day)), 1)
            for key in logs:
                self.assertEqual([row[0] for row in self.read(day, key)], [ended])
                self.assertFalse(logs[key].batches())

    def testMigrationResumesAfterPartialBackupWithoutChangingOriginals(self):
        paths = {key: self.folder / f"{key}.csv" for key in ("runs", "activity", "totals")}
        original = {
            "runs": csvBytes("runs", [run("old.exe", BEFORE, "", "3.000", "运行中")]),
            "activity": csvBytes("activity", [[MIDNIGHT, "1.000", "", "", "", "", ""]]),
            "totals": csvBytes("totals", [["进程", "old.exe", "", 1, "3.000"]]),
        }
        for key, content in original.items():
            paths[key].write_bytes(content)
        rename = Path.rename

        def failSecondRename(source, target):
            if source == paths["activity"]:
                raise PermissionError("blocked legacy activity")
            return rename(source, target)

        with patch.object(Path, "rename", autospec=True, side_effect=failSecondRename):
            with self.assertRaises(PermissionError):
                self.archive.migrate(paths)
        self.assertFalse(paths["runs"].exists())
        self.assertEqual(paths["activity"].read_bytes(), original["activity"])
        self.assertEqual(paths["totals"].read_bytes(), original["totals"])
        written = {day: self.archive.path(day).read_bytes() for day in self.archive.days()}
        self.assertEqual(set(written), {FIRST_DAY, SECOND_DAY})

        self.archive = DayArchive(self.folder / "days")
        self.archive.migrate(paths)
        self.archive.migrate(paths)
        for key, path in paths.items():
            self.assertFalse(path.exists())
            self.assertEqual((self.archive.folder / "original" / path.name).read_bytes(), original[key])
        self.assertEqual({day: self.archive.path(day).read_bytes() for day in self.archive.days()}, written)
        self.assertEqual(self.read(SECOND_DAY)[0][5:], [MIDNIGHT, "", "1.000", "监测中断"])
        self.assertEqual([row[0] for row in self.read(SECOND_DAY, "activity")], [MIDNIGHT])

    def testBlacklistPrunesCurrentSessionWhileKeepingEarlierRunsAfterRestart(self):
        now = timestamp(FIRST_DAY + " 12:00:00")

        def observe(log, moment, processes):
            changes = {"timestamp": moment, "processes": {"exited": [], "added": processes},
                       "windows": {"exited": [], "added": [], "renamed": []}}
            log.update(changes, {})

        with patch.object(records, "getPath", lambda key: self.folder / getPath(key).name), \
                patch.object(records, "time") as clock:
            clock.time.return_value = now
            clock.monotonic.return_value = 1
            first = records.RunLog()
            self.addCleanup(first.lock.close)
            self.addCleanup(first.writer.shutdown)
            observe(first, now, [(1, "app.exe")])
            clock.time.return_value = now + 5
            clock.monotonic.return_value = 6
            first.close()

            current = records.RunLog()
            self.addCleanup(current.lock.close)
            self.addCleanup(current.writer.shutdown)
            observe(current, now + 5, [(2, "app.exe"), (3, "stay.exe")])
            clock.time.return_value = now + 10
            clock.monotonic.return_value = 11
            for _ in range(2):
                self.assertEqual(current.replayDays(), [FIRST_DAY])
            self.assertEqual([row[3] for row in self.read(FIRST_DAY)], ["1", "2", "3"])
            current.setBlacklist(["APP.EXE"], [])
            current.replayDays()
            self.assertEqual([row[3] for row in self.read(FIRST_DAY)], ["1", "3"])
            current.close()
            records.RunLog().close()

        self.assertEqual([(row[3], row[7]) for row in self.read(FIRST_DAY)], [("1", "5.000"), ("3", "5.000")])

    def testInvalidDateDoesNotResolveToAnArchive(self):
        for day in ("../2026-12-30", "2026-12-30.zip", "2026-02-29", "2026-1-2", "20261230", ""):
            with self.subTest(day=day):
                with self.assertRaises(ValueError):
                    self.archive.read(day)
                with self.assertRaises(ValueError):
                    self.archive.write(day, {})
        self.archive.write(FIRST_DAY, {})
        (self.archive.folder / "2026-02-29.zip").touch()
        self.assertEqual(self.archive.days(), [FIRST_DAY])

    def testAppendNewClicksAfterMigratingLegacyActivity(self):
        path = self.folder / "activity.csv"
        old = ",".join(LEGACY_ACTIVITY_HEADER) + "\r\n" + BEFORE + ",1,3,2,0,4\r\n"
        path.write_bytes(old.encode("utf-8-sig"))
        self.archive.migrate({"activity": path})
        log = SampleLog(path, HEADERS["activity"])
        log.append((BEFORE, 1, 0, 2, 0, 0, 1), {})
        self.archive.save([], {"activity": log}, timestamp(BEFORE))
        self.assertEqual(self.read(FIRST_DAY, "activity"), [
            [BEFORE, "1", "3", "2", "0", "4", ""],
            [BEFORE, "1", "0", "2", "0", "0", "1"]])

    def testUnrelatedFilesInSelectedFolderRemainUntouched(self):
        totals = self.folder / "totals.csv"
        totals.write_bytes(b"item,amount\r\nhello,1\r\n")
        with self.assertRaises(ValueError):
            self.archive.migrate({"totals": totals})
        self.assertEqual(totals.read_bytes(), b"item,amount\r\nhello,1\r\n")
        package = self.archive.path(FIRST_DAY)
        with ZipFile(package, "w") as archive:
            archive.writestr("unrelated.txt", b"keep")
        original = package.read_bytes()
        with self.assertRaises(OSError):
            self.archive.save([], {}, timestamp(BEFORE))
        self.assertEqual(package.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
