import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


if sys.platform == "win32":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "python"))
    import screen_capture as capture


@unittest.skipUnless(sys.platform == "win32", "需要 Windows GDI")
class ScreenCaptureTests(unittest.TestCase):
    def setUp(self):
        self.blocks = [(16, 0, 24, 8), (0, 0, 16, 16)]
        self.getDC = self.enterPatch(capture.user32, "GetDC")
        self.releaseDC = self.enterPatch(capture.user32, "ReleaseDC", return_value=1)
        self.enterPatch(capture, "_screenSize", return_value=(24, 16))

    def enterPatch(self, target, name, **options):
        mock = patch.object(target, name, **options)
        self.addCleanup(mock.stop)
        return mock.start()

    def setSource(self):
        # 测试只从自建的内存 DC 读取。左侧色块覆盖缩采样和行列顺序。
        source = capture.gdi32.CreateCompatibleDC(None)
        self.assertTrue(source)
        self.addCleanup(capture.gdi32.DeleteDC, source)
        self.getDC.return_value = source

        info = capture._BitmapInfo(capture._BitmapInfoHeader(
            ctypes.sizeof(capture._BitmapInfoHeader), 24, -16, 1, 32))
        bits = ctypes.c_void_p()
        bitmap = capture.gdi32.CreateDIBSection(source, ctypes.byref(info), 0,
                                                ctypes.byref(bits), None, 0)
        self.assertTrue(bitmap)
        self.addCleanup(capture.gdi32.DeleteObject, bitmap)
        previous = capture._selectBitmap(source, bitmap)
        self.addCleanup(capture.gdi32.SelectObject, source, previous)
        self.assertTrue(capture.gdi32.GdiFlush())

        pixels = bytearray()
        for y in range(16):
            for x in range(24):
                if x < 16:
                    pixels.extend((73, (y // 2) * 22, (x // 2) * 30, 0))
                else:
                    pixels.extend((0, 128, 255, 0))
        ctypes.memmove(bits, bytes(pixels), len(pixels))
        return source

    def test_samples_memory_bitmap_in_block_and_row_order(self):
        self.setSource()
        rgb = capture.captureBlocks(self.blocks, "rgb")
        gray = capture.captureBlocks(self.blocks, "gray")
        expected = bytes(channel for y in range(8) for x in range(8)
                         for channel in (x * 30, y * 22, 73))
        self.assertEqual(rgb, [bytes((255, 128, 0)) * 64, expected])
        self.assertEqual(gray[0], bytes((151,)) * 64)
        self.assertEqual(len(gray[1]), 64)
        self.assertEqual((gray[1][0], gray[1][7], gray[1][56], gray[1][63]), (8, 71, 99, 162))

    def test_rejects_full_screen_and_invalid_regions_before_opening_screen_dc(self):
        self.assertEqual(capture.captureBlocks([], "gray"), [])
        for blocks in ([self.blocks[0], (0, 0, 24, 16)], [(0, 0, 24, 16)],
                       [(-1, 0, 24, 16)], [(0, 0, 25, 16)], [(0, 0, 0, 16)],
                       [(0.5, 0, 8, 8)], self.blocks * 513):
            with self.subTest(blocks=blocks[:2], count=len(blocks)):
                with self.assertRaises(ValueError):
                    capture.captureBlocks(blocks, "gray")
        with self.assertRaises(ValueError):
            capture.captureBlocks(self.blocks, "rgba")
        self.getDC.assert_not_called()

    def test_accepts_1024_blocks_and_samples_small_regions(self):
        self.setSource()
        self.assertEqual(capture.captureBlocks([(23, 7, 24, 8)] * 1024, "rgb"),
                         [bytes((255, 128, 0)) * 64] * 1024)

    def test_releases_resources_and_restores_thread_dpi_when_a_blit_fails(self):
        source = self.setSource()
        realStretch = capture.gdi32.StretchBlt

        def failSecond(*args):
            return realStretch(*args) if stretch.call_count == 1 else 0

        stretch = self.enterPatch(capture.gdi32, "StretchBlt", side_effect=failSecond)
        deleteDC = self.enterPatch(capture.gdi32, "DeleteDC", wraps=capture.gdi32.DeleteDC)
        deleteObject = self.enterPatch(capture.gdi32, "DeleteObject", wraps=capture.gdi32.DeleteObject)
        getDpi = capture.user32.GetThreadDpiAwarenessContext
        getDpi.argtypes = []
        getDpi.restype = ctypes.c_void_p
        previousDpi = getDpi()
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        process = kernel32.GetCurrentProcess()
        getGuiResources = capture.user32.GetGuiResources
        getGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        getGuiResources.restype = ctypes.c_ulong
        previousGdiObjects = getGuiResources(process, 0)
        self.assertGreater(previousGdiObjects, 0)

        with self.assertRaisesRegex(OSError, "StretchBlt"):
            capture.captureBlocks(self.blocks, "gray")

        self.releaseDC.assert_called_once_with(None, source)
        self.assertEqual(deleteDC.call_count, 1)
        self.assertEqual(deleteObject.call_count, 1)
        self.assertTrue(capture.gdi32.GdiFlush())
        self.assertEqual(getGuiResources(process, 0), previousGdiObjects)
        self.assertEqual(getDpi(), previousDpi)


if __name__ == "__main__":
    unittest.main()
