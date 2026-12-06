import tempfile
import unittest
from pathlib import Path

from modules.report.gen_word import (
    find_overview_png,
    _require_overview_png_and_bmps,
    auto_pick_mba_images,
    auto_pick_device_images,
)


class TestOverviewImageDiscovery(unittest.TestCase):
    def test_find_standard_a_png(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a.png").write_bytes(b"dummy")
            found = find_overview_png(p)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "a.png")

    def test_find_a2_png(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a(2).png").write_bytes(b"dummy")
            found = find_overview_png(p)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "a(2).png")

    def test_find_a_space_2_png(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a (2).png").write_bytes(b"dummy")
            found = find_overview_png(p)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "a (2).png")

    def test_priority_a_over_a2(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a (2).png").write_bytes(b"dummy2")
            (p / "a.png").write_bytes(b"dummy1")
            found = find_overview_png(p)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "a.png")

    def test_priority_a1_over_a2(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a(2).png").write_bytes(b"dummy2")
            (p / "a(1).png").write_bytes(b"dummy1")
            found = find_overview_png(p)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "a(1).png")

    def test_find_jpg_overview(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a (2).jpg").write_bytes(b"dummy")
            found = find_overview_png(p)
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "a (2).jpg")

    def test_reject_unrelated_png(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "audit_report.png").write_bytes(b"dummy")
            (p / "PS-SD001.BMP").write_bytes(b"bmp")
            found = find_overview_png(p)
            self.assertIsNone(found)

    def test_auto_pick_with_a2_png(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "a (2).png").write_bytes(b"dummy_overview")
            for i in range(1, 7):
                (p / f"PS-SD{i:03d}.BMP").write_bytes(b"bmp")

            mba_imgs = auto_pick_mba_images(p)
            self.assertTrue(mba_imgs["imga"].endswith("a (2).png"))

            dev_imgs = auto_pick_device_images(p)
            self.assertTrue(dev_imgs["imga"].endswith("a (2).png"))


if __name__ == "__main__":
    unittest.main()
