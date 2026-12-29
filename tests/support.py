"""Synthetic photos shared by command, file and collection tests."""

import io
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np
from PIL import Image

from photospruce import main
from photospruce.constants import MODEL_LABELS


def gradient(offsets=(0, 0, 0), width=240, height=180):
    gray = np.linspace(50, 200, width, dtype=float)
    rgb = np.tile(gray[:, None] + offsets, (height, 1, 1))
    return Image.fromarray(np.clip(rgb, 0, 255).astype("uint8"))


def ramp(scale=1, offset=0):
    x = np.tile(np.linspace(0, 255, 512), (384, 1))
    return Image.fromarray((x * scale + offset).astype("uint8")).convert("RGB")


def photo_file(test):
    """Give each test a fresh input photo and a directory cleaned up on exit."""
    root = Path(test.enterContext(tempfile.TemporaryDirectory()))
    image = Image.linear_gradient("L").resize((160, 96)).convert("RGB")
    source = root / "source.png"
    image.save(source)
    return root, source, image


def cli(*args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = main([str(arg) for arg in args])
    return code, out.getvalue()


def prediction(image, *, model, **options):
    value = (list(MODEL_LABELS).index(model) + 1) * 50
    return Image.new("RGB", image.size, (value,) * 3)


def bright_face():
    """Synthetic shaded features that exercise YuNet without a personal photo."""
    y, x = np.mgrid[-100:100, -100:100]
    shade = 172 + 36 * np.exp(-(x**2 + y**2) / 3000) - 0.25 * x
    light = np.where((x / 63) ** 2 + (y / 84) ** 2 < 1, shade, 72)

    def spot(u, v, w, h, s):
        light[:] += s * np.exp(-(((x - u) / w) ** 2 + ((y - v) / h) ** 2))

    for side in (-1, 1):
        spot(side * 25, -12, 16, 10, -82)
        spot(side * 25, -12, 10, 4, 95)
        spot(side * 25, -12, 4, 5, -139)
        spot(side * 25, -26, 15, 3, -79)
        spot(side * 9, 8, 5, 14, -40)
        spot(side * 6, 17, 4, 2, -78)
        spot(side * 30, 12, 15, 13, 18)
    spot(0, 11, 6, 9, 44)
    spot(0, 21, 11, 3, -30)
    spot(0, 38, 21, 5, -91)
    spot(0, 48, 15, 4, -39)
    spot(0, 58, 14, 7, 20)
    return Image.fromarray(np.clip(light * 0.47 + 151, 0, 255).astype("uint8")).convert("RGB")
