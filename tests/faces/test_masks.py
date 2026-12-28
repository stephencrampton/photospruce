import unittest
from unittest.mock import patch

from PIL import Image

from photospruce.faces import face_mask, regional_mask


class MaskTests(unittest.TestCase):
    def test_portrait_mask_returns_to_full_resolution(self):
        image = Image.new("RGB", (1600, 800))
        with patch("photospruce.faces.masks.frontal_faces", return_value=[(300, 100, 200, 200)]):
            mask = face_mask(image)
        self.assertEqual(mask.size, image.size)
        self.assertEqual(mask.getpixel((800, 400)), 255)
        self.assertEqual(mask.getpixel((0, 0)), 0)

    def test_regional_mask_handles_overlaps_at_frame_edge(self):
        mask = regional_mask((48, 96), [(0, 0, 40, 40), (10, 0, 40, 40)])
        self.assertEqual(mask.max(), 1)
        self.assertEqual(mask[20, 20], 1)
        self.assertEqual(mask[20, 94], 0)
