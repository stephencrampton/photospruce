import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from photospruce.colour import estimate
from photospruce.selection import select


def gradient(offsets=(0, 0, 0), width=240, height=180):
    gray = np.linspace(50, 200, width, dtype=float)
    rgb = np.tile(gray[:, None] + offsets, (height, 1, 1))
    return Image.fromarray(np.clip(rgb, 0, 255).astype("uint8"))


class ScanQualityTests(unittest.TestCase):
    def test_cast_reduced_in_both_directions(self):
        for tint in [(26, -20, 29), (-21, 18, -20)]:
            with self.subTest(tint=tint):
                source = gradient(tint)
                original = source.tobytes()
                model = estimate(source)
                self.assertIsNotNone(model)
                result, report, _ = select(source, None, {})
                self.assertEqual(report["method"], "balance")
                self.assertGreater(model.improvement(result), 0)
                self.assertEqual(source.tobytes(), original)

    def test_neutral_sepia_and_monochrome_protected(self):
        for photo in (gradient(), gradient((15, 0, -20)), Image.new("RGB", (80, 80), "green")):
            self.assertIsNone(estimate(photo))

    def test_conflicting_tones_do_not_trigger_correction(self):
        rgb = np.asarray(gradient((30, -20, 20))).copy()
        rgb[:, 120:] = np.asarray(gradient((-25, 20, -24)))[:, 120:]
        self.assertIsNone(estimate(Image.fromarray(rgb)))

    def test_scan_crop_reuse_still_requires_agreement(self):
        groups = {}
        for i, w in enumerate((240, 242, 237, 244)):
            _, report, _ = select(gradient((26, -20, 29), w), None, groups, None, "JPEG")
            self.assertEqual(report["grouping"]["shortcut"], i == 3)
        for photo in [gradient((-21, 18, -20)), gradient((26, -20, 29), 310)]:
            self.assertIsNone(select(photo, None, groups, None, "JPEG")[1]["prior"])

    def test_close_score_for_invisible_change_is_not_a_review(self):
        with patch("photospruce.selection.gain", return_value=-0.05):
            _, report, sheet = select(Image.new("RGB", (120, 80), (128, 128, 128)), None, {})
        self.assertIsNone(sheet)
        self.assertEqual(report["confidence_score"], 100)
        self.assertEqual(report["method"], "original")

    def test_weak_final_gain_still_prompts_review(self):
        with patch("photospruce.selection.gain", side_effect=[1.8, 0.1, 0.2, 0.3, 0.1]):
            _, report, sheet = select(gradient(), None, {})
        self.assertIsNotNone(sheet)
        self.assertEqual(report["confidence_score"], 0)
        self.assertEqual(report["method"], "original")
