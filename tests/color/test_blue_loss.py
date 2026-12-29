"""Severe yellow scan stains, intentional warmth and face protection."""

import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from photospruce.color.cast import blue_loss_offsets
from photospruce.faces.detail import REVIEW_COMPATIBILITY
from photospruce.orchestration.automatic import enhance

PHOTO = Path(__file__).resolve().parents[2] / "docs/benchmarks/fixtures/birthday-cast.jpg"


def yellow(image):
    lab = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2LAB)
    return float(np.median(lab[..., 2])) - 128


class BlueLossTests(unittest.TestCase):
    def test_birthday_cast_and_face(self):
        with Image.open(PHOTO) as source:
            self.assertFalse(source.getexif())
            self.assertNotIn("photoshop", source.info)
            first = yellow(source)
            self.assertGreater(first, 30)
            previous = first
            for level in ("conservative", "aggressive"):
                with self.subTest(level=level):
                    result, report, _ = enhance(source, None, level, "auto", review_sheet=False)
                    quality = report["quality"]
                    self.assertEqual(quality["faces"], 1)
                    self.assertEqual(quality["mix"], 1)
                    self.assertGreaterEqual(report["face_compatibility"], REVIEW_COMPATIBILITY)
                    before, after = quality["before"], quality["after"]
                    self.assertGreater(quality["plan"]["shadow_lift"], 0)
                    self.assertGreaterEqual(after["median"], before["median"] - 10)
                    self.assertLessEqual(abs(after["face_light"] - before["face_light"]), 5)
                    self.assertLess(after["clip"], before["clip"])
                    for scale in ("fine", "medium", "coarse", "color_noise"):
                        self.assertLess(after[scale], before[scale] * 0.9, scale)
                    self.assertGreater(after["face_detail"], before["face_detail"])
                    current = yellow(result)
                    self.assertLess(current, previous)
                    self.assertGreaterEqual(current, 0)
                    previous = current
            self.assertLess(previous, first * 0.4)
            # The light table napkin should lose yellow without turning blue.
            paper = (685, 1000, 790, 1060)
            self.assertLess(abs(yellow(result.crop(paper))), 7)

    def test_requires_varied_shadows_and_moderately_tinted_highlights(self):
        rgb = np.full((100, 100, 3), (90, 62, 3), np.uint8)
        rgb[-5:] = (240, 225, 201)

        def estimate():
            light = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            return blue_loss_offsets(light, rgb.astype(np.float32) - light[..., None])

        self.assertIsNone(estimate())  # Uniform sepia.
        rgb[:40] = (66, 75, 4)
        offsets = estimate()
        self.assertIsNotNone(offsets)
        np.testing.assert_allclose(offsets @ [0.299, 0.587, 0.114], 0, atol=1e-4)
        np.testing.assert_array_equal(offsets[[0, -1]], 0)
        for highlights in ((245, 245, 245), (255, 240, 0), (160, 140, 90)):
            rgb[-5:] = highlights
            self.assertIsNone(estimate())
        rgb[-5:] = (240, 225, 201)
        rgb[:20] = (40, 80, 135)
        self.assertIsNone(estimate())  # A real blue object contradicts global loss.
