import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from photospruce.ai.inference import gpu_lock, run_model, seedvr2
from photospruce.constants import MODEL_LABELS
from photospruce.enhancement import enhance_file
from photospruce.image.photos import enhanced_path
from tests.support import photo_file


class InferenceTests(unittest.TestCase):
    def setUp(self):
        self.root, self.source, self.image = photo_file(self)
        # Use a private lock to avoid interfering with other runs.
        self.enterContext(
            patch("photospruce.ai.inference.tempfile.gettempdir", return_value=str(self.root))
        )

    @patch("photospruce.config.shutil.which", return_value="mlxgen")
    @patch("photospruce.ai.inference.subprocess.run")
    def test_failed_inference_and_timeout(self, run, _which):
        for reason in [
            subprocess.TimeoutExpired("mlxgen", 1),
            subprocess.CalledProcessError(1, "mlxgen"),
            None,
        ]:
            run.side_effect = reason
            with self.assertRaises(RuntimeError):
                enhance_file(self.source, model="seedvr2", low_ram=True, timeout=1)
            self.assertIn("--low-ram", run.call_args.args[0])
            self.assertFalse(enhanced_path(self.source).exists())

    @patch("photospruce.config.shutil.which", return_value="mlxgen")
    def test_parallel_inference_refused(self, _which):
        with gpu_lock(), self.assertRaisesRegex(RuntimeError, "Another"):
            seedvr2(self.image)

    @patch("photospruce.config.shutil.which", return_value="/mock/mlxgen")
    @patch("photospruce.ai.inference.subprocess.run")
    def test_seedvr2_adapter(self, run, _which):
        def fake_inference(command, check, timeout):
            self.assertTrue(check)
            self.assertIn("AbstractFramework/seedvr2-3b-4bit", command)
            source = Path(command[command.index("--image-path") + 1])
            output = Path(command[command.index("--output") + 1])
            with Image.open(source) as image:
                Image.new("RGB", image.size, "red").save(output)

        run.side_effect = fake_inference
        with patch("photospruce.ai.inference.gpu_lock"):
            self.assertEqual(seedvr2(Image.new("RGB", (16, 16))).getpixel((0, 0)), (255, 0, 0))

    def test_optional_scunet_install_hint(self):
        with patch("photospruce.ai.scunet.installed", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "--extra scunet"):
                run_model(
                    self.source, self.root / "out.png", model="scunet", low_ram=False, timeout=1
                )

    @patch("photospruce.ai.scunet.installed", return_value=True)
    @patch("photospruce.ai.inference.gpu_lock")
    @patch("photospruce.config.shutil.which", return_value="/mock/mlxgen")
    @patch("photospruce.ai.inference.subprocess.run")
    def test_model_commands(self, run, _which, _lock, _installed):
        for key in MODEL_LABELS:
            run_model(self.source, self.root / "sheet.png", model=key, low_ram=True, timeout=23)
            cmd = run.call_args.args[0]
            if key == "scunet":
                self.assertIn("photospruce.ai.scunet", cmd)
                self.assertNotIn("mlxgen", cmd)
            else:
                self.assertEqual(cmd[:2], ["/mock/mlxgen", "upscale"])
                self.assertEqual(cmd[cmd.index("--model") + 1], "AbstractFramework/" + key)
                self.assertEqual(cmd[cmd.index("--seed") + 1], "42")
                self.assertIn("1x", cmd)
            self.assertIn("--low-ram", cmd)
            self.assertEqual(run.call_args.kwargs["timeout"], 23)
