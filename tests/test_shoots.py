import io
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from photospruce.selection import Features, original_safe, select
from photospruce.shoots import RECHECK, capture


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

    def test_exports_and_bad_dates_use_stricter_visual_matching(self):
        for im in [
            frame(software="VueScan"),
            frame(camera="Scanner 200"),
            frame(date="invalid"),
            frame(date="2099:01:01 00:00:00"),
            frame(software="Photoshop"),
        ]:
            self.assertEqual(capture(im), (None, None))
        images = [frame(i, software="Photoshop") for i in range(4)]
        results = [self.evaluate(im)["grouping"] for im in images]
        self.assertEqual([r["shortcut"] for r in results], [False, False, False, True])
        self.assertEqual(results[-1]["evidence"], "visual")

    def test_preview_drift_reopens_all_candidates(self):
        self.train()
        with patch("photospruce.selection.gain", side_effect=[0.1, 4, 2, 4]):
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

    def test_original_requires_two_full_comparisons_and_refresh(self):
        def clean():
            return frame(software="VueScan", light=1)

        # A small residual cast permits group reuse but requires confirmation.
        with (
            patch("photospruce.selection.features", return_value=Features(120, 210, 1, 1, 30, 0)),
            patch("photospruce.selection.gain", return_value=-1),
        ):
            for _ in range(2):
                self.assertFalse(self.evaluate(clean())["grouping"]["shortcut"])
            for _ in range(RECHECK):
                result = self.evaluate(clean())
                self.assertEqual(result["scores"], {"original": 0})
                self.assertEqual(result["grouping"]["saved_trials"], 2)
                self.assertIsNone(result["confidence_score"])
            self.assertFalse(self.evaluate(clean())["grouping"]["shortcut"])
            self.assertFalse(select(clean(), None, None)[1]["grouping"]["shortcut"])

    def test_new_deficit_reopens_comparison(self):
        clean = Features(120, 210, 1, 1, 30, 0)
        self.assertTrue(original_safe(clean, None))
        self.assertFalse(original_safe(clean, object()))
        for change in [dict(light=84), dict(spread=175), dict(cast=2), dict(noise=3)]:
            self.assertFalse(original_safe(Features(**(vars(clean) | change)), None))
        changed = Features(120, 210, 2, 1, 30, 0)
        with (
            patch("photospruce.selection.gain", return_value=-1),
            patch("photospruce.selection.features", return_value=clean) as extract,
        ):
            for _ in range(2):
                self.evaluate(frame(light=1))
            extract.return_value = changed
            result = self.evaluate(frame(light=1))
            self.assertEqual(result["prior"], "original")
            self.assertFalse(result["grouping"]["shortcut"])
            self.assertGreater(len(result["scores"]), 1)

    def test_zero_gain_skips_first_frame_without_learning(self):
        photo = frame(light=1)
        with patch("photospruce.selection.enhance_image", side_effect=AssertionError):
            target, result, review = select(photo, None, self.groups)
        self.assertEqual(target.tobytes(), photo.tobytes())
        self.assertTrue(result["individual_skip"])
        self.assertFalse(result["grouping"]["shortcut"])
        self.assertEqual(result["grouping"]["saved_trials"], 2)
        self.assertEqual(result["scores"], {"original": 0})
        self.assertIsNone(result["confidence_score"])
        self.assertIsNone(review)
        self.assertFalse(self.groups)
        independent = select(photo, None, None)[1]
        self.assertFalse(independent["individual_skip"])
        self.assertEqual(len(independent["scores"]), 3)
        manual = select(photo, None, self.groups, "natural")[1]
        self.assertEqual(manual["method"], "natural")
        self.assertFalse(manual["individual_skip"])

    def test_balance_reward_disables_individual_skip(self):
        from unittest.mock import Mock

        correction = Mock()
        correction.apply.side_effect = lambda image: image
        correction.improvement.return_value = 0
        correction.shifts = np.zeros(2)
        with patch("photospruce.selection.colour.estimate", return_value=correction):
            result = self.evaluate(frame(light=1))
        self.assertFalse(result["individual_skip"])
        self.assertIn("balance", result["scores"])
