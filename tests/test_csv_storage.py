import codecs
import csv
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath

sys.path.insert(0, str(getPath("python")))
import csv_storage
from records import writeCsv
from sample_log import SampleLog
from screen_activity import formatBlockScores


class CsvStorageTests(unittest.TestCase):
    def setUp(self):
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "log.csv"
        self.header = ["时间", "读数"]

    def read(self):
        with self.path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.reader(file))

    def test_append_keeps_history_and_distinguishes_missing_from_zero(self):
        old = "时间,读数\r\n旧,0.0\r\n".encode("utf-8-sig")
        self.path.write_bytes(old)
        log = SampleLog(self.path, self.header)
        for row in [("缺失", None), ("新", 0)]:
            log.append(row, {})
            log.flush()
        log.flush()
        data = self.path.read_bytes()
        self.assertTrue(data.startswith(old))
        self.assertEqual(data.count(codecs.BOM_UTF8), 1)
        self.assertEqual(self.read(), [self.header, ["旧", "0.0"], ["缺失", ""], ["新", "0"]])

    @unittest.skipUnless(os.name == "nt", "Windows 文件压缩")
    def test_compression_failure_allows_append_and_replacement(self):
        with patch.object(csv_storage, "_control", side_effect=OSError("不支持压缩")), \
             patch.object(csv_storage.os, "fstat") as info:
            info.return_value.st_file_attributes = 0
            log = SampleLog(self.path, self.header)
            log.append(("新", 1), {})
            log.flush()
            self.assertEqual(self.read(), [self.header, ["新", "1"]])
            writeCsv(self.path, self.header, [("更改", "标题,\n换行")])
            self.assertEqual(self.read(), [self.header, ["更改", "标题,\n换行"]])

    @unittest.skipUnless(os.name == "nt", "Windows 文件压缩")
    def test_supported_volume_compresses_new_logs_and_replaced_snapshots(self):
        with self.path.with_suffix(".probe").open("w+b") as file:
            if not csv_storage.compressCsv(file):
                self.skipTest("测试目录不支持文件压缩")
        log = SampleLog(self.path, self.header)
        log.append(("采样", 0), {})
        log.flush()
        self.assertTrue(self.path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_COMPRESSED)
        for value in [1, 2]:
            writeCsv(self.path, self.header, [("快照", value)])
            self.assertTrue(self.path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_COMPRESSED)
            self.assertEqual(self.read(), [self.header, ["快照", str(value)]])

    def test_score_format_keeps_all_values_and_positions(self):
        self.assertEqual(formatBlockScores([]), "")
        self.assertEqual(formatBlockScores([0.0] * 64), " ".join(["0"] * 64))
        scores = [0.0, 0.001, 12.345, 100.0, 0.0] * 32
        self.assertEqual(list(map(float, formatBlockScores(scores).split())), scores)
