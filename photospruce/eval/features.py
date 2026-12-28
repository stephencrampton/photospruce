"""Global and native-resolution measurements shared by both collection modes."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from ..image.faithful import analyze


def preview(image: Image.Image) -> Image.Image:
    """Build the 384-pixel RGB preview used for colour estimation and review."""
    if max(image.size) <= 384:
        return image.convert("RGB")
    size = [max(1, round(n * 384 / max(image.size))) for n in image.size]
    return image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2).convert("RGB")


def samples(image: Image.Image) -> list[Image.Image]:
    """Pair the Fast preview with native crops so resizing cannot hide texture loss."""
    parts = [preview(image)]
    if max(image.size) > 384:
        w, h = image.size
        for fraction in (0.25, 0.65):
            x, y = (int(max(0, n - 160) * fraction) for n in (w, h))
            parts.append(image.crop((x, y, min(w, x + 160), min(h, y + 160))).convert("RGB"))
    return parts


@dataclass
class Features:
    light: float
    spread: float
    cast: float
    noise: float
    edge: float
    clip: float


def features(parts: list[Image.Image]) -> Features:
    """Measure tone and clipping on the overview and noise and detail on the crops."""
    overall = analyze(parts[0])
    noise, edges = [], []
    for patch in parts[1:] or parts:
        noise.append(analyze(patch).noise if patch is not parts[0] else overall.noise)
        gray = cv2.GaussianBlur(np.asarray(patch.convert("L")), (5, 5), 1)
        dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
        dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
        edges.append(np.percentile(cv2.magnitude(dx, dy), 95))
    pixels = np.asarray(parts[0])
    return Features(
        overall.brightness,
        overall.high - overall.low,
        sum(map(abs, overall.cast)),
        float(np.mean(noise)),
        float(np.mean(edges)),
        float(np.mean((pixels <= 1) | (pixels >= 254))),
    )
