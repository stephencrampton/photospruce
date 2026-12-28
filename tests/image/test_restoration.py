import unittest

import numpy as np
from PIL import Image

from photospruce.eval.diagnostics import grid_step
from photospruce.image.restoration import deblock


class RestorationTests(unittest.TestCase):
    def test_block_reduction_preserves_large_edges(self):
        plane = np.indices((128, 192))[1]
        im = (100 + 6 * ((plane // 8) % 2) + 100 * (plane >= 96)).astype(np.uint8)
        result = deblock(np.repeat(im[:, :, None], 3, axis=2), 1)[:, :, 0]
        self.assertLess(grid_step(result), grid_step(im))
        self.assertTrue(np.array_equal(im[:, 95:97], result[:, 95:97]))

    def test_screen_requires_two_consistent_non_jpeg_frequencies(self):
        from photospruce.eval.diagnostics import screen_periods
        from photospruce.image.restoration import descreen

        boxes = [(x, 0, x + 192, 192) for x in (0, 192, 384, 576)]
        j, i = np.ogrid[:192, :768]

        def sample(ky, kx):
            v = 122 + 15 * np.cos(i * 2 * np.pi * kx / 192) + 14 * np.sin(j * 2 * np.pi * ky / 192)
            return Image.fromarray(v.astype(np.uint8)).convert("RGB")

        self.assertIsNone(screen_periods(sample(0, 17), boxes))
        self.assertIsNone(screen_periods(sample(20, 24), boxes))
        a = sample(20, 17)
        rates = screen_periods(a, boxes)
        self.assertEqual(rates, (17 / 192, 20 / 192))
        pixels = np.asarray(a, np.float32)
        out = descreen(pixels, rates, 0.9)
        self.assertLess(out.std(), 0.3 * pixels.std())
        self.assertAlmostEqual(out.mean(), pixels.mean(), delta=0.3)
        self.assertTrue(np.allclose(descreen(pixels * 0 + 100, rates, 0.95), 100, atol=0.02))
