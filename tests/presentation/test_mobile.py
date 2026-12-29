"""The mobile bridge must use the Mac policy and leave original files untouched."""

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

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

    def test_2x_even_when_no_tone_correction_is_needed(self):
        ramp().save(self.source, format="PNG")
        report = json.loads(process(str(self.source), str(self.output), "conservative", True))
        self.assertEqual(report["method"], "original")
        self.assertIn("upscale_backend", report)
        with Image.open(self.output) as out:
            self.assertEqual(out.size, (1024, 768))
