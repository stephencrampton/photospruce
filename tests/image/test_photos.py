import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageCms, UnidentifiedImageError

from photospruce.enhancement import enhance_file
from photospruce.image.photos import enhanced_path
from tests.support import photo_file


class PhotoTests(unittest.TestCase):
    def setUp(self):
        self.root, self.source, self.image = photo_file(self)

    def test_orientation_and_icc(self):
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        exif = Image.Exif()
        exif[274] = 6
        self.image.save(self.source, icc_profile=icc, exif=exif)
        with Image.open(enhance_file(self.source, strength=0)) as result:
            self.assertEqual(result.size, (96, 160))
            self.assertEqual(result.getexif().get(274, 1), 1)
            self.assertEqual(result.info["icc_profile"], icc)

    def test_heic(self):
        source = self.root / "camera.HEIC"
        self.image.save(source, format="HEIF")
        output = enhance_file(source, model="natural")
        with Image.open(output) as result:
            self.assertEqual(result.format, "JPEG")
            self.assertEqual(result.size, self.image.size)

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
