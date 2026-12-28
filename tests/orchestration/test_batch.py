import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from photospruce import main
from photospruce.constants import MODEL_LABELS
from photospruce.image.photos import enhanced_path
from tests.support import cli, photo_file


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.root, self.source, self.image = photo_file(self)

    @patch("photospruce.orchestration.batch.run_model")
    def test_batch_rejects_changed_input(self, model):
        def change_input(*args, **kwargs):
            self.image.transpose(Image.Transpose.ROTATE_90).save(self.source)
            os.utime(self.source, (1000000000, 1000000000))

        model.side_effect = change_input
        code, report = cli(self.root, "--model", "seedvr2", "--batch")
        self.assertEqual(code, 1)
        self.assertIn("Input changed", report)
        self.assertFalse(enhanced_path(self.source).exists())

    @patch("photospruce.orchestration.batch.run_model")
    def test_batch_recovery_and_grouping(self, model):
        def fake(folder, pattern, **kw):
            for path in folder.iterdir():
                output = Path(str(pattern).format(input_name=path.stem))
                output.write_bytes(path.read_bytes())

        model.side_effect = fake
        (self.root / "bad.png").write_bytes(b"not an image")
        self.image.save(self.root / "second.jpg")
        self.image.save(self.root / "old_enhanced.png")
        dest = self.root / "output"
        code, report = cli(self.root, "--model", "seedvr2", "--batch", "--output-dir", dest)
        self.assertEqual(code, 1)
        self.assertIn("bad.png", report)
        self.assertEqual(
            sorted(p.name for p in dest.iterdir()), ["second_enhanced.jpg", "source_enhanced.png"]
        )
        model.assert_called_once()

    @patch("photospruce.orchestration.batch.run_model")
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
