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
