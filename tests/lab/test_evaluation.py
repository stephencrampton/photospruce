import math
import sys
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image

from photospruce.lab import PSNR, SSIM, Metric, pyiqa_metric
from photospruce.lab.evaluation import PYIQA


class EvaluationTests(unittest.TestCase):
    def test_closed_forms(self):
        black = Image.new("RGB", (11, 11))
        red = Image.new("RGB", black.size, (255, 0, 0))
        self.assertEqual(PSNR(black, black), math.inf)
        self.assertAlmostEqual(PSNR(black, red), 10 * math.log10(3))
        self.assertAlmostEqual(SSIM(black, black), 1)
        self.assertAlmostEqual(SSIM(black, red), (2 + 0.0001 / 1.0001) / 3)

    def test_strip_boundaries_against_whole_frame(self):
        rng = np.random.default_rng(134)
        x, y = rng.integers(0, 256, (2, 289, 55, 3), dtype=np.uint8)
        a, b = Image.fromarray(x), Image.fromarray(y)
        x, y = x.astype(float), y.astype(float)
        self.assertAlmostEqual(PSNR(a, b), 10 * math.log10(255**2 / np.mean((x - y) ** 2)))
        kernel = cv2.getGaussianKernel(11, 1.5)

        def blur(z):
            return cv2.filter2D(z, -1, kernel @ kernel.T)[5:-5, 5:-5]

        u, v = blur(x), blur(y)
        top = (2 * u * v + 6.5025) * (2 * (blur(x * y) - u * v) + 58.5225)
        bottom = (u * u + v * v + 6.5025) * (blur(x * x) - u * u + blur(y * y) - v * v + 58.5225)
        self.assertAlmostEqual(SSIM(a, b), (top / bottom).mean(), places=10)

    def test_invalid_measurements(self):
        tiny = Image.new("L", (3, 1))
        for metric in (PSNR, SSIM, pyiqa_metric("lpips")):
            with self.assertRaises(ValueError):
                metric(tiny)
            with self.assertRaises(ValueError):
                metric(tiny, Image.new("L", (1, 1)))
        with self.assertRaises(ValueError):
            SSIM(tiny, tiny)
        with self.assertRaises(ValueError):
            Metric("bad", lambda *_: math.nan)(tiny)
        with self.assertRaises(ValueError):
            pyiqa_metric("unknown")

    def test_optional_models_are_lazy_reusable_and_receive_normalized_rgb(self):
        torch = Mock(inference_mode=nullcontext, from_numpy=lambda array: array)

        api = Mock()
        model = api.create_metric.return_value
        model.return_value = np.array([1.5])
        photo = Image.new("RGBA", (32, 24), (255, 0, 128, 255))
        with patch.dict(sys.modules, pyiqa=api, torch=torch):
            for name in PYIQA:
                api.reset_mock()
                metric = pyiqa_metric(name)
                api.create_metric.assert_not_called()
                self.assertEqual(metric.lower_better, name in ("niqe", "brisque", "lpips"))
                self.assertEqual(metric(photo, photo), 1.5)
                metric(photo, photo)
                api.create_metric.assert_called_once_with(name, device="cpu")
                args = model.call_args.args
                self.assertEqual(len(args), 2 if name == "lpips" else 1)
                self.assertEqual(tuple(args[0].shape), (1, 3, 24, 32))
                self.assertAlmostEqual(args[0][0, 2, 0, 0].item(), 128 / 255)
                self.assertEqual(args[0][0, 0, 0, 0].item(), 1)
