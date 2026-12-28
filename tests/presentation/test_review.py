import tempfile
import unittest
from pathlib import Path

from PIL import Image

from photospruce.presentation.review import build


class ReviewTests(unittest.TestCase):
    def test_gallery_escapes_names_and_preserves_existing_file(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        paths = [folder / p for p in ("input", "earlier", "light", "strong")]
        for path in paths:
            path.mkdir()
            Image.new("RGB", (48, 48)).save(path / "photo & #1.jpg")
        page = folder / "review.html"
        self.assertEqual(
            build(
                paths[0],
                paths[2],
                paths[3],
                page,
                paths[1],
                {"photo & #1.jpg": ("</script>test", 0.2, 0.4)},
            ),
            1,
        )
        text = page.read_text()
        self.assertIn("photo%20%26%20%231.jpg", text)
        self.assertIn("Earlier", text)
        self.assertNotIn("</script>test", text)
        self.assertNotIn(str(folder), text)
        with self.assertRaises(FileExistsError):
            build(paths[0], paths[2], paths[3], page)

    def test_missing_output_not_silently_ignored(self):
        a = Path(self.enterContext(tempfile.TemporaryDirectory()))
        b = a / "empty"
        b.mkdir()
        Image.new("RGB", (48, 48)).save(a / "input.png")
        with self.assertRaises(ValueError):
            build(a, b, b, a / "review.html")
