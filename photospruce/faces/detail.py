"""Recover supported facial contrast and check appearance in fixed source boxes."""

import cv2
import numpy as np
from PIL import Image

# Heuristic floor for the least compatible observed region, not an identity probability.
MIN_COMPATIBILITY = 0.85
REVIEW_COMPATIBILITY = 0.92
FACE_RISK = "facial structure changed"


def detail_map(rgb: np.ndarray, boxes, native_size: tuple[int, int], grain: float):
    """Bounded luminance corrections in overview coordinates. No feature synthesis."""
    height, width = rgb.shape[:2]
    change = np.zeros((height, width), np.float32)
    count = 0
    for x, y, w, h in boxes:
        patch = rgb[y : y + h, x : x + w].astype(np.float32)
        light = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
        center = light[h // 6 : 5 * h // 6, w // 6 : 5 * w // 6]
        native = min(w * native_size[0] / width, h * native_size[1] / height)
        small = np.clip((160 - native) / 96, 0, 1)
        bright = np.clip((np.percentile(center, 75) - 195) / 42, 0, 1)
        if not (small or bright):
            continue

        # In bright areas a clipped red channel can hide real structure still
        # visible in green or blue. Borrow only local contrast, never their tint.
        fine = cv2.GaussianBlur(patch, (0, 0), 0.7)
        base = cv2.GaussianBlur(fine, (0, 0), max(1.5, min(w, h) / 24))
        band = fine - base
        luma = cv2.cvtColor(band, cv2.COLOR_RGB2GRAY)
        headroom = np.clip((254 - fine) / 18, 0, 1)
        residual = (band * headroom).sum(axis=2) / np.maximum(1, headroom.sum(axis=2))
        highlights = bright * np.clip((light - 160) / 54, 0, 1)
        signal = luma + highlights * np.clip(residual - luma, -6, 6)
        # Suppress noise and never draw into fully clipped white pixels.
        floor = 0.65 + 0.38 * min(grain, 9)
        detail = np.sign(signal) * np.maximum(np.abs(signal) - floor, 0)
        delta = np.clip(detail * (0.56 * small + 0.95 * highlights), -14, 11)
        delta *= np.clip((254 - patch.min(axis=2)) / 8, 0, 1)
        j, i = np.ogrid[:h, :w]
        radius = ((i + 0.5) / w - 0.5) ** 2 + ((j + 0.5) / h - 0.5) ** 2
        delta *= np.clip((0.25 - radius) * 7, 0, 1)
        if np.max(np.abs(delta)) < 1:
            continue
        count += 1
        area = change[y : y + h, x : x + w]
        # Overlapping detections must not double the correction.
        np.copyto(area, delta, where=np.abs(delta) > np.abs(area))
    return change, count


def _gradients(light: np.ndarray, sigma: float) -> np.ndarray:
    blurred = cv2.GaussianBlur(light, (0, 0), sigma)
    return np.stack(
        [cv2.Sobel(blurred, cv2.CV_32F, dx, 1 - dx, scale=1 / 8) for dx in (0, 1)], axis=-1
    )


def _structure(a: np.ndarray, b: np.ndarray) -> float | None:
    """Compare signed gradients in place, tolerating changes in exposure and moderate gain."""
    ea, eb = float(np.mean(a * a)), float(np.mean(b * b))
    if ea < 0.25:
        # There is no structure to verify. Penalize invented high-contrast detail.
        return 0.0 if eb > 4 else None
    if eb == 0:
        return 0.0
    alignment = float(np.mean(a * b)) / (ea * eb) ** 0.5
    gain = (eb / ea) ** 0.5
    return max(0.0, min(1.0, alignment, gain / 0.60, 2.5 / gain))


def _match(source: np.ndarray, edited: np.ndarray) -> float | None:
    """Check the central face and overlapping subregions so a single feature matters."""
    a, b = [cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY) for patch in (source, edited)]
    h, w = a.shape
    scores = []
    # Ignore the box edges, where a new background can dominate a small face.
    for sigma in (0.85, 1.8):
        ga, gb = _gradients(a, sigma), _gradients(b, sigma)
        for i, j in ((1, 1), (4, 1), (1, 4), (4, 4)):
            region = np.s_[h * j // 10 : h * (j + 5) // 10, w * i // 10 : w * (i + 5) // 10]
            score = _structure(ga[region], gb[region])
            if score is not None:
                scores.append(score)
    # Catch new markings entirely inside a featureless, blown-out area.
    white = cv2.erode((source.min(axis=2) >= 253).astype(np.uint8), np.ones((5, 5), np.uint8))
    if white.any():
        highpass = b - cv2.GaussianBlur(b, (0, 0), 1.5)
        if np.max(np.abs(highpass[white != 0])) > 12:
            return 0.0
    # Modest colour balancing is expected. A large change in facial colour is not.
    chroma = (edited - b[..., None]) - (source - a[..., None])
    drift = float(np.median(np.linalg.norm(chroma, axis=2)))
    if drift > 24:
        scores.append(24 / drift)
    return min(scores) if scores else None


def compatibility(
    original: Image.Image, candidate: Image.Image, boxes, overview_size: tuple[int, int]
) -> float | None:
    """Worst local agreement over all source faces. No crops or coordinates are logged."""
    scores = []
    for x, y, w, h in boxes:
        # Use the same field of view even if the output is 2× or detection would fail.
        sx, sy = candidate.width / overview_size[0], candidate.height / overview_size[1]
        ratio = min(1, 192 / max(w * sx, h * sy))
        size = (max(1, round(w * sx * ratio)), max(1, round(h * sy * ratio)))

        def sample(image):
            u, v = image.width / overview_size[0], image.height / overview_size[1]
            box = (x * u, y * v, min(image.width, (x + w) * u), min(image.height, (y + h) * v))
            crop = image.resize(size, Image.Resampling.BICUBIC, box=box)
            return np.asarray(crop.convert("RGB"), np.float32)

        source = sample(original)
        score = _match(source, source if original is candidate else sample(candidate))
        if score is not None:
            scores.append(score)
    return round(min(scores), 5) if scores else None
