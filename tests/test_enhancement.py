import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, UnidentifiedImageError

from photospruce.enhancement import enhance_file, enhance_image, enhanced_path, seedvr2


class EnhancementTests(unittest.TestCase):
    def test_reject_tiff_disguised_as_png(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "photo.png"
            Image.new("I", (8, 8)).save(source, format="TIFF")
            with self.assertRaises(UnidentifiedImageError):
                enhance_file(source, model="faithful")

    def test_output_name(self):
        self.assertEqual(enhanced_path(Path("a/my photo.JPG")), Path("a/my photo_enhanced.JPG"))

    def test_faithful_jpeg_preserves_original(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "original.jpg"
            image = Image.new("RGB", (32, 24), "blue")
            exif = image.getexif()
            exif[36867] = "2001:05:06 12:00:00"
            image.save(source, exif=exif)
            original_bytes = source.read_bytes()
            output = enhance_file(source, model="faithful")
            self.assertEqual(source.read_bytes(), original_bytes)
            with Image.open(output) as result:
                self.assertEqual(result.size, (32, 24))
                self.assertEqual(result.getexif()[36867], "2001:05:06 12:00:00")
            with self.assertRaises(FileExistsError):
                enhance_file(source, model="faithful")

    def test_png_transparency(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "original.png"
            Image.new("RGBA", (16, 16), (10, 20, 30, 123)).save(source)
            with Image.open(enhance_file(source, model="faithful")) as result:
                self.assertEqual(result.getpixel((0, 0))[3], 123)

    @patch("photospruce.enhancement.seedvr2")
    def test_seedvr2_blend(self, model):
        original = Image.new("RGB", (16, 16), (0, 0, 0))
        model.return_value = Image.new("RGB", original.size, (200, 200, 200))
        result = enhance_image(original, model="seedvr2", strength=0.25)
        self.assertEqual(result.getpixel((0, 0)), (50, 50, 50))
        self.assertEqual(original.getpixel((0, 0)), (0, 0, 0))
        model.assert_called_once()
        model.reset_mock()
        self.assertEqual(
            enhance_image(original, model="seedvr2", strength=0).tobytes(), original.tobytes()
        )
        model.assert_not_called()

    @patch("photospruce.inference.shutil.which", return_value="/mock/mlxgen")
    @patch("photospruce.inference.subprocess.run")
    def test_seedvr2_adapter(self, run, _which):
        def fake_inference(command, check, timeout):
            self.assertTrue(check)
            self.assertIn("AbstractFramework/seedvr2-3b-4bit", command)
            source = Path(command[command.index("--image-path") + 1])
            output = Path(command[command.index("--output") + 1])
            with Image.open(source) as image:
                Image.new("RGB", image.size, "red").save(output)

        run.side_effect = fake_inference
        with patch("photospruce.inference.gpu_lock"):
            self.assertEqual(seedvr2(Image.new("RGB", (16, 16))).getpixel((0, 0)), (255, 0, 0))

    def test_invalid_strength(self):
        with self.assertRaises(ValueError):
            enhance_image(Image.new("RGB", (16, 16)), strength=1.1)


if __name__ == "__main__":
    unittest.main()
