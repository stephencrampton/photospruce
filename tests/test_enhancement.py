import unittest
from unittest.mock import patch

from PIL import Image

from photospruce.enhancement import enhance_file
from photospruce.image.photos import comparison_path, enhanced_path
from tests.support import photo_file


class FileEnhancementTests(unittest.TestCase):
    def setUp(self):
        self.root, self.source, self.image = photo_file(self)

    @patch("photospruce.methods.seedvr2")
    def test_preview_multiple_strengths_one_inference(self, ai):
        ai.side_effect = lambda image, **kw: image
        result = enhance_file(self.source, model="seedvr2", preview=80, strengths=(0, 0.25, 0.6, 1))
        ai.assert_called_once()
        with Image.open(result) as photo:
            self.assertEqual(photo.size, (80, 48))
        with Image.open(comparison_path(result)) as sheet:
            self.assertGreater(sheet.width, sheet.height)
        self.assertFalse(enhanced_path(self.source).exists())

    def test_existing_comparison_and_dangling_links_protected(self):
        output = enhanced_path(self.source)
        sheet = comparison_path(output)
        sheet.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            enhance_file(self.source, compare=True)
        self.assertEqual(sheet.read_bytes(), b"keep")
        self.assertFalse(output.exists())
        output.symlink_to(self.root / "missing")
        with self.assertRaises(FileExistsError):
            enhance_file(self.source, strength=0)
        self.assertTrue(output.is_symlink())

    def test_write_failure_leaves_no_partial_files(self):
        real_save = Image.Image.save

        def fail_sheet(photo, file, **kw):
            if kw["format"] == "JPEG":
                file.write(b"partial")
                raise OSError("no space")
            return real_save(photo, file, **kw)

        with patch.object(Image.Image, "save", fail_sheet), self.assertRaises(OSError):
            enhance_file(self.source, compare=True, strength=0)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_invalid_arguments(self):
        for kw in (
            {"model": "other"},
            {"strength": float("nan")},
            {"timeout": 0},
            {"strengths": (-1,)},
            {"preview": 0},
            {"strengths": (1,) * 7},
        ):
            with self.assertRaises(ValueError):
                enhance_file(self.source, **kw)
