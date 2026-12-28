import base64
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from photospruce.presentation.review import build, main


class ReviewTests(unittest.TestCase):
    def test_embedded_gallery_keeps_full_images_and_existing_linked_gallery(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = folder / "Photos"
        linked = folder / "PhotoSpruce-review-Photos.html"
        linked.write_text("previous gallery")
        images = []
        for i, suffix in enumerate(("", "-enhanced-conservative", "-enhanced-aggressive")):
            album = folder / ("Photos" + suffix) / "Trip"
            album.mkdir(parents=True)
            path = album / "day #1.jpeg"
            Image.new("RGB", (48, 48), (40 * i, 10, 50)).save(path)
            images.append(path.read_bytes())
        with patch("builtins.print"):
            self.assertEqual(main([str(source), "--embed"]), 0)
        self.assertEqual(linked.read_text(), "previous gallery")
        page = (folder / "PhotoSpruce-review-Photos-embedded.html").read_text()
        data = json.loads(page.split("const {photos,labels}=")[1].split(";\n")[0])
        row = data["photos"][0]
        self.assertEqual(row["name"], "Trip/day #1.jpeg")
        encoded = dict(re.findall(r'<script type="image/jpeg" id="([^"]+)">([^<]+)</script>', page))
        self.assertEqual([base64.b64decode(encoded[url[1:]]) for url in row["urls"]], images)
        self.assertNotIn("Photos-enhanced-", page)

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
