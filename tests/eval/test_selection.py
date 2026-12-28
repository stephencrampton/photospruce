import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from photospruce.eval.features import features, samples
from photospruce.eval.selection import select
from tests.support import gradient, ramp


class RankingTests(unittest.TestCase):
    def test_landscape_is_manual_only(self):
        photo = ramp(0.65, 50)
        auto = select(photo, None, {})[1]
        self.assertNotIn("landscape", auto["scores"])
        forced = select(photo, None, {}, "landscape")[1]
        self.assertEqual(forced["method"], "landscape")

    def test_clean_and_dark(self):
        prior = {}
        _, clean, _ = select(ramp(), None, prior)
        self.assertEqual(clean["method"], "original")
        dark = ramp(0.35)
        result, report, _ = select(dark, None, prior)
        self.assertEqual(report["method"], "low-light")
        self.assertGreater(report["score"], 0)
        self.assertGreater(features(samples(result)).light, features(samples(dark)).light)
        self.assertIsNone(select(dark, None, prior)[1]["prior"])

    def test_levels_improves_flat_contrast(self):
        _, r, _ = select(ramp(0.42, 75), None, {})
        self.assertEqual(r["method"], "levels")
        self.assertGreater(r["after"]["spread"], r["features"]["spread"])
        self.assertLessEqual(r["after"]["clip"], r["features"]["clip"])

    def test_noise_and_worker_failure(self):
        x = np.random.default_rng(1).normal(128, 18, (640, 900)).astype("uint8")
        noisy = Image.fromarray(x).convert("RGB")
        self.assertGreater(features(samples(noisy)).noise, 12)

        def unavailable(image):
            raise RuntimeError("busy")

        _, r, sheet = select(noisy, unavailable, {})
        self.assertIn("scunet", r["errors"])
        self.assertEqual(r["confidence"], "low")
        self.assertIsNotNone(sheet)

    def test_close_score_for_invisible_change_is_not_a_review(self):
        with patch("photospruce.eval.selection.gain", return_value=-0.05):
            _, report, sheet = select(Image.new("RGB", (120, 80), (128, 128, 128)), None, {})
        self.assertIsNone(sheet)
        self.assertEqual(report["confidence_score"], 100)
        self.assertEqual(report["method"], "original")

    def test_weak_final_gain_still_prompts_review(self):
        with patch("photospruce.eval.selection.gain", side_effect=[1.8, 0.1, 0.2, 0.1]):
            _, report, sheet = select(gradient(), None, {})
        self.assertIsNotNone(sheet)
        self.assertEqual(report["confidence_score"], 0)
        self.assertEqual(report["method"], "original")
