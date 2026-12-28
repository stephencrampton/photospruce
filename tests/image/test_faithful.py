import unittest

import numpy as np
from PIL import Image

from photospruce.enhancement import enhance_image


class FaithfulTests(unittest.TestCase):
    def test_faded_scan_retains_edge_detail_and_neutrality(self):
        scan = np.full((128, 128), 110, dtype=np.uint8)
        scan[:, 64:] = 145
        scan[:, 32] = 160
        photo = Image.fromarray(scan)
        result = np.asarray(enhance_image(photo, model="restore", strength=1))
        self.assertTrue(np.all(result[:, :, 0] == result[:, :, 2]))
        self.assertGreater(int(result[64, 32, 0]) - int(result[64, 30, 0]), 40)
        self.assertGreater(int(result[64, 65, 0]) - int(result[64, 62, 0]), 30)

    def test_dominant_colours_and_neutrals(self):
        for color in [(37, 100, 210), (170, 110, 65), (140, 140, 140)]:
            original = Image.new("RGB", (96, 96), color)
            for model in ("restore", "faithful", "portrait", "landscape"):
                after = enhance_image(original, model=model, strength=1)
                diff = np.array(after.getpixel((48, 48))) - color
                self.assertLessEqual(np.ptp(diff), 1)
                self.assertLessEqual(max(abs(diff)), 10)

    def test_noise_reduction_and_shadow_lift(self):
        sample = np.random.default_rng(42).normal(45, 10, (128, 128)).clip(0, 255).astype("uint8")
        photo = Image.fromarray(sample)
        result = np.asarray(enhance_image(photo, model="low-light", strength=1))
        self.assertLess(result.std(), sample.std())
        self.assertGreater(result.mean(), sample.mean())
        self.assertFalse(np.any((result == 0) | (result == 255)))
