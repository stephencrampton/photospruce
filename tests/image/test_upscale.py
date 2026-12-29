"""Regression checks for the on-device 2× model and accelerated finishing."""

import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from photospruce.image import accelerate
from photospruce.image.restoration import Plan, finish_tile
from photospruce.image.upscale import predict, upscale
from tests.support import cli, photo_file


class UpscaleTests(unittest.TestCase):
    def test_detail_beats_bicubic_across_tile_boundaries(self):
        high = np.full((664, 730), 58, np.float32)
        for x in range(-64, 800, 37):
            cv2.line(high, (x, 0), (x - 123, 664), 196, 10)
        high = cv2.GaussianBlur(high, (5, 5), 0.75)
        small = cv2.resize(high, (365, 332), interpolation=cv2.INTER_AREA).round()
        base = cv2.resize(small, (730, 664), interpolation=cv2.INTER_CUBIC)
        output = upscale(Image.fromarray(small.astype("uint8")))
        self.assertEqual(output.size, (730, 664))
        actual = np.asarray(output, float)
        np.testing.assert_array_equal(actual[:, :, 0], actual[:, :, 2])
        for region in (np.s_[:, :], np.s_[:, 636:644], np.s_[636:644, :]):
            mse = np.mean((high[region] - actual[:, :, 0][region]) ** 2)
            self.assertLess(mse, np.mean((high[region] - base[region]) ** 2))

    def test_small_flat_and_large_inputs(self):
        for size in [(1, 1), (1, 17), (333, 1)]:
            original = Image.new("RGB", size, (12, 29, 130))
            self.assertEqual(upscale(original).getextrema(), original.getextrema())
        with self.assertRaisesRegex(ValueError, "13 MP"):
            upscale(Image.new("L", (4000, 3300)), mobile=True)

    def test_cpu_fallback_matches_active_backend(self):
        rng = np.random.default_rng(13)
        rgb = rng.uniform(0, 255, (85, 83, 3)).astype("f")
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        residual, backend = predict(gray)
        with (
            patch.object(accelerate, "dispatch", return_value=False),
            patch.object(accelerate, "torch_device", return_value=None),
        ):
            cpu, fallback = predict(gray)
        self.assertEqual(fallback, "cpu")
        self.assertIn(backend, ("metal", "cuda", "xpu", "cpu"))
        np.testing.assert_allclose(cpu, residual, atol=0.05)
        args = [
            rgb,
            rng.random(gray.shape, dtype="f"),
            rng.random((*gray.shape, 2), dtype="f"),
            np.arange(256, dtype="f"),
            rng.random((256, 3), dtype="f") * np.array([24, 6, -80], dtype="f"),
            Plan(1, 0.3, 0.25, 0.44, 0.7, 0.34, False),
        ]
        actual = accelerate.finish(*args)
        if backend != "cpu":
            self.assertIsNotNone(actual)
            np.testing.assert_allclose(actual, finish_tile(*args), atol=1)

    def test_cli_preserves_alpha_and_source(self):
        root, path, image = photo_file(self)
        image.putalpha(87)
        image.save(path)
        original = path.read_bytes()
        dest = root / "result.png"
        code, output = cli(path, "--preset", "pop", "--upscale", "--output", dest)
        self.assertEqual(code, 0, output)
        with Image.open(dest) as result:
            self.assertEqual(result.size, (320, 192))
            self.assertEqual(result.getchannel("A").getextrema(), (87, 87))
        self.assertEqual(path.read_bytes(), original)
