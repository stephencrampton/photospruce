"""Colour corrections for presets and regional restoration."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from ..eval.diagnostics import Diagnostics
    from ..image.restoration import Plan


def neutral_cast(sample: np.ndarray) -> tuple[float, float]:
    """Estimate a small LAB offset from near-neutral midtones in an RGB sample."""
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
    return cast


def correct_cast(pixels: np.ndarray, cast: tuple[float, float]) -> np.ndarray:
    """Remove a fraction of the measured LAB cast from an RGB array."""
    lab = cv2.cvtColor(pixels, cv2.COLOR_RGB2LAB)
    for channel, offset in enumerate(cast, 1):
        # OpenCV accepts scalar operands, though its stubs only list matrices.
        lab[..., channel] = cv2.subtract(lab[..., channel], round(offset * 0.6))  # ty: ignore[no-matching-overload]
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def blue_loss_offsets(light: np.ndarray, chroma: np.ndarray) -> np.ndarray | None:
    """Estimate a strong yellow stain only when blue is nearly absent in the darks."""
    blue = chroma[..., 2]
    if light.size < 512 or np.mean((light > 32) & (light + blue < 10)) < 0.25:
        return None
    # Require evidence beyond the darks, including bright paper or fabric.
    # A warm subject against a neutral background is insufficient.
    bright = light >= 205
    if bright.mean() < 0.02 or np.mean(blue < -16) < 0.90:
        return None
    # Neither neutral whites nor saturated yellow lights confirm a stain.
    if not -55 <= np.median(blue[bright]) <= -12:
        return None
    # Require a spread of red tones in the shadows, unlike uniform sepia.
    dark = (light >= 40) & (light < 96)
    if dark.mean() < 0.10 or np.ptp(np.percentile(chroma[dark, 0], [10, 90])) < 16:
        return None

    # Follow the blue deficit across tones. Estimate red only from dark and
    # bright samples so skin in the midtones does not set the white point.
    levels = np.arange(256)
    centers = []
    deficits = []
    for start in range(32, 256, 32):
        band = (light >= start) & (light < start + 32)
        if band.mean() >= 0.01:
            centers.append(np.median(light[band]))
            # Favour less-yellow samples to retain some of the scene's warmth.
            deficits.append(np.clip(-np.percentile(blue[band], 65), 0, 90))
    b = -np.interp(levels, [0, *centers, 255], [0, *deficits, 0])
    r = np.interp(
        levels,
        [0, np.median(light[dark]), np.median(light[bright]), 255],
        [
            0,
            np.clip(np.median(chroma[dark, 0]), 0, 30),
            np.clip(np.median(chroma[bright, 0]), 0, 20),
            0,
        ],
    )
    # Keep luminance unchanged. Local colour agreement is checked in finish_tile.
    g = -(0.299 * r + 0.114 * b) / 0.587
    return np.column_stack((r, g, b)).astype(np.float32)


def channel_offsets(rgb: np.ndarray, y: np.ndarray, d: Diagnostics, plan: Plan) -> np.ndarray:
    """Estimate dark and bright stain separately, protecting monochrome/sepia."""
    if plan.monochrome:
        return np.zeros((256, 3), np.float32)
    a = rgb[::4, ::4].astype(np.float32)
    light = y[::4, ::4]
    c = a - light[:, :, None]
    loss = blue_loss_offsets(light, c)
    if loss is not None:
        return loss * (0.92 * plan.strength)
    p, q = np.percentile(light, [8, 94])
    dark = np.median(c[light <= p], axis=0)
    bright = np.median(c[light >= q], axis=0)
    # Neutralise only a fraction of offsets. Deep-black channels and warm
    # highlights carry little reliable evidence of the illuminant.
    dark = np.clip(dark, -23, 23) * np.clip((d.black - 3) / 26, 0, 1)
    # Detect a magenta stain on the scan rather than assuming the brightest
    # pixels or skin should be neutral. Avoid correcting intentional warm scenes.
    middle = np.median(c, axis=(0, 1))
    magenta = min(-middle[1], -dark[1] + 2, middle[0])
    if magenta >= 3 and middle[2] > -7 and bright[2] < 12 and dark[2] >= 0:
        stain = min(9, magenta + 1) * np.array([0.7, -0.6, 1.25])
        bright = 0.35 * bright + 1.5 * stain
        dark = 0.75 * dark + 0.5 * stain
    bright = np.clip(bright, -22, 22) * (0.35 if bright[2] < 0 else 0.68)
    t = np.clip((np.arange(256) - p) / max(1, q - p), 0, 1)[:, None]
    return (plan.strength * 0.84 * ((1 - t) * dark + t * bright)).astype(np.float32)
