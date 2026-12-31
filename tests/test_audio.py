import csv
import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from project_paths import getPath
from archive_helpers import read_day_csv

sys.path.insert(0, str(getPath("python")))
import audio_meter
import records
from audio_meter import AudioLog, AudioMeter, HEADER


START = 1700000000


class AudioTests(unittest.TestCase):
    def setUp(self):
        getPath("build").mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=getPath("build"))
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.audio = AudioLog(self.folder / "audio.csv")
        self.audio.lastTick = 0

    def rows(self, name="audio.csv"):
        with (self.folder / name).open(encoding="utf-8-sig", newline="") as file:
            return list(csv.reader(file))

    def test_threshold_peak_silence_and_missing_device(self):
        for level in (0.0, 0.009, ctypes.c_float(0.01).value, 0.712, float("nan"), -1.0):
            self.audio.meter.add(level)
        self.assertEqual(self.audio.sample(START + 1, 1), [
            {"timestamp": START + 1, "active": 35.6, "peak": 71.2}
        ])
        missing = self.audio.sample(START + 2, 2)[-1]
        self.assertIsNone(missing["active"])
        self.assertIsNone(missing["peak"])
        self.audio.meter.add(0)
        self.assertEqual(self.audio.sample(START + 3, 3)[-1],
                         {"timestamp": START + 3, "active": 0, "peak": 0})
        self.audio.flush()
        header, sound, gap, silence = self.rows()
        self.assertEqual(header, HEADER)
        self.assertEqual(sound[2:4], ["4", "2"])
        self.assertEqual(gap[2:], ["0", "", "", ""])
        self.assertEqual(silence[2:], ["1", "0", "0.0", "0.0"])

    def test_intensity_uses_level_and_duration_instead_of_threshold_ratio(self):
        for second, (levels, intensity, peak) in enumerate([
            ([0.02] * 20, 2, 2),
            ([0.005] * 20, 0.5, 0.5),
            ([0.0002] * 20, 0.02, 0.02),
            ([0.0, 0.0, 0.0, 0.8], 40, 80),
            ([0.3, 0.4], 35.4, 40),
            ([1.0] * 20, 100, 100),
        ], 1):
            for value in levels:
                self.audio.meter.add(value)
            sample = self.audio.sample(START + second, second)[-1]
            self.assertEqual(sample["active"], intensity)
            self.assertEqual(sample["peak"], peak)
        self.audio.flush()
        rows = self.rows()
        self.assertEqual(rows[1][2:], ["20", "20", "2.0", "2.0"])
        self.assertEqual(rows[2][2:], ["20", "0", "0.5", "0.5"])

    def test_input_without_a_packet_does_not_contribute_silence_or_disconnect(self):
        meter = AudioMeter(inputDevice=True)
        dll = Mock()

        def read(handle, result):
            if dll.AudioMeterRead.call_count == 1:
                return -1
            ctypes.cast(result, ctypes.POINTER(ctypes.c_float))[0] = 0.125
            meter.stopped.set()
            return 1

        dll.AudioMeterRead.side_effect = read
        with patch.object(audio_meter, "loadMeter", return_value=dll), \
             patch.object(audio_meter, "time") as clock, patch.object(meter.stopped, "wait"):
            clock.monotonic.side_effect = [0, 0, 0, 0.05, 0.05]
            meter.listen()
        dll.AudioMeterRefresh.assert_called_once()
        dll.AudioMeterClose.assert_called_once()
        self.assertEqual(meter.take(), (1, 1, 0.125, 0.125))

    def test_device_reconnect_and_cleanup(self):
        for inputDevice in (False, True):
            with self.subTest(inputDevice=inputDevice):
                meter = AudioMeter(inputDevice)
                dll = Mock()
                dll.AudioMeterOpen.return_value = 1
                dll.AudioMeterOpenInput.return_value = 1
                dll.AudioMeterRefresh.side_effect = [0, 1, 1]

                def read(handle, result):
                    if dll.AudioMeterRead.call_count == 1:
                        return 0  # 设备被拔出
                    ctypes.cast(result, ctypes.POINTER(ctypes.c_float))[0] = 0.25
                    meter.stopped.set()
                    return 1

                dll.AudioMeterRead.side_effect = read
                with patch.object(audio_meter, "loadMeter", return_value=dll), \
                     patch.object(audio_meter, "time") as clock, patch.object(meter.stopped, "wait"):
                    clock.monotonic.side_effect = [0, 0, 0, 1, 1, 2, 2]
                    meter.listen()
                self.assertEqual(dll.AudioMeterOpen.call_count, int(not inputDevice))
                self.assertEqual(dll.AudioMeterOpenInput.call_count, int(inputDevice))
                self.assertEqual(dll.AudioMeterRefresh.call_count, 3)
                self.assertEqual(meter.take(), (1, 1, 0.25, 0.25))
                dll.AudioMeterClose.assert_called_once()

    def test_legacy_dll_supports_output_only(self):
        dll = SimpleNamespace(AudioMeterOpen=Mock(return_value=1), AudioMeterRefresh=Mock(),
                              AudioMeterRead=Mock(), AudioMeterClose=Mock())
        inputMeter = AudioMeter(inputDevice=True)
        with patch.object(ctypes, "CDLL", return_value=dll), self.assertLogs(level="ERROR"):
            inputMeter.listen()
            self.assertTrue(inputMeter.failed)
            dll.AudioMeterOpen.assert_not_called()
            self.audio.meter.stopped.set()
            self.audio.meter.listen()
        self.assertFalse(self.audio.meter.failed)
        dll.AudioMeterOpen.assert_called_once()
        dll.AudioMeterClose.assert_called_once()

    def test_missing_dll_does_not_stop_recorder(self):
        with patch.object(audio_meter, "loadMeter", side_effect=OSError), self.assertLogs(level="ERROR"):
            self.audio.start(0)
            self.audio.meter.thread.join(3)
        self.assertTrue(self.audio.meter.failed)
        self.assertIsNone(self.audio.sample(START, 1))
        self.audio.flush()
        self.assertFalse(self.audio.path.exists())

    def test_checkpoint_partial_second_and_save_retry(self):
        with patch.object(records, "getPath", lambda key: self.folder / getPath(key).name), \
             patch.object(records, "time") as clock, patch.object(AudioMeter, "start"):
            clock.monotonic.return_value = 0
            log = records.RunLog()
            self.addCleanup(log.lock.close)
            self.addCleanup(log.writer.shutdown)
            log.startAudio()
            changes = {"processes": {"added": [], "exited": []},
                       "windows": {"added": [], "exited": [], "renamed": []}}
            for second in range(1, 301):
                clock.monotonic.return_value = second
                changes["timestamp"] = START + second
                log.audio.meter.add(0.02)
                if second % 2 == 0:
                    log.audioInput.meter.add(0.0)
                log.update(changes, {})
            log.writer.submit(lambda: None).result(timeout=5)
            self.assertEqual(len(changes["audio"]), 60)
            self.assertEqual(changes["audio"][0]["timestamp"], START + 241)
            self.assertEqual([point["timestamp"] for point in changes["audio"]],
                             [point["timestamp"] for point in changes["audioInput"]])
            self.assertEqual(changes["audio"][-1], {"timestamp": START + 300, "active": 2, "peak": 2})
            self.assertEqual(changes["audioInput"][-2:], [
                {"timestamp": START + 299, "active": None, "peak": None},
                {"timestamp": START + 300, "active": 0, "peak": 0},
            ])
            for name in ("audio.csv", "audio_input.csv"):
                batch = read_day_csv(self.folder, name, START)
                self.assertEqual(list(batch[0]), HEADER)
                self.assertEqual(len(batch), 300)
            clock.monotonic.return_value = 300.2
            clock.time.return_value = START + 300.2
            log.audio.meter.add(0.5)
            log.audioInput.meter.add(0.1)
            with patch.object(Path, "open", side_effect=PermissionError), self.assertRaises(PermissionError):
                log.close()
            log.close()
        rows = [list(row.values()) for row in read_day_csv(self.folder, "audio.csv", START)]
        inputRows = [list(row.values()) for row in read_day_csv(self.folder, "audio_input.csv", START)]
        self.assertEqual(len(rows), 301)
        self.assertEqual(len(inputRows), 301)
        self.assertEqual([row[0] for row in rows], [row[0] for row in inputRows])
        self.assertEqual(rows[-1][1:], ["0.200", "1", "1", "50.0", "50.0"])
        self.assertEqual(inputRows[-2][1:], ["1.000", "1", "0", "0.0", "0.0"])
        self.assertEqual(inputRows[-1][1:], ["0.200", "1", "1", "10.0", "10.0"])
