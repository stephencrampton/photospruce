import unittest

import numpy as np
from PIL import Image

from photospruce.color.balance import estimate
from photospruce.eval.selection import select
from tests.support import gradient


class BalanceTests(unittest.TestCase):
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
