"""Measure scans at several spatial scales and keep the same regions for validation."""

from dataclasses import asdict, dataclass
from pathlib import Path
from threading import local

import cv2
import numpy as np
from PIL import Image

_classifiers = local()


def overview(image, limit=960):
    scale = min(1, limit / max(image.size))
    size = tuple(max(1, round(v * scale)) for v in image.size)
    return np.asarray(image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2).convert("RGB"))


def faces(rgb):
    """Locate faces on-device. Discard landmarks, never infer identity."""
    h, w = rgb.shape[:2]
    if min(h, w) < 32:
        return []
    if not hasattr(_classifiers, "frontal"):
        model = Path(__file__).with_name("assets") / "yunet.onnx"
        _classifiers.frontal = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.72, 0.3, 200)
    detector = _classifiers.frontal
    detector.setInputSize((w, h))
    _, found = detector.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    boxes = []
    if found is not None:
        for x, y, a, b, *_ in found:
            x0, y0 = max(0, round(x)), max(0, round(y))
            dx, dy = min(w, round(x + a)) - x0, min(h, round(y + b)) - y0
            if min(dx, dy) >= 16:
                boxes.append((x0, y0, dx, dy))
    return sorted(boxes, key=lambda b: -b[2])[:24]


def face_mask(shape, boxes):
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


def native_boxes(y, size):
    """Find several low-structure and high-structure patches, without favouring borders."""
    w, h = size
    side = min(192, w, h)
    grad = cv2.GaussianBlur(y, (0, 0), 2.5)
    energy = cv2.magnitude(cv2.Sobel(grad, cv2.CV_32F, 1, 0), cv2.Sobel(grad, cv2.CV_32F, 0, 1))
    cells = []
    for x in np.linspace(0, w - side, min(9, max(1, w // side)), dtype=int):
        for t in np.linspace(0, h - side, min(8, max(1, h // side)), dtype=int):
            # Align to the original JPEG grid.
            a, b = int(x) // 8 * 8, int(t) // 8 * 8
            left, r = [round(i * y.shape[1] / w) for i in (a, a + side)]
            u, v = [round(i * y.shape[0] / h) for i in (b, b + side)]
            area = energy[u : max(u + 1, v), left : max(left + 1, r)]
            if area.size:
                cells.append((float(area.mean()), (a, b, a + side, b + side)))
    ordered = [box for _, box in sorted(cells)]
    return ordered[: min(7, max(1, len(ordered) // 3))], ordered[-4:]


def noise(patch):
    """Median high-pass magnitude. At reduced scales this also detects coarse grain."""
    y = patch.astype(np.float32)
    return float(np.median(np.abs(y - cv2.GaussianBlur(y, (0, 0), 1.25))) * 1.4826)


def grid_step(patch):
    # Excess discontinuity at 8-pixel block edges, in grey levels.
    if min(patch.shape) < 32:
        return 0.0
    values = []
    for axis in (patch, patch.T):
        delta = cv2.absdiff(axis[:, 1:], axis[:, :-1])
        offsets = [np.minimum(delta[:, k::8], 24).mean() for k in range(8)]
        values.append(offsets[7] - np.median(offsets[:7]))
    return float(np.mean(values))


def edge_strength(patch, sigma):
    y = cv2.GaussianBlur(patch.astype(np.float32), (0, 0), sigma)
    g = cv2.magnitude(cv2.Sobel(y, cv2.CV_32F, 1, 0), cv2.Sobel(y, cv2.CV_32F, 0, 1))
    return float(np.percentile(g, 97)) / 8


@dataclass
class Regions:
    flat: list
    texture: list
    faces: list


@dataclass
class Diagnostics:
    black: float
    median: float
    white: float
    fine: float
    medium: float
    coarse: float
    color_noise: float
    block: float
    detail: float
    softness: float
    color: float
    clip: float
    face_light: float | None
    face_span: float | None

    @property
    def grain(self):
        return max(self.fine, self.medium, self.coarse)

    def report(self):
        return {k: round(float(v), 4) if v is not None else None for k, v in asdict(self).items()}


def measure(image, rgb, regions):
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    low, mid, high = np.percentile(y, [0.5, 50, 99.5])
    chroma = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)[:, :, 1:].reshape(-1, 2)
    color = np.linalg.norm(chroma.std(axis=0))
    levels = []
    blocks = []
    for box in regions.flat:
        patch = np.asarray(image.crop(box).convert("RGB"))
        ycc = cv2.cvtColor(patch, cv2.COLOR_RGB2YCrCb)
        plane = ycc[:, :, 0]
        midband = cv2.pyrDown(plane)
        levels.append(
            [
                noise(plane),
                noise(midband),
                noise(cv2.pyrDown(midband)),
                max(noise(cv2.pyrDown(c)) for c in cv2.split(ycc)[1:]),
            ]
        )
        blocks.append(grid_step(plane))
    fine, medium, coarse, color_noise = np.percentile(levels, 60, axis=0)
    edges = []
    for box in regions.texture:
        plane = np.asarray(image.crop(box).convert("L"))
        edges.append([edge_strength(plane, s) for s in (1, 3)])
        blocks.append(grid_step(plane))
    detail, wide = np.median(edges, axis=0)
    ranges = []
    for x, t, w, h in regions.faces:
        patch = y[t + h // 6 : t + h * 5 // 6, x + w // 6 : x + w * 5 // 6]
        face_low, m, r = np.percentile(patch, [10, 50, 90])
        ranges.append((m, r - face_low))
    light, span = np.median(ranges, axis=0) if ranges else (None, None)
    return Diagnostics(
        low,
        mid,
        high,
        fine,
        medium,
        coarse,
        color_noise,
        max(0, float(np.median(blocks))),
        detail,
        float(np.clip((wide / max(1, detail) - 0.45) * 2.4, 0, 1)),
        color,
        np.mean((rgb <= 1) | (rgb >= 254)),
        light,
        span,
    )


def screen_periods(image, boxes):
    """Find a repeated print grid in multiple flat patches. Require both axes."""
    if len(boxes) < 3 or min(boxes[0][2] - boxes[0][0], boxes[0][3] - boxes[0][1]) < 128:
        return None
    spectra = []
    for box in boxes:
        y = np.asarray(image.crop(box).convert("L"), np.float32)
        window = cv2.createHanningWindow(y.shape[::-1], cv2.CV_32F)
        band = y - cv2.GaussianBlur(y, (0, 0), 2)
        spectra.append(np.abs(np.fft.fftshift(np.fft.fft2(band * window))))
    magnitude = np.median(spectra, axis=0)
    peaks = magnitude / (cv2.GaussianBlur(magnitude, (0, 0), 6) + 1)
    rates = []
    for mat in (peaks, peaks.T):
        h, w = mat.shape
        start = round(w * 0.05)
        # Exclude the 8-pixel JPEG grid.
        row = mat[h // 2 - 1 : h // 2 + 2, w // 2 + start : w // 2 + round(w * 0.17)].max(axis=0)
        peak = int(row.argmax())
        if row[peak] < 4.5 or abs(peak + start - w / 8) < 1.5:
            return None
        rates.append((peak + start) / w)
    return tuple(rates)
