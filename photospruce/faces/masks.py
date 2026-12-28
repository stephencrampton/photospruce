"""Soft masks for protecting faces at preview and native resolution."""

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .detection import frontal_faces


def face_mask(image: Image.Image) -> Image.Image:
    """Return a soft protection mask for likely frontal faces."""
    small = image.convert("L")
    small.thumbnail((800, 800))
    faces = frontal_faces(np.asarray(small))
    mask = Image.new("L", small.size)
    draw = ImageDraw.Draw(mask)
    for x, y, w, h in faces:
        draw.ellipse((x - w * 0.15, y - h * 0.3, x + w * 1.15, y + h * 1.35), fill=255)
    return mask.filter(ImageFilter.GaussianBlur(max(small.size) / 90)).resize(image.size)


def regional_mask(shape: tuple[int, int], boxes: list[tuple[int, int, int, int]]) -> np.ndarray:
    """Feather the face boxes detected on the overview into a floating-point mask."""
    mask = np.zeros(shape, np.float32)
    for x, y, w, h in boxes:
        # A feathered ellipse, computed only around this detection.
        left = max(0, x - w // 2)
        top = max(0, y - h // 2)
        view = mask[top : y + h + h // 2, left : x + w + w // 2]
        j, i = np.ogrid[: view.shape[0], : view.shape[1]]
        r2 = ((i + left - x - w * 0.5) / (0.78 * w)) ** 2 + (
            (j + top - y - h * 0.5) / (0.92 * h)
        ) ** 2
        np.maximum(view, np.clip((1 - r2) * 1.6, 0, 1), out=view)
    return mask
