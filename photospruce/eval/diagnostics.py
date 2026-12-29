"""Measure scans at several spatial scales and keep the same regions for validation."""

from dataclasses import asdict, dataclass

import cv2
import numpy as np
from PIL import Image

from ..faces.detail import compatibility

Box = tuple[int, int, int, int]


def overview(image: Image.Image, limit: int = 960) -> np.ndarray:
    """Make a bounded RGB array for regional measurements and face detection."""
    scale = min(1, limit / max(image.size))
    size = [max(1, round(v * scale)) for v in image.size]
    return np.asarray(image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2).convert("RGB"))


def native_boxes(y: np.ndarray, size: tuple[int, int]) -> tuple[list[Box], list[Box]]:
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


def noise(patch: np.ndarray) -> float:
    """Median high-pass magnitude. At reduced scales this also detects coarse grain."""
    y = patch.astype(np.float32)
    return float(np.median(np.abs(y - cv2.GaussianBlur(y, (0, 0), 1.25))) * 1.4826)


def grid_step(patch: np.ndarray) -> float:
    # Excess discontinuity at 8-pixel block edges, in grey levels.
    if min(patch.shape) < 32:
        return 0.0
    values = []
    for axis in (patch, patch.T):
        delta = cv2.absdiff(axis[:, 1:], axis[:, :-1])
        offsets = [np.minimum(delta[:, k::8], 24).mean() for k in range(8)]
        values.append(offsets[7] - np.median(offsets[:7]))
    return float(np.mean(values))


def edge_strength(patch: np.ndarray, sigma: float) -> float:
    y = cv2.GaussianBlur(patch.astype(np.float32), (0, 0), sigma)
    g = cv2.magnitude(cv2.Sobel(y, cv2.CV_32F, 1, 0), cv2.Sobel(y, cv2.CV_32F, 0, 1))
    return float(np.percentile(g, 97)) / 8


@dataclass
class Regions:
    flat: list[Box]
    texture: list[Box]
    faces: list[Box]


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
    face_compatibility: float | None = None
    face_detail: float | None = None

    @property
    def grain(self) -> float:
        return max(self.fine, self.medium, self.coarse)

    def report(self) -> dict[str, float | None]:
        return {k: round(float(v), 4) if v is not None else None for k, v in asdict(self).items()}


def measure(
    image: Image.Image, rgb: np.ndarray, regions: Regions, *, original: Image.Image | None = None
) -> Diagnostics:
    """Use the same overview and native crop locations before and after restoration."""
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
    face_details = []
    for x, t, w, h in regions.faces:
        patch = y[t + h // 6 : t + h * 5 // 6, x + w // 6 : x + w * 5 // 6]
        face_low, m, r = np.percentile(patch, [10, 50, 90])
        ranges.append((m, r - face_low))
        face_details.append(edge_strength(patch, 1))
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
        compatibility(
            original if original is not None else image,
            image,
            regions.faces,
            (y.shape[1], y.shape[0]),
        ),
        float(np.mean(face_details)) if face_details else None,
    )


def screen_periods(image: Image.Image, boxes: list[Box]) -> tuple[float, float] | None:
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


def preview(image: Image.Image) -> Image.Image:
    """Build the 384-pixel RGB preview used for colour estimation and review."""
    if max(image.size) <= 384:
        return image.convert("RGB")
    size = [max(1, round(n * 384 / max(image.size))) for n in image.size]
    return image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2).convert("RGB")
