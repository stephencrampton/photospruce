import json
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image

from photospruce.eval.diagnostics import Regions, measure, native_boxes, overview
from photospruce.eval.quality import enhance
from photospruce.image.restoration import plan_for, regional_map


def ramp():
    return Image.fromarray(np.tile(np.linspace(0, 255, 384, dtype=np.uint8), (256, 1))).convert(
        "RGB"
    )


class QualityTests(unittest.TestCase):
    def test_blocking_without_grain_uses_only_the_local_filter(self):
        # A low-quality JPEG creates block boundaries in a smooth gradient.
        _, data = cv2.imencode(
            ".jpg", np.asarray(ramp().convert("L")), [cv2.IMWRITE_JPEG_QUALITY, 10]
        )
        image = Image.fromarray(cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)).convert("RGB")
        worker = Mock(side_effect=AssertionError("Unexpected neural guide"))
        _, report, _ = enhance(image, worker, "conservative", "auto")
        self.assertGreater(report["quality"]["before"]["block"], 1)
        self.assertGreater(report["quality"]["plan"]["deblock"], 0)
        self.assertIsNone(report["quality"]["model"])
        worker.assert_not_called()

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
        with patch("photospruce.eval.quality.unsafe", side_effect=["lost facial contrast", None]):
            _, report, sheet = enhance(im, None, "conservative", "auto")
        self.assertEqual(report["quality"]["mix"], 0.5)
        self.assertIsNotNone(sheet)

    def test_consistent_magenta_cast(self):
        from photospruce.color.balance import estimate

        light = np.tile(np.linspace(24, 210, 360), (256, 1))
        im = Image.fromarray(
            np.stack([light + 28, light - 12, light + 34], axis=-1).astype(np.uint8)
        )
        target, report, _ = enhance(im, None, "conservative", "auto")
        self.assertIsNotNone(report["quality"]["balance_shifts"])
        self.assertGreater(estimate(im).improvement(target), 4)

    def test_aggressive_offers_safe_low_scores_but_still_blocks_damage(self):
        image = ramp()
        with patch("photospruce.eval.quality.evidence", return_value=-0.01):
            edited, report, _ = enhance(image, None, "aggressive", "auto")
        self.assertEqual(report["method"], "quality-aggressive")
        self.assertIn("weak regional gain", report["reasons"])
        self.assertGreater(np.asarray(edited).std(), np.asarray(image).std())
        with patch("photospruce.eval.quality.unsafe", return_value="increased clipping"):
            kept, report, _ = enhance(image, None, "aggressive", "auto")
        self.assertEqual(report["method"], "original")
        self.assertIs(kept, image)
