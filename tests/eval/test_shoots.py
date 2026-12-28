import io
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from photospruce.eval.selection import select
from photospruce.eval.shoots import RECHECK, capture
from tests.support import gradient


def frame(second=0, camera="Example", date=None, software="", width=512, light=0.35):
    image = Image.fromarray(
        np.tile(np.linspace(0, 255 * light, width, dtype="uint8"), (384, 1))
    ).convert("RGB")
    tags = image.getexif()
    tags[271] = "Camera Co"
    tags[272] = camera
    tags[305] = software
    tags[34665] = {36867: date or f"2023:02:11 10:00:{second:02d}"}
    stream = io.BytesIO()
    image.save(stream, "PNG", exif=tags)
    stream.seek(0)
    with Image.open(stream) as decoded:
        return decoded.copy()


class ShootTests(unittest.TestCase):
    def setUp(self):
        self.groups = {}

    def evaluate(self, image, kind="JPEG"):
        return select(image, None, self.groups, None, kind)[1]

    def train(self):
        for i in range(2):
            self.assertFalse(self.evaluate(frame(i))["grouping"]["shortcut"])

    def test_agreement_before_shortcut_and_periodic_refresh(self):
        self.train()
        for i in range(RECHECK):
            result = self.evaluate(frame(i + 2))
            self.assertEqual(result["grouping"]["evidence"], "capture+visual")
            self.assertTrue(result["grouping"]["shortcut"])
            self.assertEqual(result["grouping"]["saved_trials"], 2)
            self.assertEqual(result["method"], "low-light")
        self.assertFalse(self.evaluate(frame(22))["grouping"]["shortcut"])

    def test_metadata_cannot_override_scene(self):
        self.train()
        for image, kind in [
            (frame(camera="Other"), "JPEG"),
            (frame(width=620), "JPEG"),
            (frame(date="2023:02:11 11:00:00"), "JPEG"),
            (frame(), "PNG"),
            (frame(light=0.86), "JPEG"),
        ]:
            self.assertIsNone(self.evaluate(image, kind)["prior"])

    def test_exports_and_bad_dates_disable_reuse(self):
        for im in [
            frame(software="VueScan"),
            frame(camera="Scanner 200"),
            frame(date="invalid"),
            frame(date="2099:01:01 00:00:00"),
            frame(software="Photoshop"),
        ]:
            self.assertEqual(capture(im), (None, None))
            self.assertIsNone(self.evaluate(im)["prior"])
        images = [frame(i, software="Photoshop") for i in range(4)]
        results = [self.evaluate(im)["grouping"] for im in images]
        self.assertEqual([r["shortcut"] for r in results], [False] * 4)
        self.assertIsNone(results[-1]["evidence"])

    def test_preview_drift_reopens_all_candidates(self):
        self.train()
        with patch("photospruce.eval.selection.gain", side_effect=[0.1, 4, 2, 4]):
            result = self.evaluate(frame(2))
        self.assertEqual(result["method"], "natural")
        self.assertEqual(result["grouping"]["saved_trials"], 0)
        self.assertFalse(self.evaluate(frame(3))["grouping"]["shortcut"])

    def test_independent_and_manual_do_not_train(self):
        self.train()
        report = select(frame(), None, None)[1]
        self.assertIsNone(report["prior"])
        self.assertEqual(report["grouping"]["saved_trials"], 0)
        self.assertEqual(
            select(frame(), None, self.groups, "original", "JPEG")[1]["method"], "original"
        )
        self.assertEqual(self.evaluate(frame())["grouping"]["confirmations"], 2)

    def test_clean_photos_still_get_independent_comparisons(self):
        for i in range(4):
            result = self.evaluate(frame(i, light=1))
            self.assertEqual(result["method"], "original")
            self.assertGreater(len(result["scores"]), 1)
            self.assertEqual(result["grouping"]["saved_trials"], 0)
        self.assertFalse(self.groups)

    def test_scans_with_similar_crops_do_not_share_choices(self):
        for width in (240, 242, 237, 244):
            photo = gradient((26, -20, 29), width)
            result = self.evaluate(photo)
            self.assertIn("balance", result["scores"])
            self.assertIsNone(result["prior"])
            self.assertFalse(result["grouping"]["shortcut"])
        self.assertFalse(self.groups)
