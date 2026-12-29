import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from photospruce import main
from photospruce.eval.quality import enhance
from photospruce.orchestration.resources import Resources
from tests.support import ramp

CPU = Resources(4, 2, 8192, "cpu", None, None, False)


class CollectionTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict("os.environ", PHOTOSPRUCE_DATA_DIR=str(folder / "metrics")))
        self.root = folder / "source"
        self.out = folder / "source-enhanced-aggressive"
        self.source = self.root / "nested" / "photo.png"
        self.source.parent.mkdir(parents=True)
        ramp().save(self.source)
        self.enterContext(patch("photospruce.orchestration.collection.detect", return_value=CPU))
        self.enterContext(
            patch(
                "photospruce.orchestration.collection.psutil.virtual_memory",
                return_value=type("Memory", (), {"available": 6 * 1024**3}),
            )
        )

    def cli(self, *args, code=0):
        messages = io.StringIO()
        errors = io.StringIO()
        with redirect_stdout(messages), redirect_stderr(errors):
            status = main(["collection", str(self.root), *map(str, args)])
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
        self.out = self.root.parent / "source-enhanced-conservative"
        original = self.source.read_bytes()
        self.cli("--correction", "conservative")
        dest = self.out / "nested" / "photo.png"
        self.assertEqual(dest.read_bytes(), original)
        report = json.loads(self.cli("--correction", "conservative", "--action", "report")[0])
        self.assertEqual(report["method"], "original")
        for key in ["wall_s", "cpu_s", "peak_rss_mb", "preview_s"]:
            self.assertGreaterEqual(report[key], 0)
        self.assertEqual(json.loads(self.cli("--correction", "conservative")[-1])["skipped"], 1)
        dest.write_bytes(b"edited")
        self.cli("--correction", "conservative", code=1)
        self.assertEqual(dest.read_bytes(), b"edited")
        self.assertEqual(self.source.read_bytes(), original)

    def test_cancel_and_restart(self):
        ramp().save(self.root / "first.png")

        def stop(*args):
            self.cli("--action", "cancel")
            return enhance(*args)

        with patch("photospruce.orchestration.collection.enhance", side_effect=stop):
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
        self.out = self.root.parent / "source - Enhanced"
        ramp(0.35).save(self.source)
        with patch("photospruce.eval.selection.gain", side_effect=[1.0, 1.1, 0.7, 1.1]):
            self.cli("--mode", "fast")
        row = json.loads(self.cli("--mode", "fast", "--action", "report")[0])
        self.assertEqual(row["status"], "review")
        self.assertTrue((self.out / row["review"]).is_file())
        page = Path(self.cli("--mode", "fast", "--action", "review")[0])
        self.assertIn("photo.png", page.read_text())
        self.cli("--mode", "fast", "--choose", row["path"], "original")
        chosen = self.out / "nested" / "photo.chosen-original.png"
        self.assertEqual(chosen.read_bytes(), self.source.read_bytes())
        self.assertTrue((self.out / row["output"]).exists())

    def test_default_quality_pair_and_resume_settings(self):
        ramp(0.52, 52).save(self.source)
        rows = [json.loads(x) for x in self.cli("--correction", "both")]
        edits = [r for r in rows if "path" in r]
        self.assertEqual([r["mode"] for r in edits], ["quality", "quality"])
        for edit in edits:
            self.assertNotIn("features", edit)
            self.assertNotIn("grouping", edit)
            self.assertIn("before", edit["quality"])
            self.assertIn("after", edit["quality"])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["report"]), 0)
        self.assertIn("| coarse |", output.getvalue())
        self.assertEqual(
            [r["quality"]["correction"] for r in edits], ["conservative", "aggressive"]
        )
        a = self.root.parent / "source-enhanced-conservative" / "nested" / "photo.png"
        b = self.root.parent / "source-enhanced-aggressive" / "nested" / "photo.png"
        self.assertNotEqual(a.read_bytes(), b.read_bytes())
        self.cli("--dehaze", "off", code=1)
        self.assertEqual(json.loads(self.cli()[-1])["skipped"], 1)
        self.assertEqual(json.loads(self.cli("--correction", "aggressive")[-1])["skipped"], 1)

    def test_shadow_update_does_not_resume_pre_update_quality_jobs(self):
        with patch(
            "photospruce.orchestration.collection.recipe",
            return_value="quality-v4:aggressive:auto:auto",
        ):
            self.cli()
        previous = self.out / "nested" / "photo.png"
        saved = previous.read_bytes()
        self.cli(code=1)
        self.assertEqual(previous.read_bytes(), saved)
        self.cli("-o", self.out.parent / "fresh")

    def test_quality_review(self):
        ramp(0.5, 62).save(self.source)
        with patch("photospruce.eval.quality.unsafe", return_value="lost detail"):
            self.cli()
        r = json.loads(self.cli("--action", "report")[0])
        self.assertEqual(r["method"], "original")
        self.assertEqual(r["status"], "review")
        self.assertTrue((self.out / r["review"]).exists())
        self.cli("--choose", r["path"], "original")
        self.assertEqual(
            (self.out / "nested" / "photo.chosen-original.png").read_bytes(),
            self.source.read_bytes(),
        )

    def test_no_link_writes(self):
        self.out.mkdir()
        try:
            (self.out / "nested").symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks disabled")
        self.cli(code=1)
        self.assertFalse((self.root / "photo.png").exists())

    def test_default_aggressive_and_separate_2x_resume(self):
        rows = [json.loads(line) for line in self.cli("--upscale")]
        edit = next(row for row in rows if "path" in row)
        self.assertEqual(edit["quality"]["correction"], "aggressive")
        self.assertEqual(edit["output_dimensions"], [1024, 768])
        self.assertTrue(edit["upscale_backend"])
        self.assertTrue(
            (self.root.parent / "source-enhanced-aggressive-2x/nested/photo.png").exists()
        )
        self.assertEqual(json.loads(self.cli("--upscale")[-1])["skipped"], 1)
        self.assertEqual(json.loads(self.cli()[-1])["processed"], 1)
        self.cli("--upscale", "-o", self.out, code=1)
