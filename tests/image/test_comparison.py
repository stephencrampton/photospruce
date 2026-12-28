import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from photospruce import main
from photospruce.constants import MODEL_LABELS
from photospruce.image.comparison import compare_models
from tests.support import prediction


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "scan.png"
        self.image = Image.new("RGBA", (140, 96), (0, 0, 0, 153))
        self.image.save(self.source)
        self.sheet = self.root / "scan_models_comparison.png"

    @patch("photospruce.methods.restore")
    @patch("photospruce.methods.seedvr2")
    def test_all_models_share_input_and_blend(self, seed, scunet):
        seed.side_effect = scunet.side_effect = prediction
        results = compare_models(self.image, self.sheet, strength=0.5)
        self.assertEqual(list(results.files), list(MODEL_LABELS))
        self.assertEqual(seed.call_count, 3)
        scunet.assert_called_once()
        self.assertEqual(results.errors, {})
        self.assertTrue(self.sheet.is_file())
        for i, (key, path) in enumerate(results.files.items(), 1):
            with Image.open(path) as out:
                self.assertEqual(out.size, self.image.size)
                self.assertEqual(out.getpixel((12, 10)), (i * 25,) * 3 + (153,))
                self.assertIn(key, path.name)
        self.assertEqual(self.image.getpixel((0, 0)), (0, 0, 0, 153))

    @patch("photospruce.image.comparison.enhance_image")
    def test_refuse_any_collision_before_inference(self, model):
        path = self.root / "scan_scunet_enhanced.png"
        path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            compare_models(self.image, self.sheet)
        model.assert_not_called()
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertFalse(self.sheet.exists())

    @patch("photospruce.image.comparison.enhance_image")
    def test_partial_comparison_keeps_good_images_and_reports_failure(self, model):
        def predict(image, **kw):
            if kw["model"] == "seedvr2-3b-8bit":
                raise RuntimeError("missing checkpoint")
            return prediction(image, **kw)

        model.side_effect = predict
        log = io.StringIO()
        with redirect_stderr(log), redirect_stdout(log):
            status = main([str(self.source), "--compare-models", "--preview", "70"])
        self.assertEqual(status, 1)
        self.assertIn("missing checkpoint", log.getvalue())
        self.assertEqual(len(list(self.root.glob("*_enhanced.png"))), 3)
        self.assertTrue((self.root / "scan_preview_models_comparison.png").exists())
        self.assertEqual(model.call_count, 4)
        self.assertTrue(all(call.args[0].size == (70, 48) for call in model.call_args_list))
