"""Estimate persistent scan casts from multiple luminance bands in CIELAB."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


def bands(preview: Image.Image) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    # Subsample for robust statistics without processing a full scan.
    rgb = np.asarray(preview)
    step = max(1, max(preview.size) // 128)
    lab = cv2.cvtColor(rgb[::step, ::step], cv2.COLOR_RGB2LAB).reshape(-1, 3)
    light = lab[:, 0]
    chroma = lab[:, 1:].astype(np.float32) - 128
    cuts = np.percentile(light, [5, 30, 70, 95])
    medians = np.array(
        [np.median(chroma[(light >= a) & (light <= b)], axis=0) for a, b in zip(cuts, cuts[1:])]
    )
    return cuts, medians, chroma


@dataclass
class Balance:
    centers: np.ndarray
    shifts: np.ndarray
    original: np.ndarray

    def improvement(self, preview: Image.Image) -> float:
        # Only reward reduced residual on axes where the original had evidence.
        """Measure how much of the original cast disappeared in a corrected preview."""
        current = bands(preview)[1]
        delta = (np.abs(self.original) - np.abs(current)) * (self.shifts != 0)
        return float(np.mean(delta.sum(axis=1)))

    def apply(self, image: Image.Image) -> Image.Image:
        """Apply the estimated luminance-dependent shifts to a crop or the full image."""
        lab = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2LAB)
        for axis in range(2):
            curve = np.interp(
                np.arange(256), [0, *self.centers, 255], [0, *self.shifts[:, axis], 0]
            )
            offset = cv2.LUT(lab[:, :, 0], np.rint(curve).astype(np.int16))
            lab[:, :, axis + 1] = cv2.subtract(lab[:, :, axis + 1], offset, dtype=cv2.CV_8U)
        return Image.fromarray(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB))


def estimate(preview: Image.Image) -> Balance | None:
    """Return a reusable correction for a persistent scan cast, or None if uncertain."""
    cuts, medians, chroma = bands(preview)
    if cuts[-1] - cuts[0] < 45 or min(np.diff(cuts)) < 2:
        return None
    # A dominant saturated object is poor evidence for the illuminant.
    if np.median(np.linalg.norm(chroma, axis=1)) > 45:
        return None
    shifts = np.zeros_like(medians)
    for axis in range(2):
        values = medians[:, axis]
        direction = np.sign(np.median(values))
        aligned = values * direction
        support = np.mean(chroma[:, axis] * direction > 2)
        # In low light, a blue veil can be concentrated in highlights.
        blue = (
            axis == 1 and direction < 0 and cuts[-1] < 180 and np.mean(chroma[:, axis] > 2) < 0.05
        )
        if support < (0.60 if blue else 0.70) or min(aligned) < -2:
            continue
        # Preserve sepia and golden light. Correct magenta only when it is
        # distinct from skin or warm paper, and blue with highlight support.
        if axis == 0:
            if min(aligned) < 4 or np.median(aligned) < 8:
                continue
            if direction > 0 and np.median(medians[:, 1]) > 2:
                continue
        elif direction >= 0 or aligned[-1] < 6 or max(aligned) < 10:
            continue
        strength = 0.8 if support >= 0.9 and min(aligned) >= 8 else 0.65
        shifts[:, axis] = direction * np.clip(aligned * strength, 0, 24)
    if not shifts.any():
        return None
    return Balance((cuts[1:] + cuts[:-1]) / 2, shifts, medians)
