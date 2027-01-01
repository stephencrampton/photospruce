"""Portable training, serialization, and integration with the existing quality gates."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np

from photospruce.lab.preferences import Example, evaluate, fit, main
from photospruce.orchestration.automatic import app_edit, inspect_photo
from photospruce.orchestration.preferences import FEATURES, OUTPUTS, PreferenceModel
from photospruce.presentation.mobile import process
from tests.support import bright_face, cli, ramp


def synthetic(brightness):
    inputs = np.zeros(len(FEATURES))
    inputs[0] = brightness
    offsets = np.zeros(len(OUTPUTS))
    offsets[0] = 20 - 40 * brightness
    offsets[3] = -40 * brightness
    return Example(inputs, offsets)


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profile = self.root / "profile.json"

    def test_examples_record_numeric_features_without_pixels_or_metadata(self):
        image = bright_face()
        image.getexif()[271] = "Private camera"
        row = Example.capture(image, brightness=10, denoise=-25)
        self.assertEqual(row.inputs.shape, (12,))
        self.assertGreater(row.inputs[FEATURES.index("face_scale")], 0.3)
        self.assertEqual(Example.capture(ramp()).inputs[FEATURES.index("face_scale")], 0)
        saved = row.to_json()
        self.assertNotIn("Private camera", saved)
        loaded = Example.from_json(saved)
        np.testing.assert_array_equal(loaded.inputs, row.inputs)
        np.testing.assert_array_equal(loaded.offsets, row.offsets)
        with self.assertRaises(ValueError):
            Example.capture(image, unsupported=10)

    def test_held_out_predictions_beat_the_zero_offset_baseline(self):
        training = [synthetic(i / 10) for i in range(11)]
        testing = [synthetic(0.15), synthetic(0.85)]
        for kind in ("ridge", "knn"):
            with self.subTest(kind=kind):
                model = fit(training, kind)
                result = evaluate(model, testing)
                for key in ("brightness", "denoise"):
                    self.assertLess(result[key]["personalized"], result[key]["adaptive"] / 3)
                self.assertEqual(result["sharpen"]["personalized"], 0)
                if kind == "ridge":
                    self.assertEqual(model.outputs.size, 104)
                file = self.root / f"{kind}.json"
                model.save(file)
                loaded = PreferenceModel.load(file)
                self.assertEqual(
                    loaded.predict(testing[0].inputs), model.predict(testing[0].inputs)
                )
                self.assertFalse(any(loaded.predict(np.ones(len(FEATURES))).values()))
                with self.assertRaises(FileExistsError):
                    model.save(file)

    def test_profile_only_modifies_adaptive_and_respects_safety(self):
        photo = ramp(0.43, 74)
        profile = fit([Example.capture(photo, brightness=30, sharpen=-50, denoise=100)])
        original_plan = inspect_photo(photo, "adaptive").plan
        learned = inspect_photo(photo, "adaptive", preferences=profile).plan
        self.assertAlmostEqual(learned.sharpen, original_plan.sharpen / 2)
        self.assertEqual(learned.lighting.brightness, 30)
        self.assertEqual(learned.denoise, 0)
        with self.assertRaises(ValueError):
            app_edit(photo, "conservative", preferences=profile)
        with patch("photospruce.eval.quality.unsafe", return_value="increased clipping") as check:
            result, report = app_edit(photo, "adaptive", preferences=profile)
        self.assertEqual(check.call_count, 2)
        self.assertEqual(report["method"], "original")
        self.assertIs(result, photo)
        self.assertEqual(report["preference_offsets"]["brightness"], 30)

    def test_unchanged_profile_preserves_the_baseline(self):
        image = ramp()
        profile = fit([Example.capture(image)])
        base, expected = app_edit(image, "adaptive")
        target, result = app_edit(image, "adaptive", preferences=profile)
        self.assertEqual(result["quality"], expected["quality"])
        self.assertEqual(target.tobytes(), base.tobytes())

    def test_invalid_examples_and_models(self):
        with self.assertRaises(ValueError):
            fit([])
        with self.assertRaises(ValueError):
            fit([synthetic(0)], penalty=0)
        with self.assertRaises(ValueError):
            Example.from_json("{}")
        with self.assertRaises(ValueError):
            Example(np.zeros(len(FEATURES)), np.full(len(OUTPUTS), 101))
        fit([synthetic(0)]).save(self.profile)
        data = json.loads(self.profile.read_text())
        for key, value in [
            ("kind", "unknown"),
            ("features", []),
            ("schema", "obsolete"),
            ("outputs", [[1.0]]),
            ("inputs", [[float("nan")] * 12] * 2),
        ]:
            self.profile.write_text(json.dumps({**data, key: value}))
            with self.assertRaises(ValueError):
                PreferenceModel.load(self.profile)

    def test_record_train_and_render_matches_mobile(self):
        src = self.root / "test.png"
        ramp(0.43, 74).save(src)
        examples = self.root / "training.jsonl"
        with examples.open("w") as file, redirect_stdout(file):
            self.assertEqual(main(["record", str(src), "--brightness", "15"]), 0)
        test = self.root / "held-out.jsonl"
        test.write_text(Example.capture(ramp(), brightness=10).to_json())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(
                main(["train", str(examples), str(self.profile), "--test", str(test)]), 0
            )
        self.assertIn("brightness", json.loads(out.getvalue()))
        code, text = cli("auto", src, "--correction", "adaptive", "--profile", self.profile)
        self.assertEqual(code, 0, text)
        self.assertIn("brightness +15", text)
        mobile = self.root / "mobile.png"
        report = json.loads(
            process(
                str(src), str(mobile), "adaptive", preferences=PreferenceModel.load(self.profile)
            )
        )
        self.assertEqual(report["preference_offsets"]["brightness"], 15)
        self.assertEqual(mobile.read_bytes(), (self.root / "test_enhanced.png").read_bytes())
        self.assertEqual(cli("auto", src, "--profile", self.profile)[0], 1)
        self.assertFalse((self.root / "test 2_enhanced.png").exists())
