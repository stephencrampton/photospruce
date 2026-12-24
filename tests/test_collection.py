import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from photospruce.collection import main
from photospruce.resources import Resources
from photospruce.selection import features, samples, select

CPU = Resources(4, 2, 8192, "cpu", None, None, False)


def ramp(scale=1, offset=0):
    x = np.tile(np.linspace(0, 255, 512), (384, 1))
    return Image.fromarray((x * scale + offset).astype("uint8")).convert("RGB")


class RankingTests(unittest.TestCase):
    def test_clean_and_dark(self):
        prior = {}
        _, clean, _ = select(ramp(), None, prior)
        self.assertEqual(clean["method"], "original")
        dark = ramp(0.35)
        result, report, _ = select(dark, None, prior)
        self.assertEqual(report["method"], "low-light")
        self.assertGreater(report["score"], 0)
        self.assertGreater(features(samples(result)).light, features(samples(dark)).light)
        self.assertEqual(select(dark, None, prior)[1]["prior"], "low-light")

    def test_levels_improves_flat_contrast(self):
        _, r, _ = select(ramp(0.42, 75), None, {})
        self.assertEqual(r["method"], "levels")
        self.assertGreater(r["after"]["spread"], r["features"]["spread"])
        self.assertLessEqual(r["after"]["clip"], r["features"]["clip"])

    def test_noise_and_worker_failure(self):
        x = np.random.default_rng(1).normal(128, 18, (640, 900)).astype("uint8")
        noisy = Image.fromarray(x).convert("RGB")
        self.assertGreater(features(samples(noisy)).noise, 12)

        def unavailable(image):
            raise RuntimeError("busy")

        _, r, sheet = select(noisy, unavailable, {})
        self.assertIn("scunet", r["errors"])
        self.assertEqual(r["confidence"], "low")
        self.assertIsNotNone(sheet)

    def test_gpu_requires_headroom(self):
        self.assertFalse(CPU.permits_scunet(8000, 100))
        gpu = Resources(12, 4, 16384, "mps", None, None, True)
        self.assertFalse(gpu.permits_scunet(1200, 100))
        self.assertTrue(gpu.permits_scunet(6000, 100))
        self.assertFalse(Resources(8, 4, 8192, "cuda", "GPU", 512, True).permits_scunet(6000, 100))


class CollectionTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict("os.environ", PHOTOSPRUCE_DATA_DIR=str(folder / "metrics")))
        self.root = folder / "source"
        self.out = folder / "source - Enhanced"
        self.source = self.root / "nested" / "photo.png"
        self.source.parent.mkdir(parents=True)
        ramp().save(self.source)
        self.enterContext(patch("photospruce.collection.detect", return_value=CPU))
        self.enterContext(
            patch(
                "photospruce.collection.psutil.virtual_memory",
                return_value=type("Memory", (), {"available": 6 * 1024**3}),
            )
        )

    def cli(self, *args, code=0):
        messages = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(messages), redirect_stderr(errors):
            status = main([str(self.root), *map(str, args)])
        self.assertEqual(status, code, errors.getvalue() + messages.getvalue())
        return messages.getvalue().splitlines()

    def test_scan(self):
        for d in (".hidden", "My.photoslibrary", "Other.app"):
            folder = self.root / d
            folder.mkdir()
            ramp().save(folder / "test.png")
        ramp().save(self.root / "test_enhanced.png")
        self.assertEqual(json.loads(self.cli("--dry-run")[0])["count"], 1)
        self.assertFalse(self.out.exists())
        self.cli("-o", self.root / "output", code=1)
        self.cli("-o", self.out / "Test.photoslibrary" / "output", code=1)

    def test_resume_and_metrics(self):
        original = self.source.read_bytes()
        self.cli()
        dest = self.out / "nested" / "photo.png"
        self.assertEqual(dest.read_bytes(), original)
        report = json.loads(self.cli("--action", "report")[0])
        self.assertEqual(report["method"], "original")
        for key in ["wall_s", "cpu_s", "peak_rss_mb", "preview_s"]:
            self.assertGreaterEqual(report[key], 0)
        self.assertEqual(json.loads(self.cli()[-1])["skipped"], 1)
        dest.write_bytes(b"edited")
        self.cli(code=1)
        self.assertEqual(dest.read_bytes(), b"edited")
        self.assertEqual(self.source.read_bytes(), original)

    def test_cancel_and_restart(self):
        ramp().save(self.root / "first.png")

        def stop(*args):
            self.cli("--action", "cancel")
            return select(*args)

        with patch("photospruce.collection.select", side_effect=stop):
            summary = json.loads(self.cli(code=130)[-1])
        self.assertEqual(summary["state"], "cancelled")
        self.assertEqual(summary["processed"], 1)
        self.assertEqual(json.loads(self.cli()[-1])["skipped"], 1)

    def test_corrupt_continues_and_retries(self):
        bad = self.root / "bad.jpg"
        bad.write_bytes(b"invalid")
        report = json.loads(self.cli(code=1)[-1])
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["processed"], 1)
        ramp(0.4).save(bad)
        report = json.loads(self.cli()[-1])
        self.assertEqual(report["processed"], 1)
        self.assertEqual(report["skipped"], 1)

    def test_review_and_choice(self):
        ramp(0.35).save(self.source)
        with patch("photospruce.selection.gain", side_effect=[1.0, 1.1, 0.7, 1.1]):
            self.cli()
        row = json.loads(self.cli("--action", "report")[0])
        self.assertEqual(row["status"], "review")
        self.assertTrue((self.out / row["review"]).is_file())
        page = Path(self.cli("--action", "review")[0])
        self.assertIn("photo.png", page.read_text())
        self.cli("--choose", row["path"], "original")
        chosen = self.out / "nested" / "photo.chosen-original.png"
        self.assertEqual(chosen.read_bytes(), self.source.read_bytes())
        self.assertTrue((self.out / row["output"]).exists())

    def test_no_link_writes(self):
        self.out.mkdir()
        try:
            (self.out / "nested").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks disabled")
        self.cli(code=1)
        self.assertFalse((self.root / "photo.png").exists())
