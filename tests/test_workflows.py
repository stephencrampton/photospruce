import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageCms

from photospruce.cli import main
from photospruce.enhancement import DEFAULT_MODEL, enhance_file, enhance_image, enhanced_path
from photospruce.inference import gpu_lock, seedvr2
from photospruce.photos import comparison_path


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # Exercise a private lock even while the user is running the local viewer.
        self.enterContext(
            patch("photospruce.inference.tempfile.gettempdir", return_value=temp.name)
        )
        self.image = Image.linear_gradient("L").resize((160, 96)).convert("RGB")
        self.source = self.root / "source.png"
        self.image.save(self.source)

    def cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = main([str(arg) for arg in args])
        return code, out.getvalue()

    @patch("photospruce.enhancement.seedvr2")
    def test_defaults_agree(self, ai):
        ai.return_value = Image.new("RGB", self.image.size, (200,) * 3)
        api = enhance_image(self.image)
        if DEFAULT_MODEL == "seedvr2":
            self.assertEqual(api.getpixel((0, 0)), (70,) * 3)
        else:
            self.assertEqual(api.tobytes(), enhance_image(self.image, model="natural").tobytes())
        file = enhance_file(self.source)
        custom = self.root / "custom.png"
        self.assertEqual(self.cli(self.source, "-o", custom)[0], 0)
        for path in (file, custom):
            with Image.open(path) as saved:
                self.assertEqual(saved.tobytes(), api.tobytes())
        self.assertEqual(ai.call_count, 3 if DEFAULT_MODEL == "seedvr2" else 0)

    def test_orientation_and_icc(self):
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        exif = Image.Exif()
        exif[274] = 6
        self.image.save(self.source, icc_profile=icc, exif=exif)
        with Image.open(enhance_file(self.source, strength=0)) as result:
            self.assertEqual(result.size, (96, 160))
            self.assertEqual(result.getexif().get(274, 1), 1)
            self.assertEqual(result.info["icc_profile"], icc)

    def test_heic(self):
        source = self.root / "camera.HEIC"
        self.image.save(source, format="HEIF")
        output = enhance_file(source, model="natural")
        with Image.open(output) as result:
            self.assertEqual(result.format, "JPEG")
            self.assertEqual(result.size, self.image.size)

    @patch("photospruce.enhancement.seedvr2")
    def test_preview_multiple_strengths_one_inference(self, ai):
        ai.side_effect = lambda image, **kw: image
        result = enhance_file(self.source, model="seedvr2", preview=80, strengths=(0, 0.25, 0.6, 1))
        ai.assert_called_once()
        with Image.open(result) as photo:
            self.assertEqual(photo.size, (80, 48))
        with Image.open(comparison_path(result)) as sheet:
            self.assertGreater(sheet.width, sheet.height)
        self.assertFalse(enhanced_path(self.source).exists())

    def test_dry_run_is_read_only(self):
        dest = self.root / "new"
        code, report = self.cli(self.source, "--output-dir", dest, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("160x96", report)
        self.assertFalse(dest.exists())

    def test_stats_and_output_directory(self):
        folder = self.root / "out"
        code, report = self.cli(
            self.source, "--output-dir", folder, "--model", "faithful", "--stats"
        )
        self.assertEqual(code, 0)
        self.assertIn("Elapsed", report)
        self.assertTrue((folder / enhanced_path(self.source).name).is_file())

    @patch("photospruce.cli.run_model")
    def test_batch_rejects_changed_input(self, model):
        def change_input(*args, **kwargs):
            self.image.transpose(Image.Transpose.ROTATE_90).save(self.source)
            os.utime(self.source, (1000000000, 1000000000))

        model.side_effect = change_input
        code, report = self.cli(self.root, "--model", "seedvr2", "--batch")
        self.assertEqual(code, 1)
        self.assertIn("Input changed", report)
        self.assertFalse(enhanced_path(self.source).exists())

    def test_existing_comparison_and_dangling_links_protected(self):
        output = enhanced_path(self.source)
        sheet = comparison_path(output)
        sheet.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            enhance_file(self.source, compare=True)
        self.assertEqual(sheet.read_bytes(), b"keep")
        self.assertFalse(output.exists())
        output.symlink_to(self.root / "missing")
        with self.assertRaises(FileExistsError):
            enhance_file(self.source, strength=0)
        self.assertTrue(output.is_symlink())

    @patch("photospruce.cli.run_model")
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
        code, report = self.cli(self.root, "--model", "seedvr2", "--batch", "--output-dir", dest)
        self.assertEqual(code, 1)
        self.assertIn("bad.png", report)
        self.assertEqual(
            sorted(p.name for p in dest.iterdir()), ["second_enhanced.jpg", "source_enhanced.png"]
        )
        model.assert_called_once()

    def test_write_failure_leaves_no_partial_files(self):
        real_save = Image.Image.save

        def fail_sheet(photo, file, **kw):
            if kw["format"] == "JPEG":
                file.write(b"partial")
                raise OSError("no space")
            return real_save(photo, file, **kw)

        with patch.object(Image.Image, "save", fail_sheet), self.assertRaises(OSError):
            enhance_file(self.source, compare=True, strength=0)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    @patch("photospruce.inference.shutil.which", return_value="mlxgen")
    @patch("photospruce.inference.subprocess.run")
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

    @patch("photospruce.inference.shutil.which", return_value="mlxgen")
    def test_parallel_inference_refused(self, _which):
        with gpu_lock(), self.assertRaisesRegex(RuntimeError, "Another"):
            seedvr2(self.image)

    def test_invalid_arguments(self):
        for kw in (
            {"model": "other"},
            {"strength": float("nan")},
            {"timeout": 0},
            {"strengths": (-1,)},
            {"preview": 0},
            {"strengths": (1,) * 7},
        ):
            with self.assertRaises(ValueError):
                enhance_file(self.source, **kw)


class QualityTests(unittest.TestCase):
    def test_faded_scan_retains_edge_detail_and_neutrality(self):
        scan = np.full((128, 128), 110, dtype=np.uint8)
        scan[:, 64:] = 145
        scan[:, 32] = 160
        photo = Image.fromarray(scan)
        result = np.asarray(enhance_image(photo, model="restore", strength=1))
        self.assertTrue(np.all(result[:, :, 0] == result[:, :, 2]))
        self.assertGreater(int(result[64, 32, 0]) - int(result[64, 30, 0]), 40)
        self.assertGreater(int(result[64, 65, 0]) - int(result[64, 62, 0]), 30)

    def test_dominant_colours_and_neutrals(self):
        for color in [(37, 100, 210), (170, 110, 65), (140, 140, 140)]:
            original = Image.new("RGB", (96, 96), color)
            for model in ("restore", "faithful", "portrait", "landscape"):
                after = enhance_image(original, model=model, strength=1)
                diff = np.array(after.getpixel((48, 48))) - color
                self.assertLessEqual(np.ptp(diff), 1)
                self.assertLessEqual(max(abs(diff)), 10)

    def test_noise_reduction_and_shadow_lift(self):
        sample = np.random.default_rng(42).normal(45, 10, (128, 128)).clip(0, 255).astype("uint8")
        photo = Image.fromarray(sample)
        result = np.asarray(enhance_image(photo, model="low-light", strength=1))
        self.assertLess(result.std(), sample.std())
        self.assertGreater(result.mean(), sample.mean())
        self.assertFalse(np.any((result == 0) | (result == 255)))

    @patch("photospruce.enhancement.face_mask")
    @patch("photospruce.enhancement.seedvr2")
    def test_hybrid_mask(self, ai, mask):
        photo = Image.linear_gradient("L").convert("RGB")
        mask.return_value = Image.new("L", photo.size, 255)
        ai.return_value = Image.new("RGB", photo.size, "red")
        result = enhance_image(photo, model="hybrid", strength=1)
        self.assertEqual(result.tobytes(), ai.call_args.args[0].tobytes())
