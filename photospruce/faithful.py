"""Content-aware, non-generative restoration using OpenCV."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter


@dataclass(frozen=True)
class Settings:
    contrast: float
    sharpness: float
    shadows: float
    denoise: float
    correct_cast: bool = False


PRESETS = {
    "natural": Settings(0.20, 0.34, 0.35, 0.7),
    "restore": Settings(0.42, 0.44, 0.50, 0.95, True),
    "portrait": Settings(0.12, 0.18, 0.38, 0.75),
    "landscape": Settings(0.36, 0.54, 0.28, 0.65),
    "low-light": Settings(0.18, 0.22, 0.90, 1.25),
}


@dataclass(frozen=True)
class Analysis:
    brightness: float
    noise: float
    low: float
    high: float
    cast: tuple[float, float]


def analyze(image: Image.Image) -> Analysis:
    # Sample at native resolution so resizing doesn't hide sensor noise.
    rgb = np.asarray(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Robust high-pass noise estimate. Reject edges by taking the median.
    kernel = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float32)
    step = max(1, max(image.size) // 768)
    residual = cv2.filter2D(gray, cv2.CV_16S, kernel)[::step, ::step]
    noise = np.median(np.abs(residual)) / (6 * 0.6745)
    sample = rgb[::step, ::step]
    low, brightness, high = np.percentile(gray[::step, ::step], (1, 50, 99))
    # Only estimate a cast from near-neutral midtones spanning a range of
    # luminances. A dominant scene colour is poor evidence of a cast.
    lab = cv2.cvtColor(sample, cv2.COLOR_RGB2LAB).astype(np.float32)
    light = lab[..., 0]
    chroma = lab[..., 1:] - 128
    neutral = (np.linalg.norm(chroma, axis=2) < 13) & (light > 35) & (light < 225)
    cast = (0.0, 0.0)
    if neutral.mean() > 0.15 and np.std(light[neutral]) > 22:
        a, b = np.clip(np.median(chroma[neutral], axis=0), -6, 6)
        cast = (float(a), float(b))
    return Analysis(float(brightness), float(noise), float(low), float(high), cast)


def face_mask(image: Image.Image) -> Image.Image:
    """Return a soft protection mask for likely frontal faces."""
    small = image.convert("L")
    small.thumbnail((800, 800))
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = detector.detectMultiScale(np.asarray(small), 1.1, 5, minSize=(24, 24))
    mask = Image.new("L", small.size)
    draw = ImageDraw.Draw(mask)
    for x, y, w, h in faces:
        draw.ellipse((x - w * 0.15, y - h * 0.3, x + w * 1.15, y + h * 1.35), fill=255)
    return mask.filter(ImageFilter.GaussianBlur(max(small.size) / 90)).resize(image.size)


def faithful(image: Image.Image, preset: str = "natural") -> Image.Image:
    settings = PRESETS[preset]
    rgb = image.convert("RGB")
    stats = analyze(rgb)
    pixels = np.asarray(rgb)
    original = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    gray = original
    if stats.noise >= 3:
        h = min(16, stats.noise * settings.denoise)
        gray = cv2.fastNlMeansDenoising(gray, None, h, 7, 15)
    # Bounded tone curve with fixed black and white endpoints.
    x = np.arange(256, dtype=np.float32) / 255
    lift = settings.shadows * max(0, 1 - stats.brightness / 128)
    compress = max(0, (stats.brightness - 170) / 100)
    curve = x + x * (1 - x) * (lift * (1 - x) - compress * x)
    tone = cv2.LUT(gray, np.rint(curve * 255).astype(np.uint8))
    spread = stats.high - stats.low
    if spread > 10 and min(image.size) >= 64:
        local = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(tone)
        weight = settings.contrast * (1 - spread / 340)
        tone = cv2.addWeighted(tone, 1 - weight, local, weight, 0)
    # Sharpen real edges while limiting halos and suppressing noisy details.
    detail = cv2.subtract(tone, cv2.GaussianBlur(tone, (0, 0), 1.2), dtype=cv2.CV_16S)
    detail[np.abs(detail) < max(2, stats.noise * 0.8)] = 0
    sharp = cv2.addWeighted(
        tone, 1, np.clip(detail, -18, 18), settings.sharpness, 0, dtype=cv2.CV_8U
    )
    if settings.correct_cast and stats.cast != (0, 0):
        lab = cv2.cvtColor(pixels, cv2.COLOR_RGB2LAB)
        for channel, offset in enumerate(stats.cast, 1):
            lab[..., channel] = cv2.subtract(lab[..., channel], round(offset * 0.6))
        pixels = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    # Apply equal luminance deltas to RGB to leave saturated colours intact.
    delta = cv2.subtract(sharp, original, dtype=cv2.CV_16S)
    out = np.empty_like(pixels)
    for c in range(3):
        out[..., c] = cv2.add(pixels[..., c], delta, dtype=cv2.CV_8U)
    result = Image.fromarray(out)
    if preset == "portrait":
        result = Image.composite(Image.blend(rgb, result, 0.45), result, face_mask(rgb))
    return result
