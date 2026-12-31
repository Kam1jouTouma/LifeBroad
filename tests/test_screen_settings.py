import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath

sys.path.insert(0, str(getPath("python")))
import screen_settings


class ScreenSettingsTests(unittest.TestCase):
    def setUp(self):
        build = getPath("build")
        build.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=build)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "screen_settings.json"

    def valid_data(self):
        return dict(screen_settings.DEFAULTS)

    def test_factory_defaults(self):
        self.assertEqual(screen_settings.DEFAULTS, {
            "enabled": False,
            "blocks": 64,
            "mode": "center",
            "strength": 2.2,
            "color": "gray",
            "interval": 2,
            "baseline": 60,
        })

    def test_normalize_accepts_boundary_and_non_square_blocks(self):
        data = {
            "enabled": True,
            "blocks": 65,
            "mode": "cursor",
            "strength": 1.1,
            "interval": 3600,
            "color": "rgb",
            "baseline": 86400,
        }
        self.assertEqual(screen_settings.normalizeSettings(data), data)
        self.assertEqual(data["strength"], 1.1)

    def test_normalize_requires_exact_fields_and_rejects_invalid_values(self):
        valid = self.valid_data()
        cases = []
        for field, values in {
            "enabled": [0, 1, "true", None],
            "blocks": [True, 3, 257, 64.0, "64"],
            "mode": ["", "other", None],
            "strength": [True, 1.0, 3.1, float("nan"), float("inf"), "2"],
            "interval": [True, 0, 3601, 1.0],
            "color": ["RGB", "blue", None],
            "baseline": [True, 0, 86401, 60.0],
        }.items():
            for value in values:
                data = dict(valid)
                data[field] = value
                cases.append((field, value, data))
        missing = dict(valid)
        del missing["color"]
        extra = dict(valid, unexpected=True)
        for description, data in [("missing", missing), ("extra", extra),
                                  ("not a mapping", []), ("null", None)]:
            cases.append((description, data, data))

        for field, value, data in cases:
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    screen_settings.normalizeSettings(data)

    def test_load_missing_or_invalid_returns_independent_defaults_without_writing(self):
        first = screen_settings.loadSettings(self.path)
        self.assertEqual(first, screen_settings.DEFAULTS)
        self.assertIsNot(first, screen_settings.DEFAULTS)
        first["enabled"] = True
        self.assertEqual(screen_settings.loadSettings(self.path), screen_settings.DEFAULTS)
        self.assertFalse(self.path.exists())

        for raw in ["{", "[]", "null", "{}", '{"blocks": true}']:
            with self.subTest(raw=raw):
                self.path.write_text(raw, encoding="utf-8")
                self.assertEqual(screen_settings.loadSettings(self.path), screen_settings.DEFAULTS)
                self.assertEqual(self.path.read_text(encoding="utf-8"), raw)
        self.path.write_bytes(b"\xff")
        self.assertEqual(screen_settings.loadSettings(self.path), screen_settings.DEFAULTS)
        self.assertEqual(self.path.read_bytes(), b"\xff")

    def test_save_normalizes_and_loads(self):
        data = self.valid_data()
        data.update(enabled=True, blocks=63, strength=2, mode="center")
        saved = screen_settings.saveSettings(self.path, data)
        expected = dict(data, strength=2.0)
        self.assertEqual(saved, expected)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), expected)
        self.assertEqual(screen_settings.loadSettings(self.path), expected)

    def test_invalid_save_preserves_existing_file(self):
        screen_settings.saveSettings(self.path, self.valid_data())
        before = self.path.read_bytes()
        invalid = self.valid_data()
        invalid["interval"] = True
        with self.assertRaises(ValueError):
            screen_settings.saveSettings(self.path, invalid)
        self.assertEqual(self.path.read_bytes(), before)

    def test_save_replaces_corrupt_file(self):
        self.path.write_text("broken", encoding="utf-8")
        expected = self.valid_data()
        expected["enabled"] = True
        self.assertEqual(screen_settings.saveSettings(self.path, expected), expected)
        self.assertEqual(screen_settings.loadSettings(self.path), expected)


if __name__ == "__main__":
    unittest.main()
