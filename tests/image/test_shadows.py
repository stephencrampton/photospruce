"""Dark subjects in frames with bright highlights."""

import unittest
from dataclasses import replace

import numpy as np

from photospruce.eval.diagnostics import Diagnostics
from photospruce.image.restoration import clean_tile, plan_for, tone_curve
from photospruce.orchestration.automatic import needs_work


class ShadowTests(unittest.TestCase):
    def setUp(self):
        self.dark = Diagnostics(
            black=12,
            median=65,
            white=245,
            fine=1.5,
            medium=2.2,
            coarse=2,
            color_noise=0.9,
            block=0.1,
            detail=18,
            softness=0.2,
            color=15,
            clip=0,
            face_light=None,
            face_span=None,
        )

    def test_curve_preserves_highlights_black_and_tone_order(self):
        lifts = []
        for mode in ("conservative", "aggressive"):
            plan = plan_for(self.dark, mode, "auto")
            curve = tone_curve(self.dark, plan)
            baseline = tone_curve(self.dark, replace(plan, shadow_lift=0))
            self.assertEqual(curve[0], 0)
            np.testing.assert_array_equal(curve[baseline >= 192], baseline[baseline >= 192])
            self.assertTrue(np.all(np.diff(curve) >= 0))
            self.assertGreater(curve[64], baseline[64])
            lifts.append(plan.shadow_lift)
        self.assertLess(lifts[0], lifts[1])

    def test_only_dark_scenes_with_highlights_and_measurable_shadows(self):
        for change in (dict(median=130), dict(white=170), dict(black=60), dict(coarse=20)):
            plan = plan_for(replace(self.dark, **change), "aggressive", "auto")
            self.assertEqual(plan.shadow_lift, 0)
        clean = replace(self.dark, fine=0.1, medium=0.1, coarse=0.1)
        self.assertTrue(needs_work(clean, plan_for(clean, "conservative", "auto")))

    def test_flat_shadows_smooth_without_softening_highlights_or_neural_guide(self):
        rng = np.random.default_rng(8)
        frame = rng.normal(64, 4, (127, 203, 3))
        frame[:, 101:] += 132
        frame = frame.astype(np.uint8)
        plan = plan_for(self.dark, "aggressive", "auto")
        baseline = replace(plan, shadow_lift=0)
        cleaned, _ = clean_tile(frame, None, self.dark, plan)
        previous, _ = clean_tile(frame, None, self.dark, baseline)
        self.assertLess(cleaned[:, :70].std(), previous[:, :70].std() * 0.75)
        np.testing.assert_array_equal(cleaned[:, 130:], previous[:, 130:])
        np.testing.assert_array_equal(
            clean_tile(frame, frame, self.dark, plan)[0],
            clean_tile(frame, frame, self.dark, baseline)[0],
        )
