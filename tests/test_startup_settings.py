import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath
sys.path.insert(0, str(getPath("python")))
import startup_settings as settings


class StartupSettingsTests(unittest.TestCase):
    def setUp(self):
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings" / "startup.json"
        self.entry = Path(folder.name) / "app folder" / "start.py"
        paths = patch.object(settings, "getPath", side_effect=lambda key:
                             self.entry if key == "ui_start" else self.path)
        paths.start()
        self.addCleanup(paths.stop)
        self.values = {}
        registry = MagicMock()
        def query(key, name):
            if name not in self.values:
                raise FileNotFoundError(name)
            return self.values[name], registry.REG_SZ
        def delete(key, name):
            if name not in self.values:
                raise FileNotFoundError(name)
            del self.values[name]
        registry.QueryValueEx.side_effect = query
        registry.SetValueEx.side_effect = lambda key, name, reserved, kind, value: self.values.update({name: value})
        registry.DeleteValue.side_effect = delete
        mocked = patch.object(settings, "winreg", registry)
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_admin_defaults_for_missing_corrupt_or_invalid_config(self):
        self.assertIs(settings.adminEnabled(), False)
        self.assertFalse(self.path.exists())
        self.path.parent.mkdir(parents=True)
        for data in ["{", "[]", "null", "{}", '{"runAsAdmin": 1}', '{"runAsAdmin": "true"}']:
            with self.subTest(data=data):
                self.path.write_text(data, encoding="utf-8")
                self.assertIs(settings.adminEnabled(), False)
                self.assertEqual(self.path.read_text(encoding="utf-8"), data)

    def test_admin_round_trip_and_strict_validation(self):
        for enabled in [True, False]:
            self.assertIs(settings.saveAdminEnabled(enabled), enabled)
            self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"runAsAdmin": enabled})
            self.assertIs(settings.adminEnabled(), enabled)
        before = self.path.read_bytes()
        for value in [None, 0, 1, "true", [], {}]:
            with self.assertRaises(ValueError):
                settings.saveAdminEnabled(value)
            self.assertEqual(self.path.read_bytes(), before)
            with self.assertRaises(ValueError):
                settings.saveStartupEnabled(value)
        self.assertEqual(self.values, {})

    def test_command_selects_pythonw_when_available_and_quotes_paths(self):
        executable = self.path.parent / "python.exe"
        executable.parent.mkdir(parents=True)
        with patch.object(sys, "executable", str(executable)):
            self.assertEqual(settings.startupCommand(), subprocess.list2cmdline([str(executable), str(self.entry)]))
            pythonw = executable.with_name("pythonw.exe")
            pythonw.touch()
            self.assertEqual(settings.startupCommand(), subprocess.list2cmdline([str(pythonw), str(self.entry)]))

    def test_frozen_startup_uses_executable_without_python_entry(self):
        executable = self.path.parent / "LifeBroad.exe"
        with patch.object(sys, "executable", str(executable)), \
             patch.object(sys, "frozen", True, create=True):
            self.assertEqual(settings.startupCommand(), subprocess.list2cmdline([str(executable)]))

    def test_startup_round_trip_and_repeated_disable(self):
        self.assertIs(settings.isStartupEnabled(), False)
        self.assertIs(settings.saveStartupEnabled(True), True)
        self.assertEqual(self.values, {"LifeBroad": settings.startupCommand()})
        self.assertIs(settings.isStartupEnabled(), True)
        self.assertIs(settings.saveStartupEnabled(False), False)
        self.assertIs(settings.saveStartupEnabled(False), False)
        self.assertEqual(self.values, {})

    def test_foreign_entry_is_neither_overwritten_nor_deleted(self):
        self.values["LifeBroad"] = "other application.exe"
        self.assertIs(settings.isStartupEnabled(), False)
        for enabled in [True, False]:
            with self.assertRaises(OSError):
                settings.saveStartupEnabled(enabled)
            self.assertEqual(self.values["LifeBroad"], "other application.exe")


if __name__ == "__main__":
    unittest.main()
