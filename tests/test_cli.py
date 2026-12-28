import unittest
from unittest.mock import patch

from PIL import Image

from photospruce.config import DEFAULT_MODEL
from photospruce.enhancement import enhance_file, enhance_image
from photospruce.image.photos import enhanced_path
from tests.support import cli, photo_file


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.root, self.source, self.image = photo_file(self)

    @patch("photospruce.methods.seedvr2")
    def test_defaults_agree(self, ai):
        ai.return_value = Image.new("RGB", self.image.size, (200,) * 3)
        api = enhance_image(self.image)
        if DEFAULT_MODEL == "seedvr2":
            self.assertEqual(api.getpixel((0, 0)), (70,) * 3)
        else:
            self.assertEqual(api.tobytes(), enhance_image(self.image, model="natural").tobytes())
        file = enhance_file(self.source)
        custom = self.root / "custom.png"
        self.assertEqual(cli(self.source, "-o", custom)[0], 0)
        for path in (file, custom):
            with Image.open(path) as saved:
                self.assertEqual(saved.tobytes(), api.tobytes())
        self.assertEqual(ai.call_count, 3 if DEFAULT_MODEL == "seedvr2" else 0)

    def test_dry_run_is_read_only(self):
        dest = self.root / "new"
        code, report = cli(self.source, "--output-dir", dest, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("160x96", report)
        self.assertFalse(dest.exists())

    def test_stats_and_output_directory(self):
        folder = self.root / "out"
        code, report = cli(self.source, "--output-dir", folder, "--model", "faithful", "--stats")
        self.assertEqual(code, 0)
        self.assertIn("Elapsed", report)
        self.assertTrue((folder / enhanced_path(self.source).name).is_file())
