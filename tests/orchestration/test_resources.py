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
