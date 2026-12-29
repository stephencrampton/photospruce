"""The mobile bridge must use the Mac policy and leave original files untouched."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from photospruce.orchestration.automatic import enhance
from photospruce.presentation.mobile import process
from tests.support import ramp


class MobileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "original"
        self.output = self.root / "edited.png"

    def run_bridge(self, level="conservative"):
        return json.loads(process(str(self.source), str(self.output), level))

    def test_no_change_does_not_publish_duplicate(self):
        ramp().save(self.source, format="PNG")
        data = self.source.read_bytes()
        report = self.run_bridge()
        self.assertNotIn("output", report)
        self.assertEqual(report["method"], "original")
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), data)

    @patch("photospruce.presentation.mobile.app_edit")
    def test_low_space_stops_before_processing(self, enhance):
        ramp().save(self.source, format="PNG")
        with patch("photospruce.presentation.mobile.shutil.disk_usage") as usage:
            usage.return_value.free = 512 * 384 * 4
            with self.assertRaisesRegex(OSError, "storage"):
                process(str(self.source), str(self.output), "aggressive", True)
        enhance.assert_not_called()
        self.assertFalse(self.output.exists())

    @patch("photospruce.presentation.mobile.app_edit")
    def test_large_upscale_rejected_before_processing(self, enhance):
        Image.new("1", (4000, 3500)).save(self.source, format="PNG")
        with self.assertRaisesRegex(ValueError, "13 MP"):
            process(str(self.source), str(self.output), "aggressive", True)
        enhance.assert_not_called()

    def test_both_settings_match_mac_and_preserve_alpha(self):
        rgba = ramp(0.43, 74).convert("RGBA")
        rgba.putalpha(123)
        metadata = Image.Exif()
        metadata[315] = "private"
        rgba.save(self.source, format="PNG", exif=metadata)
        for level in ("conservative", "aggressive"):
            self.output = self.root / f"{level}.png"
            target, expected, _ = enhance(rgba, None, level, "auto", review_sheet=False)
            report = self.run_bridge(level)
            for key in ("method", "score", "reasons", "quality"):
                self.assertEqual(report[key], expected[key])
            self.assertEqual(report["output"], self.output.name)
            with Image.open(self.output) as out:
                self.assertEqual(out.convert("RGB").tobytes(), target.tobytes())
                self.assertEqual(out.getchannel("A").getextrema(), (123, 123))
                self.assertNotIn(315, out.getexif())

    def test_existing_destination_and_unknown_settings(self):
        ramp(0.45, 72).save(self.source, format="PNG")
        self.output.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            self.run_bridge()
        with self.assertRaises(ValueError):
            self.run_bridge("unknown")
        self.assertEqual(self.output.read_bytes(), b"previous")

    def test_rotated_capture_metadata_survives_upscale(self):
        metadata = Image.Exif()
        metadata[271] = "Test Camera"
        metadata[272] = "Model 1"
        metadata[274] = 6
        metadata[34665] = {
            36867: "2008:09:10 12:34:56",
            36881: "-07:00",
            33434: IFDRational(1, 120),
            42033: "body serial",
            42036: "Test Lens",
            40962: 512,
            40963: 384,
        }
        metadata[34853] = {
            1: "S",
            2: tuple(map(IFDRational, (12, 34, 56))),
            3: "E",
            4: tuple(map(IFDRational, (78, 9, 10))),
        }
        ramp().save(self.source, format="JPEG", exif=metadata)
        self.output = self.root / "result.jpg"
        process(str(self.source), str(self.output), "conservative", True)
        with Image.open(self.output) as edited:
            exif = edited.getexif()
            self.assertEqual((exif[271], exif[272], exif[274]), ("Test Camera", "Model 1", 1))
            details = exif.get_ifd(34665)
            self.assertEqual((details[40962], details[40963]), (768, 1024))
            self.assertEqual(edited.size, (768, 1024))
            for tag in (36867, 36881, 33434, 42036):
                self.assertEqual(details[tag], metadata[34665][tag])
            self.assertNotIn(42033, details)
            self.assertEqual(exif.get_ifd(34853), metadata[34853])

    def test_2x_even_when_no_tone_correction_is_needed(self):
        ramp().save(self.source, format="PNG")
        report = json.loads(process(str(self.source), str(self.output), "conservative", True))
        self.assertEqual(report["method"], "original")
        self.assertIn("upscale_backend", report)
        with Image.open(self.output) as out:
            self.assertEqual(out.size, (1024, 768))
