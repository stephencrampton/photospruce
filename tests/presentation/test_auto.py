"""Check the portable command against the phone entry point and real file outputs."""

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from photospruce.presentation.mobile import process
from tests.support import cli, ramp


class AutoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.album = self.root / "Family Photos"
        self.album.mkdir()
        self.photo = self.album / "Café.png"
        exif = Image.Exif()
        exif[271] = "Test camera"
        exif[315] = "private"
        ramp(0.43, 74).save(self.photo, exif=exif)

    def test_matches_mobile_with_default_and_optional_settings(self):
        original = self.photo.read_bytes()
        for level, scale, flags in (
            ("aggressive", False, []),
            ("conservative", True, ["--correction", "conservative", "--upscale"]),
        ):
            with self.subTest(level=level):
                mobile = self.root / f"{level}.png"
                report = json.loads(process(str(self.photo), str(mobile), level, scale))
                code, output = cli("auto", self.photo, *flags)
                self.assertEqual(code, 0, output)
                name = "Café 2_enhanced.png" if scale else "Café_enhanced.png"
                saved = self.album / name
                self.assertIn(name, output)
                self.assertEqual(saved.read_bytes(), mobile.read_bytes())
                for reason in report["reasons"]:
                    self.assertIn(reason, output)
                with Image.open(saved) as image:
                    self.assertNotIn(315, image.getexif())
                    self.assertEqual(image.getexif()[271], "Test camera")
                self.assertEqual(original, self.photo.read_bytes())

    def test_mobile_presets_and_slider_offsets_match_portable_exports(self):
        for level in ("adaptive", "detail", "low-light", "backlit"):
            with self.subTest(level=level):
                mobile = self.root / f"{level}.png"
                report = json.loads(process(str(self.photo), str(mobile), level, False, 7, -13, 5))
                folder = self.root / level
                folder.mkdir()
                code, output = cli(
                    "auto",
                    self.photo,
                    "--output-parent",
                    folder,
                    "--correction",
                    level,
                    "--brightness",
                    7,
                    "--shadows",
                    -13,
                    "--highlights",
                    5,
                )
                self.assertEqual(code, 0, output)
                self.assertEqual((folder / "Café_enhanced.png").read_bytes(), mobile.read_bytes())
                if level == "adaptive":
                    self.assertIn(report["scene"], output)

    def test_folder_errors_keep_successes_and_set_failure_status(self):
        broken = self.album / "0.jpg"
        broken.write_bytes(b"bad")
        nested = self.album / "Older"
        nested.mkdir()
        flat = nested / "flat.png"
        Image.new("RGB", (48, 48), "gray").save(flat)
        code, output = cli("auto", self.album)
        self.assertEqual(code, 1)
        self.assertIn("0.jpg", output)
        self.assertIn("Copied unchanged", output)
        saved = self.root / "Family Photos - Enhanced"
        self.assertTrue((saved / self.photo.name).exists())
        self.assertEqual(flat.read_bytes(), (saved / "Older/flat.png").read_bytes())
        broken.unlink()
        code, output = cli("auto", self.album, "--no-subfolders")
        self.assertEqual(code, 0, output)
        self.assertNotIn("flat.png", output)
        self.assertIn("Family Photos - Enhanced 2", output)

    def test_missing_source_and_nested_destination_fail_before_writing(self):
        for args in [(self.root / "missing",), (self.album, "--output-parent", self.album)]:
            code, output = cli("auto", *args)
            self.assertEqual(code, 1)
            self.assertIn("spruce auto:", output)
            self.assertEqual(list(self.album.iterdir()), [self.photo])
