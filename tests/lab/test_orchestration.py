import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from macos.build import bundle_engine
from photospruce.lab import REGIONAL, Method, Metric, compare
from tests.support import cli, ramp


class LabTests(unittest.TestCase):
    def test_clean_skips_regional_and_custom_methods(self):
        source = ramp()
        method = Method("dark", Mock(), when=lambda a: a.before.white < 120)
        result = compare(source, methods=[REGIONAL, method])
        self.assertEqual(result.winner, "original")
        self.assertIs(result.image, source)
        self.assertEqual(result.skipped, ["regional", "dark"])
        method.apply.assert_not_called()

    def test_new_method_and_metric_veto(self):
        image = ramp(0.42, 75)
        original = image.tobytes()

        def expand(pixels, analysis):
            pixels.paste(ramp(0.75, 30))
            return pixels

        def span(photo, reference):
            self.assertIsNone(reference)
            lo, hi = photo.convert("L").getextrema()
            return hi - lo

        method = Method("expand", expand)
        for lower in (True, False):
            metric = Metric("range", span, lower_better=lower)
            result = compare(image, methods=[method], metrics=[metric], veto_regressions=True)
            self.assertEqual(result.winner, "original" if lower else "expand")
            self.assertEqual(result.trials["expand"].eligible, not lower)
            self.assertEqual(result.trials["expand"].measurements["range"], 191)
            self.assertEqual(original, image.tobytes())

    def test_unsafe_edit_never_wins(self):
        source = ramp(0.5, 60)
        with patch("photospruce.eval.quality.unsafe", return_value="lost detail") as check:
            result = compare(source)
        self.assertEqual(check.call_count, 2)
        self.assertFalse(result.trials["regional"].eligible)
        self.assertEqual(result.trials["regional"].reasons, ["lost detail"])
        self.assertIs(result.image, source)

    def test_invalid_plugins(self):
        source = ramp()
        for methods in (
            [REGIONAL, REGIONAL],
            [Method("original", Mock())],
            [Method("wrong", lambda *_: Image.new("RGB", (1, 1)))],
        ):
            with self.assertRaises(ValueError):
                compare(source, methods=methods)

    def test_cli_json_including_exact_psnr(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clean.png"
            ramp().save(source)
            code, output = cli("lab", source, "--reference", source)
            self.assertEqual(code, 0)
            report = json.loads(output)
            self.assertEqual(report["winner"], "original")
            self.assertEqual(report["trials"]["original"]["measurements"]["psnr"], "Infinity")

    def test_packaged_mac_engine_matches_lab_without_cli_or_models(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            bundle_engine(root)
            package = root / "photospruce"
            for name in (
                "ai",
                "main.py",
                "lab",
                "history.py",
                "eval/selection.py",
                "presentation/server.py",
            ):
                self.assertFalse((package / name).exists())
            folder = root / "photos"
            folder.mkdir()
            sources = [ramp(), ramp(0.42, 75)]
            for i, image in enumerate(sources):
                image.save(folder / f"{i}.png")
            for correction in ("conservative", "aggressive"):
                run = subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        "import sys; sys.path.insert(0,'.'); from photospruce.presentation.desktop import main; raise SystemExit(main())",
                        str(folder),
                        "--output-parent",
                        str(root),
                        "--correction",
                        correction,
                    ],
                    cwd=root,
                    text=True,
                )
                _, *events = map(json.loads, run.splitlines())
                self.assertEqual(len(events), len(sources))
                for image, event in zip(sources, events, strict=True):
                    lab = compare(image, correction=correction)
                    self.assertEqual(event["unchanged"], lab.winner == "original")
                    with Image.open(event["result"]) as output:
                        self.assertEqual(lab.image.tobytes(), output.tobytes())
