import unittest

from photospruce.orchestration.resources import Resources

CPU = Resources(4, 2, 8192, "cpu", None, None, False)


class ResourceTests(unittest.TestCase):
    def test_gpu_requires_headroom(self):
        self.assertFalse(CPU.permits_scunet(8000, 100))
        gpu = Resources(12, 4, 16384, "mps", None, None, True)
        self.assertFalse(gpu.permits_scunet(1200, 100))
        self.assertTrue(gpu.permits_scunet(6000, 100))
        self.assertFalse(Resources(8, 4, 8192, "cuda", "GPU", 512, True).permits_scunet(6000, 100))

    def test_metal_uses_native_probe_even_with_optional_weights(self):
        from unittest.mock import patch

        from photospruce.orchestration.resources import detect

        with (
            patch("sys.platform", "darwin"),
            patch("photospruce.orchestration.resources.installed", return_value=True),
            patch("photospruce.orchestration.resources.checkpoint_path") as checkpoint,
            patch("photospruce.image.upscale.predict", return_value=(None, "metal")),
            patch("photospruce.orchestration.resources.subprocess.check_output") as probe,
            patch("cv2.setNumThreads"),
        ):
            checkpoint.return_value.is_file.return_value = True
            hardware = detect(False)
        probe.assert_not_called()
        self.assertEqual(hardware.gpu, "metal")
        self.assertEqual(hardware.threads, hardware.cores)
        self.assertTrue(hardware.permits_scunet(6000, 100))
