import json
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from photospruce.diagnostics import Regions, grid_step, measure, native_boxes, overview
from photospruce.quality import enhance
from photospruce.restoration import deblock, plan_for, regional_map


def ramp():
    return Image.fromarray(np.tile(np.linspace(0, 255, 384, dtype=np.uint8), (256, 1))).convert(
        "RGB"
    )


class QualityTests(unittest.TestCase):
    def test_black_level_is_independent_of_detected_faces(self):
        im = ramp()
        small = overview(im)
        boxes = Regions(*native_boxes(small[:, :, 0], im.size), [])
        global_stats = measure(im, small, boxes)
        boxes.faces = [(272, 36, 80, 96)]
        with_face = measure(im, small, boxes)
        self.assertEqual(global_stats.black, with_face.black)
        self.assertGreater(with_face.face_light, 190)
        delta = regional_map(small, boxes, with_face, plan_for(with_face, "conservative", "auto"))
        self.assertLess(delta[84, 312, 0], -8)
        self.assertEqual(delta[84, 312, 1], 1)

    def test_clean_gradient_and_small_inputs(self):
        for im in (ramp(), Image.new("RGB", (1, 1)), Image.new("L", (12, 21), 80)):
            result, report, _ = enhance(im, None, "conservative", "auto")
            self.assertEqual(report["method"], "original")
            self.assertEqual(im.tobytes(), result.tobytes())
            json.dumps(report)

    def test_dehaze_and_monochrome(self):
        im = ramp().point([round(70 + i * 0.56) for i in range(256)] * 3)
        off = enhance(im, None, "aggressive", "off")[1]
        result, on, _ = enhance(im, None, "aggressive", "auto")
        self.assertEqual(off["quality"]["plan"]["haze"], 0)
        self.assertGreater(on["quality"]["plan"]["haze"], 0)
        self.assertLess(on["quality"]["after"]["black"], off["quality"]["after"]["black"])
        self.assertEqual(on["quality"]["plan"]["vibrance"], 0)
        self.assertTrue(np.array_equal(np.asarray(result)[:, :, 0], np.asarray(result)[:, :, 2]))

    def test_block_reduction_preserves_large_edges(self):
        plane = np.indices((128, 192))[1]
        im = (100 + 6 * ((plane // 8) % 2) + 100 * (plane >= 96)).astype(np.uint8)
        result = deblock(np.repeat(im[:, :, None], 3, axis=2), 1)[:, :, 0]
        self.assertLess(grid_step(result), grid_step(im))
        self.assertTrue(np.array_equal(im[:, 95:97], result[:, 95:97]))

    def test_coarse_grain_and_cpu_fallback(self):
        grain = np.random.default_rng(22).normal(125, 11, (80, 120)).astype(np.uint8)
        im = Image.fromarray(cv2.resize(grain, (480, 320), interpolation=cv2.INTER_CUBIC)).convert(
            "RGB"
        )

        def missing(_):
            raise RuntimeError("offline")

        target, report, sheet = enhance(im, missing, "conservative", "auto")
        self.assertIn("scunet", report["errors"])
        self.assertIsNotNone(sheet)
        self.assertEqual(im.size, target.size)
        self.assertGreater(
            report["quality"]["before"]["coarse"], report["quality"]["before"]["fine"]
        )
        self.assertLess(report["quality"]["after"]["coarse"], report["quality"]["before"]["coarse"])

    def test_neural_guide_keeps_native_dimensions(self):
        a = np.random.default_rng(8).normal(134, 16, (310, 1600)).clip(0, 255).astype(np.uint8)
        im = Image.fromarray(a).convert("RGB")

        def denoise(proxy):
            self.assertEqual(max(proxy.size), 1280)
            return Image.fromarray(cv2.GaussianBlur(np.asarray(proxy), (5, 5), 1))

        target, r, _ = enhance(im, denoise, "aggressive", "auto")
        self.assertEqual(r["quality"]["model"], "scunet")
        self.assertEqual(target.size, im.size)
        self.assertEqual(im.convert("L").tobytes(), a.tobytes())

    def test_guard_reduces_strength_then_rechecks(self):
        im = ramp().point([round(70 + i * 0.56) for i in range(256)] * 3)
        with patch("photospruce.quality.unsafe", side_effect=["lost facial contrast", None]):
            _, report, sheet = enhance(im, None, "conservative", "auto")
        self.assertEqual(report["quality"]["mix"], 0.5)
        self.assertIsNotNone(sheet)

    def test_screen_requires_two_consistent_non_jpeg_frequencies(self):
        from photospruce.diagnostics import screen_periods
        from photospruce.restoration import descreen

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

    def test_consistent_magenta_cast(self):
        from photospruce.colour import estimate

        light = np.tile(np.linspace(24, 210, 360), (256, 1))
        im = Image.fromarray(
            np.stack([light + 28, light - 12, light + 34], axis=-1).astype(np.uint8)
        )
        target, report, _ = enhance(im, None, "conservative", "auto")
        self.assertIsNotNone(report["quality"]["balance_shifts"])
        self.assertGreater(estimate(im).improvement(target), 4)
