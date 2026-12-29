"""Check face recovery with controlled structure, including one bad face in a group."""

import json
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from photospruce.eval.diagnostics import Regions, measure, overview
from photospruce.eval.quality import validate_candidate
from photospruce.faces import detect
from photospruce.faces.detail import FACE_RISK, MIN_COMPATIBILITY, compatibility, detail_map
from photospruce.history import measurements
from photospruce.image.upscale import upscale
from photospruce.lab import Method, compare
from photospruce.orchestration.automatic import enhance
from tests.support import bright_face

BOX = (0, 0, 96, 96)


def portrait():
    tone = np.full((96, 96), 145, np.uint8)
    for x in (30, 66):
        cv2.ellipse(tone, (x, 36), (9, 4), 0, 0, 360, 76, -1)
    cv2.line(tone, (48, 45), (46, 55), 95, 3)
    cv2.ellipse(tone, (48, 66), (14, 6), 0, 10, 170, 73, 3)
    return cv2.GaussianBlur(tone, (5, 5), 1.1)


def image(tone):
    return Image.fromarray(tone).convert("RGB")


class FaceTests(unittest.TestCase):
    def test_compatible_exposure_and_incompatible_structure_and_colour(self):
        a = portrait()
        original = image(a)
        shifted = a.copy()
        shifted[23:50, 12:45] = np.roll(shifted[23:50, 12:45], 10, axis=0)
        recolored = np.stack((a + 70, a, a), axis=-1)
        self.assertEqual(compatibility(original, original, [BOX], original.size), 1)
        self.assertGreater(compatibility(original, image(a + 50), [BOX], original.size), 0.99)
        for changed in (image(shifted), image(255 - a), Image.fromarray(recolored), image(a // 4)):
            self.assertLess(
                compatibility(original, changed, [BOX], original.size), MIN_COMPATIBILITY
            )
        self.assertIsNone(compatibility(original, original, [], original.size))

    def test_single_changed_face_blocks_group_even_when_forced(self):
        a = portrait()
        source = image(np.hstack([a, a, a]))
        changed = image(np.hstack([a, a, np.roll(a, 12, axis=0)]))
        boxes = [(i * 96, 0, 96, 96) for i in range(3)]
        regions = Regions([(0, 0, 96, 96)], [(0, 0, 96, 96)], boxes)
        before = measure(source, overview(source), regions)
        for forced in (None, "quality-aggressive"):
            _, last, mix, _, reasons = validate_candidate(
                source, changed, before, regions, None, forced, offer_weak=True
            )
            self.assertEqual(mix, 0)
            self.assertLess(last.face_compatibility, MIN_COMPATIBILITY)
            self.assertIn(FACE_RISK, reasons)

    def test_partial_clipping_uses_surviving_channel_only_inside_face(self):
        rgb = np.full((120, 120, 3), 255, np.uint8)
        rgb[12:108, 12:108, 2] = portrait() + 95
        delta, count = detail_map(rgb, [(12, 12, 96, 96)], (900, 900), 0)
        self.assertEqual(count, 1)
        self.assertLess(delta[36 + 12, 30 + 12], -1)
        self.assertEqual(np.count_nonzero(delta[:12]), 0)
        self.assertTrue(np.isfinite(delta).all())
        self.assertLessEqual(abs(delta).max(), 14)

    def test_white_has_no_evidence_and_invented_marks_fail(self):
        white = np.full((96, 96, 3), 255, np.uint8)
        blank = Image.fromarray(white)
        delta, count = detail_map(white, [BOX], blank.size, 0)
        self.assertEqual(count, 0)
        self.assertFalse(delta.any())
        self.assertIsNone(compatibility(blank, blank, [BOX], blank.size))
        self.assertEqual(compatibility(blank, image(portrait()), [BOX], blank.size), 0)

    def test_low_resolution_and_bright_faces_receive_extra_detail(self):
        a = portrait()
        for rgb, native in [
            (np.asarray(image(a)), (96, 96)),
            (np.asarray(image(a + 92)), (800, 800)),
        ]:
            delta, count = detail_map(rgb, [BOX], native, 0)
            self.assertEqual(count, 1)
            self.assertLess(delta[36, 30], 0)
        self.assertEqual(detail_map(np.asarray(image(a)), [BOX], (800, 800), 0)[1], 0)

    def test_restoration_metrics_and_lab_veto(self):
        source = image(portrait())
        wrong = Method("move", lambda im, _: image(np.roll(portrait(), 12, axis=0)))
        with patch("photospruce.faces.detect", return_value=[BOX]):
            _, report, _ = enhance(source, None, "aggressive", "auto")
            _, gentle, _ = enhance(source, None, "conservative", "auto")
            lab = compare(source, correction="aggressive", methods=[wrong])
        quality = report["quality"]
        self.assertEqual(quality["face_detail_attempts"], 1)
        self.assertNotIn("face_detail_attempts", gentle["quality"])
        self.assertGreaterEqual(quality["after"]["face_compatibility"], MIN_COMPATIBILITY)
        self.assertGreater(quality["after"]["face_detail"], quality["before"]["face_detail"])
        self.assertIn("face_compatibility", measurements([report]))
        self.assertFalse(lab.trials["move"].eligible)
        self.assertLess(lab.trials["move"].diagnostics["face_compatibility"], MIN_COMPATIBILITY)
        json.dumps(report, allow_nan=False)

    def test_upscale_compares_to_original_and_discards_incompatible_features(self):
        source = image(portrait())
        moved = image(np.roll(portrait(), 12, axis=1))
        report = {"quality": {}, "reasons": []}
        with patch("photospruce.faces.detect", return_value=[BOX]):
            out = upscale(moved, original=source, report=report)
            good = upscale(source)
        self.assertEqual(out.info["upscale_backend"], "bicubic")
        self.assertNotEqual(good.info["upscale_backend"], "bicubic")
        self.assertEqual(out.size, (192, 192))
        self.assertEqual(out.tobytes(), source.resize(out.size, Image.Resampling.BICUBIC).tobytes())
        self.assertLess(report["quality"]["upscale_face_compatibility"], MIN_COMPATIBILITY)
        self.assertTrue(report["reasons"])

    def test_detection_retry_maps_back_to_original_coordinates(self):
        rgb = np.asarray(image(portrait()))
        with patch(
            "photospruce.faces.detection._detect", side_effect=[[], [(20, 24, 120, 140)]]
        ) as detector:
            self.assertEqual(detect(rgb), [(10, 12, 60, 70)])
        self.assertEqual(detector.call_args.args[0].shape, (192, 192, 3))

    def test_detect_and_restore_overexposed_fixture(self):
        source = bright_face()
        result, report, _ = enhance(source, None, "aggressive", "auto")
        quality = report["quality"]
        self.assertEqual(quality["face_detail_attempts"], 1)
        self.assertGreater(quality["after"]["face_detail"], quality["before"]["face_detail"])
        self.assertGreaterEqual(report["face_compatibility"], MIN_COMPATIBILITY)
        scaled = upscale(result, original=source, report=report)
        self.assertNotEqual(scaled.info["upscale_backend"], "bicubic")
        self.assertGreaterEqual(quality["upscale_face_compatibility"], MIN_COMPATIBILITY)

    def test_half_strength_rescue_is_rescored_and_flagged(self):
        from photospruce.eval.quality import review_signals

        source = image(portrait())
        candidate = image(np.roll(portrait(), 2, axis=0))
        regions = Regions([BOX], [BOX], [BOX])
        before = measure(source, overview(source), regions)
        result, after, mix, _, reasons = validate_candidate(
            source, candidate, before, regions, None, None, offer_weak=True
        )
        self.assertEqual(mix, 0.5)
        self.assertEqual(result.tobytes(), Image.blend(source, candidate, 0.5).tobytes())
        self.assertEqual(
            after.face_compatibility, compatibility(source, result, [BOX], source.size)
        )
        self.assertIn(FACE_RISK, reasons)
        self.assertIn("check facial detail", review_signals(before, after, False))
