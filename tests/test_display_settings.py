import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath

sys.path.insert(0, str(getPath("python")))
import display_settings


PANELS = ["processes", "windows", "foreground", "activity", "audio", "screen"]


class DisplaySettingsTests(unittest.TestCase):
    def setUp(self):
        getPath("build").mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "settings" / "display_settings.json"
        paths = patch.object(display_settings, "getPath", return_value=self.path)
        paths.start()
        self.addCleanup(paths.stop)

    def write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(data, encoding="utf-8")

    def test_missing_file_defaults_without_creating_file(self):
        self.assertEqual(display_settings.getVisiblePanels(), PANELS)
        self.assertFalse(self.path.exists())
        panels = display_settings.getVisiblePanels()
        panels.clear()
        self.assertEqual(display_settings.getVisiblePanels(), PANELS)

    def test_invalid_file_defaults_without_overwriting(self):
        cases = ["{", "[]", "null", "{}", '{"visiblePanels": []}',
                 '{"visiblePanels": ["audio", "audio"]}',
                 '{"visiblePanels": ["unknown"]}', '{"visiblePanels": "audio"}',
                 '{"visiblePanels": [1]}']
        for data in cases:
            with self.subTest(data=data):
                self.write(data)
                self.assertEqual(display_settings.getVisiblePanels(), PANELS)
                self.assertEqual(self.path.read_text(encoding="utf-8"), data)
        self.path.write_bytes(b"\xff")
        self.assertEqual(display_settings.getVisiblePanels(), PANELS)
        self.assertEqual(self.path.read_bytes(), b"\xff")

    def test_save_and_load_in_canonical_order(self):
        source = ["audio", "processes", "activity"]
        expected = ["processes", "activity", "audio"]
        self.assertEqual(display_settings.saveVisiblePanels(source), expected)
        self.assertEqual(source, ["audio", "processes", "activity"])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")),
                         {"version": 2, "visiblePanels": expected})
        self.assertEqual(display_settings.getVisiblePanels(), expected)
        self.write('{"visiblePanels": ["screen", "windows"]}')
        self.assertEqual(display_settings.getVisiblePanels(), ["windows", "screen"])

    def test_legacy_file_adds_screen_without_rewriting(self):
        data = '{"visiblePanels": ["audio", "windows"]}'
        self.write(data)
        self.assertEqual(display_settings.getVisiblePanels(), ["windows", "audio", "screen"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), data)

    def test_version_two_can_persist_hidden_screen(self):
        display_settings.saveVisiblePanels(["audio", "windows"])
        self.assertEqual(display_settings.getVisiblePanels(), ["windows", "audio"])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {
            "version": 2,
            "visiblePanels": ["windows", "audio"],
        })

    def test_screen_can_be_the_only_visible_panel(self):
        self.assertEqual(display_settings.saveVisiblePanels(["screen"]), ["screen"])
        self.assertEqual(display_settings.getVisiblePanels(), ["screen"])

    def test_invalid_save_preserves_existing_file(self):
        display_settings.saveVisiblePanels(["audio"])
        before = self.path.read_bytes()
        for panels in [[], None, "audio", ("audio",), ["audio", "audio"],
                       ["unknown"], [" audio"], [1], [{}]]:
            with self.subTest(panels=panels):
                with self.assertRaises(ValueError):
                    display_settings.saveVisiblePanels(panels)
                self.assertEqual(self.path.read_bytes(), before)

    def test_failed_replace_preserves_file_and_removes_temporary_file(self):
        display_settings.saveVisiblePanels(["audio"])
        before = self.path.read_bytes()
        with patch.object(Path, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                display_settings.saveVisiblePanels(["processes"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_save_replaces_corrupt_file(self):
        self.write("broken")
        display_settings.saveVisiblePanels(["foreground"])
        self.assertEqual(display_settings.getVisiblePanels(), ["foreground"])

    def test_replay_inherits_main_once_then_saves_separately(self):
        with patch.object(display_settings, "getPath", lambda key: self.folder / (key + ".json")):
            display_settings.saveVisiblePanels(["activity", "screen"])
            self.assertEqual(display_settings.getReplayPanels(), ["activity", "screen"])
            display_settings.saveReplayPanels(["foreground"])
            self.assertEqual(display_settings.getVisiblePanels(), ["activity", "screen"])
            display_settings.saveVisiblePanels(["windows"])
            self.assertEqual(display_settings.getReplayPanels(), ["foreground"])
            with self.assertRaises(ValueError):
                display_settings.saveReplayPanels([])
            self.assertEqual(display_settings.getReplayPanels(), ["foreground"])


if __name__ == "__main__":
    unittest.main()
