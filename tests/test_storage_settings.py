import json
import os
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project / "src"))
sys.path.insert(0, str(project / "src" / "python"))
sys.path.insert(0, str(project / "src" / "ui"))
from project_paths import ProjectPaths
import storage_settings as settings
import start


class StorageSettingsTests(unittest.TestCase):
    def setUp(self):
        build = project / "build"
        build.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=build)
        self.addCleanup(folder.cleanup)
        self.workspace = Path(folder.name).resolve()
        self.root = self.workspace / "程序 目录"
        self.assets = self.workspace / "打包资源"
        self.other_cwd = self.workspace / "调用目录"
        for directory in (self.root, self.assets, self.other_cwd):
            directory.mkdir()
        shutil.copyfile(project / ".path", self.assets / ".path")
        self.default = self.root / "data"
        self.config = self.root / "LifeBroad.local.json"
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.other_cwd)
        self.paths = ProjectPaths(self.root, self.assets)
        patcher = patch.object(settings, "paths", self.paths)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_frozen_resource_and_executable_paths_are_independent(self):
        executable = self.root / "LifeBroad.exe"
        executable.touch()
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "executable", str(executable)), \
             patch.object(sys, "_MEIPASS", str(self.assets), create=True):
            get_path = runpy.run_path(str(project / "src" / "project_paths.py"))["getPath"]
        self.assertEqual(get_path("ui_index"), self.assets / "src" / "ui" / "index.html")
        self.assertEqual(get_path("process_tree_dll"), self.assets / "bin" / "ProcessTree.dll")
        self.assertEqual(get_path("storage_settings"), self.config)
        self.assertEqual(get_path("data"), self.default)
        self.assertEqual(get_path("runs"), self.default / "runs.csv")
        self.assertFalse(self.config.exists())

    def test_relative_path_applies_after_restart_and_preserves_old_data(self):
        value = "自定义 数据 $存档"
        destination = self.root / value
        old_runs = self.paths.get("runs")
        old_runs.parent.mkdir()
        old_runs.write_bytes(b"existing records\n")

        self.assertEqual(settings.saveStorageDirectory(f"  {value}  "), {
            "current": str(self.default), "configured": value,
            "target": str(destination), "defaultPath": str(self.default),
        })
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")),
                         {"dataDirectory": value})
        self.assertEqual(self.paths.get("runs"), old_runs)
        self.assertEqual(old_runs.read_bytes(), b"existing records\n")
        self.assertEqual(list(destination.iterdir()), [])
        self.assertFalse((self.other_cwd / value).exists())

        restarted = ProjectPaths(self.root, self.assets)
        self.assertEqual(restarted.get("data"), destination)
        self.assertEqual(restarted.get("runs"), destination / "runs.csv")
        self.assertEqual(restarted.get("days"), destination / "days")
        self.assertEqual(restarted.get("screen_settings"), destination / "screen_settings.json")
        with patch.object(settings, "paths", restarted):
            self.assertEqual(settings.getStorageSettings()["current"], str(destination))

    def test_absolute_directory_and_restore_default_apply_after_restart(self):
        destination = self.workspace / "absolute $ 路径"
        saved = settings.saveStorageDirectory(str(destination))
        self.assertEqual(saved["current"], str(self.default))
        self.assertEqual(saved["configured"], str(destination))
        self.assertEqual(saved["target"], str(destination))
        restarted = ProjectPaths(self.root, self.assets)
        self.assertEqual(restarted.get("data"), destination)
        with patch.object(settings, "paths", restarted):
            reset = settings.saveStorageDirectory("")
            self.assertEqual(reset, {
                "current": str(destination), "configured": "",
                "target": str(self.default), "defaultPath": str(self.default),
            })
            self.assertEqual(restarted.get("runs"), destination / "runs.csv")
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")),
                         {"dataDirectory": ""})
        self.assertEqual(ProjectPaths(self.root, self.assets).get("runs"), self.default / "runs.csv")

    def test_invalid_path_preserves_previous_configuration(self):
        expected = settings.saveStorageDirectory("original")
        before = self.config.read_bytes()
        invalid_paths = [None, 17, "bad\0path"]
        if os.name == "nt":
            invalid_paths.extend([f"{self.root.drive}partial", r"\partial"])
        for path in invalid_paths:
            with self.subTest(path=path):
                with self.assertRaises((ValueError, OSError)):
                    settings.saveStorageDirectory(path)
                self.assertEqual(self.config.read_bytes(), before)
                self.assertEqual(settings.getStorageSettings(), expected)

    def test_existing_file_cannot_be_used_as_directory(self):
        expected = settings.saveStorageDirectory("original")
        before = self.config.read_bytes()
        target = self.root / "already a file"
        target.write_bytes(b"existing file\n")
        with self.assertRaises(OSError):
            settings.saveStorageDirectory(str(target))
        self.assertEqual(target.read_bytes(), b"existing file\n")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(settings.getStorageSettings(), expected)

    def test_bad_settings_use_default_with_notice_and_keep_file(self):
        for raw in ("{", "[]", "{}", '{"dataDirectory": 3}'):
            self.config.write_text(raw, encoding="utf-8")
            restarted = ProjectPaths(self.root, self.assets)
            self.assertEqual(restarted.current, self.default)
            self.assertTrue(restarted.notice)
            self.assertEqual(self.config.read_text(encoding="utf-8"), raw)

    def test_failed_directory_write_probe_preserves_previous_configuration(self):
        expected = settings.saveStorageDirectory("original")
        before = self.config.read_bytes()
        target = self.root / "unwritable target"
        with patch.object(settings, "NamedTemporaryFile", side_effect=PermissionError) as probe:
            with self.assertRaises(PermissionError):
                settings.saveStorageDirectory(str(target))
        probe.assert_called_once_with(dir=target)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(settings.getStorageSettings(), expected)

    def test_cache_cleanup_retries_only_its_own_directory(self):
        cache = self.root / ".webview-test"
        cache.mkdir()
        other = self.root / ".webview-other"
        other.mkdir()
        remove = shutil.rmtree

        def release(path, ignore_errors):
            if cleanup.call_count == 2:
                remove(path, ignore_errors=ignore_errors)

        with patch.object(start.time, "sleep") as sleep, \
             patch.object(start.shutil, "rmtree", side_effect=release) as cleanup:
            start.retryCacheCleanup(cache)
            self.assertEqual(cleanup.call_count, 2)
            self.assertEqual(sleep.call_count, 2)
            cleanup.assert_called_with(cache, ignore_errors=True)
        self.assertFalse(cache.exists())
        self.assertTrue(other.is_dir())

    def test_failed_configuration_replace_keeps_disk_and_memory_in_sync(self):
        expected = settings.saveStorageDirectory("original")
        before = self.config.read_bytes()
        with patch.object(Path, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                settings.saveStorageDirectory("other")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(settings.getStorageSettings(), expected)
        self.assertEqual({path.name for path in self.root.iterdir()},
                         {self.config.name, "original", "other"})


if __name__ == "__main__":
    unittest.main()
