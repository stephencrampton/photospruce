import unittest
from unittest.mock import patch

from PIL import Image

from photospruce.constants import MODEL_LABELS
from photospruce.methods import enhance_image


class MethodTests(unittest.TestCase):
    @patch("photospruce.methods.seedvr2")
    def test_seedvr2_blend(self, model):
        original = Image.new("RGB", (16, 16), (0, 0, 0))
        model.return_value = Image.new("RGB", original.size, (200, 200, 200))
        result = enhance_image(original, model="seedvr2", strength=0.25)
        self.assertEqual(result.getpixel((0, 0)), (50, 50, 50))
        self.assertEqual(original.getpixel((0, 0)), (0, 0, 0))
        model.assert_called_once()
        model.reset_mock()
        self.assertEqual(
            enhance_image(original, model="seedvr2", strength=0).tobytes(), original.tobytes()
        )
        model.assert_not_called()

    def test_invalid_strength(self):
        with self.assertRaises(ValueError):
            enhance_image(Image.new("RGB", (16, 16)), strength=1.1)

    @patch("photospruce.methods.face_mask")
    @patch("photospruce.methods.seedvr2")
    def test_hybrid_mask(self, ai, mask):
        photo = Image.linear_gradient("L").convert("RGB")
        mask.return_value = Image.new("L", photo.size, 255)
        ai.return_value = Image.new("RGB", photo.size, "red")
        result = enhance_image(photo, model="hybrid", strength=1)
        self.assertEqual(result.tobytes(), ai.call_args.args[0].tobytes())

    @patch("photospruce.ai.inference.subprocess.run")
    def test_zero_strength_skips_all_models(self, run):
        image = Image.new("RGBA", (140, 96), (0, 0, 0, 153))
        for key in MODEL_LABELS:
            result = enhance_image(image, model=key, strength=0)
            self.assertEqual(result.tobytes(), image.convert("RGB").tobytes())
        run.assert_not_called()
