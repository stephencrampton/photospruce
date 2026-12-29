"""Exercise the same command and JSON messages that the Mac wrapper consumes."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from photospruce.presentation import desktop

SAMPLE = Path(__file__).resolve().parents[2] / "docs/benchmarks/fixtures/faded-before.png"


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.album = self.root / "Family Photos"
        self.album.mkdir()
        self.photo = self.album / "Café #1.png"
        self.photo.write_bytes(SAMPLE.read_bytes())

    def command(self, source, *args, status=0):
        stdout = io.StringIO()
        with (
            patch.object(sys, "argv", ["desktop", str(source), *map(str, args)]),
            redirect_stdout(stdout),
        ):
            self.assertEqual(desktop.main(), status, stdout.getvalue())
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_listing_is_read_only_and_skips_generated_photos(self):
        (self.album / "older_enhanced.png").touch()
        (self.album / "older_enhanced.HEIC.jpg").touch()
        (self.album / ".hidden.png").touch()
        self.assertEqual(self.command(self.album), [{"photos": [str(self.photo)]}])
        self.assertEqual(list(self.root.iterdir()), [self.album])

    def test_aggressive_folder_applies_to_every_level(self):
        nested = self.album / "Travel" / "2020" / self.photo.name
        nested.parent.mkdir(parents=True)
        nested.write_bytes(self.photo.read_bytes())
        _, conservative, _ = self.command(
            self.album, "--output-parent", self.root, "--correction", "conservative"
        )
        listing, first, second = self.command(
            self.album, "--output-parent", self.root, "--correction", "aggressive"
        )
        self.assertEqual(listing["photos"], [str(self.photo), str(nested)])
        output = Path(first["result"])
        self.assertEqual(Path(second["result"]), output.parent / nested.relative_to(self.album))
        with (
            Image.open(conservative["result"]) as gentle,
            Image.open(output) as strong,
            Image.open(second["result"]) as deep,
        ):
            self.assertNotEqual(gentle.tobytes(), strong.tobytes())
            self.assertEqual(strong.tobytes(), deep.tobytes())
        self.assertEqual(nested.read_bytes(), SAMPLE.read_bytes())

    def test_top_level_only_matches_listing_and_skips_nested_output(self):
        nested = self.album / "Travel" / "scan.png"
        nested.parent.mkdir()
        nested.write_bytes(self.photo.read_bytes())
        listing = self.command(self.album, "--no-subfolders")
        self.assertEqual(listing, [{"photos": [str(self.photo)]}])
        manifest, event = self.command(self.album, "--no-subfolders", "--output-parent", self.root)
        self.assertEqual(manifest, listing[0])
        self.assertFalse((Path(event["result"]).parent / "Travel").exists())
        self.photo.unlink()
        self.assertEqual(self.command(self.album, "--no-subfolders"), [{"photos": []}])
        self.assertEqual(self.command(self.album), [{"photos": [str(nested)]}])

    def test_folder_preserves_structure_continues_after_errors_and_avoids_collisions(self):
        (self.album / "0 broken.jpg").write_bytes(b"invalid")
        nested = self.album / "Travel"
        nested.mkdir()
        copy = nested / self.photo.name
        self.photo.rename(copy)
        (self.root / "Family Photos - Enhanced").mkdir()
        with patch("photospruce.orchestration.resources.subprocess.check_output") as probe:
            listing, failure, success = self.command(self.album, "--output-parent", self.root)
        probe.assert_not_called()
        self.assertEqual(listing["photos"][1], str(copy))
        self.assertEqual(failure["index"], 0)
        self.assertIn("error", failure)
        self.assertEqual(success["index"], 1)
        self.assertFalse(success["unchanged"])
        output = self.root / "Family Photos - Enhanced 2" / "Travel" / copy.name
        self.assertEqual(success["result"], str(output))
        self.assertNotEqual(output.read_bytes(), copy.read_bytes())
        self.assertEqual(copy.read_bytes(), SAMPLE.read_bytes())
        self.assertEqual(len(self.command(self.root)[0]["photos"]), 2)

    def test_single_preserves_alpha_and_previous_output(self):
        existing = self.root / "Café #1_enhanced.png"
        existing.write_bytes(b"previous")
        with Image.open(self.photo) as image:
            rgba = image.convert("RGBA")
        rgba.putalpha(110)
        rgba.save(self.photo)
        _, event = self.command(
            self.photo, "--output-parent", self.root, "--correction", "aggressive"
        )
        self.assertEqual(existing.read_bytes(), b"previous")
        self.assertEqual(event["result"], str(self.root / "Café #1 2_enhanced.png"))
        with Image.open(event["result"]) as result:
            self.assertEqual(result.getchannel("A").getextrema(), (110, 110))

    def test_retained_original_is_byte_identical(self):
        Image.new("RGB", (64, 64), "gray").save(self.photo)
        _, event = self.command(self.photo, "--output-parent", self.root)
        self.assertTrue(event["unchanged"])
        self.assertEqual(Path(event["result"]).read_bytes(), self.photo.read_bytes())

    def test_unsafe_destination_and_managed_library_are_rejected(self):
        events = self.command(self.album, "--output-parent", self.album, status=1)
        self.assertIn("separate trees", events[-1]["error"])
        self.assertEqual(list(self.album.iterdir()), [self.photo])
        library = self.album.rename(self.root / "Photos.photoslibrary")
        events = self.command(library / self.photo.name, status=1)
        self.assertIn("managed libraries", events[-1]["error"])

    def test_empty_folder_reports_a_useful_error(self):
        self.photo.unlink()
        self.assertIn("No supported photos", self.command(self.album, status=1)[0]["error"])

    def test_default_is_aggressive_and_folder_2x_exports_even_flat_images(self):
        _, default = self.command(self.album, "--output-parent", self.root)
        _, explicit = self.command(
            self.album, "--output-parent", self.root, "--correction", "aggressive"
        )
        self.assertEqual(
            Path(default["result"]).read_bytes(), Path(explicit["result"]).read_bytes()
        )
        Image.new("RGB", (12, 18), "gray").save(self.photo)
        _, event = self.command(self.album, "--output-parent", self.root, "--upscale")
        self.assertFalse(event["unchanged"])
        self.assertTrue(event["upscale_backend"])
        with Image.open(event["result"]) as result:
            self.assertEqual(result.size, (24, 36))
