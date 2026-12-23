import io
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from photospruce.cli import main
from photospruce.comparison import compare_models
from photospruce.enhancement import enhance_image
from photospruce.inference import MODEL_LABELS, run_model
from photospruce.server import app


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "scan.png"
        self.image = Image.new("RGBA", (140, 96), (0, 0, 0, 153))
        self.image.save(self.source)
        self.sheet = self.root / "scan_models_comparison.png"

    @staticmethod
    def prediction(image, *, model, **options):
        value = (list(MODEL_LABELS).index(model) + 1) * 50
        return Image.new("RGB", image.size, (value,) * 3)

    @patch("photospruce.enhancement.restore")
    @patch("photospruce.enhancement.seedvr2")
    def test_all_models_share_input_and_blend(self, seed, scunet):
        seed.side_effect = scunet.side_effect = self.prediction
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

    @patch("photospruce.comparison.enhance_image")
    def test_refuse_any_collision_before_inference(self, model):
        path = self.root / "scan_scunet_enhanced.png"
        path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            compare_models(self.image, self.sheet)
        model.assert_not_called()
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertFalse(self.sheet.exists())

    @patch("photospruce.comparison.enhance_image")
    def test_partial_comparison_keeps_good_images_and_reports_failure(self, model):
        def predict(image, **kw):
            if kw["model"] == "seedvr2-3b-8bit":
                raise RuntimeError("missing checkpoint")
            return self.prediction(image, **kw)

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

    @patch("photospruce.inference.subprocess.run")
    def test_zero_strength_skips_all_models(self, run):
        for key in MODEL_LABELS:
            result = enhance_image(self.image, model=key, strength=0)
            self.assertEqual(result.tobytes(), self.image.convert("RGB").tobytes())
        run.assert_not_called()

    @patch("photospruce.inference.gpu_lock")
    @patch("photospruce.inference.shutil.which", return_value="/mock/mlxgen")
    @patch("photospruce.inference.subprocess.run")
    def test_model_commands(self, run, _which, _lock):
        for key in MODEL_LABELS:
            run_model(self.source, self.sheet, model=key, low_ram=True, timeout=23)
            cmd = run.call_args.args[0]
            if key == "scunet":
                self.assertIn("photospruce.scunet", cmd)
                self.assertNotIn("mlxgen", cmd)
            else:
                self.assertEqual(cmd[:2], ["/mock/mlxgen", "upscale"])
                self.assertEqual(cmd[cmd.index("--model") + 1], "AbstractFramework/" + key)
                self.assertEqual(cmd[cmd.index("--seed") + 1], "42")
                self.assertIn("1x", cmd)
            self.assertIn("--low-ram", cmd)
            self.assertEqual(run.call_args.kwargs["timeout"], 23)

    @patch("photospruce.cli.run_model")
    def test_selected_model_reaches_batch(self, model):
        def copy_files(folder, pattern, **kw):
            for path in folder.iterdir():
                Path(str(pattern).format(input_name=path.stem)).write_bytes(path.read_bytes())

        model.side_effect = copy_files
        for key in MODEL_LABELS:
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                status = main(
                    [
                        str(self.root),
                        "--batch",
                        "--model",
                        key,
                        "--output-dir",
                        str(self.root / key),
                    ]
                )
            self.assertEqual(status, 0)
            self.assertEqual(model.call_args.kwargs["model"], key)

    @patch("photospruce.comparison.enhance_image")
    def test_web_comparison(self, predict):
        predict.side_effect = self.prediction
        with TestClient(app, base_url="http://localhost") as client:
            response = client.post(
                "/jobs?extension=png&compare_models=true&strength=1",
                headers={"content-type": "application/octet-stream"},
                content=self.source.read_bytes(),
            )
            path = "/jobs/" + response.json()["id"]
            for _ in range(200):
                data = client.get(path).json()
                if data["status"] in ("done", "failed"):
                    break
                time.sleep(0.01)
            self.assertEqual(data["status"], "done")
            self.assertEqual(data["models"], MODEL_LABELS)
            self.assertEqual(set(data["seconds"]), set(MODEL_LABELS))
            for key in ("before", "sheet", *MODEL_LABELS):
                response = client.get(path + "/" + key)
                self.assertEqual(response.status_code, 200)
                with Image.open(io.BytesIO(response.content)) as image:
                    self.assertEqual(image.format, "PNG")
            for key in ("source", "after", "unknown"):
                self.assertEqual(client.get(path + "/" + key).status_code, 404)
