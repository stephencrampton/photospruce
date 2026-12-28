import threading
import unittest
from importlib.resources import files
from unittest.mock import patch

import cv2
import numpy as np

from photospruce.faces import detect, detection


class DetectionTests(unittest.TestCase):
    def test_packaged_yunet_handles_different_overview_sizes(self):
        self.assertTrue(files("photospruce.faces").joinpath("yunet-LICENSE.txt").is_file())
        for shape in [(12, 10, 3), (120, 160, 3), (64, 64, 3)]:
            self.assertEqual(detect(np.zeros(shape, np.uint8)), [])

    def test_reuse_haar_detector_within_thread(self):
        gray = np.zeros((100, 100), np.uint8)
        with (
            patch.object(detection, "_classifiers", threading.local()),
            patch.object(cv2, "CascadeClassifier", wraps=cv2.CascadeClassifier) as create,
        ):
            for _ in range(2):
                self.assertEqual(len(detection.frontal_faces(gray)), 0)
            create.assert_called_once()
