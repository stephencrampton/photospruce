"""Exercise the portable preset policy independently of any platform UI."""

import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from photospruce.image.restoration import Lighting
from photospruce.orchestration.automatic import app_edit, inspect_photo
from photospruce.orchestration.scene import Scene, classify, describe, resolve
from tests.support import bright_face, ramp


class SceneTests(unittest.TestCase):
    def test_portrait_and_distant_faces_reuse_existing_detections(self):
        with patch("photospruce.orchestration.scene.has_person") as body:
            portrait = inspect_photo(bright_face(), "adaptive")
            self.assertEqual(portrait.scene.subject, "Portrait")
            self.assertEqual(portrait.correction, "conservative")
            with patch("photospruce.faces.detect", return_value=[(20, 30, 28, 32)]) as detect:
                people = inspect_photo(ramp(), "adaptive")
                detect.assert_called_once()
            self.assertEqual(people.scene.subject, "People in scene")
            self.assertEqual(people.correction, "aggressive")
            self.assertEqual(people.plan.lighting.shadows, 10)
            body.assert_not_called()

    def test_body_fallback_and_small_inputs(self):
        with patch("photospruce.orchestration.scene.has_person", return_value=True):
            self.assertEqual(
                classify(np.full((120, 80), 135, np.uint8), []).subject, "People in scene"
            )
        for size in ((1, 1), (16, 4000), (63, 128), (64, 128)):
            self.assertEqual(describe(Image.new("RGB", size, "gray")).subject, "Scene")

    def test_light_and_texture(self):
        gray = np.full((128, 128), 95, np.uint8)
        gray[:, :20] = 30
        gray[:, -20:] = 230
        with patch("photospruce.orchestration.scene.has_person", return_value=False):
            self.assertEqual(classify(gray, []).light, "Backlit")
            for tone, name in [(42, "Low light"), (120, "Low contrast"), (202, "Bright")]:
                gray.fill(tone)
                self.assertEqual(classify(gray, []).light, name)
            gray[:, ::2] = 70
            scene = classify(gray, [])
            self.assertTrue(scene.detailed)
            self.assertEqual(resolve("adaptive", scene, Lighting())[0], "detail")

    def test_preset_offsets_and_overrides(self):
        scene = Scene("People in scene", "Backlit", False)
        self.assertEqual(
            resolve("adaptive", scene, Lighting(-15, 80, -95)),
            ("aggressive", Lighting(-15, 100, -100)),
        )
        self.assertEqual(
            resolve("backlit", None, Lighting()), ("conservative", Lighting(0, 60, -35))
        )
        self.assertEqual(resolve("low-light", None, Lighting()), ("conservative", Lighting(35, 30)))
        with patch("photospruce.orchestration.automatic.classify") as classify_scene:
            inspect_photo(ramp(), "conservative")
            classify_scene.assert_not_called()

    def test_adaptive_export_matches_resolved_settings(self):
        photo = bright_face()
        lighting = Lighting(20, 15, -5)
        selected, levels = resolve("adaptive", describe(photo), lighting)
        automatic, report = app_edit(photo, "adaptive", lighting=lighting)
        explicit, expected = app_edit(photo, selected, lighting=levels)
        self.assertEqual(report["scene"], describe(photo).summary)
        self.assertEqual(report["quality"], expected["quality"])
        self.assertEqual(report["reasons"], expected["reasons"])
        self.assertEqual(automatic.tobytes(), explicit.tobytes())
