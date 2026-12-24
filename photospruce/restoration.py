"""Bounded local restoration. No generative reconstruction or replacement of faces."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .diagnostics import Diagnostics, face_mask


@dataclass
class Plan:
    strength: float
    haze: float
    denoise: float
    deblock: float
    sharpen: float
    vibrance: float
    monochrome: bool


def unit(x):
    return np.clip(x, 0, 1)


def flat_noise(d):
    # When the robust tonal span is mostly noise, stretching it magnifies the defect.
    return d.white - d.black < min(65, 15 * d.grain)


def plan_for(d: Diagnostics, correction, dehaze):
    strong = correction == "aggressive"
    strength = 1.0 if strong else 0.63
    # Raised black level is evidence of veiling glare, but also of white paper
    # and high-key scenes. Suppress automatic correction for those.
    haze = (
        unit((d.black - 14) / 46)
        * unit((215 - d.median) / 55)
        * unit((d.white - d.black - 35) / 55)
    )
    if dehaze == "off" or flat_noise(d):
        haze = 0
    if dehaze == "on":
        haze = 1
    mono = bool(d.color < 7.3)
    grain = unit((max(d.grain, d.color_noise * 2) - 0.65) / 3)
    blocking = unit((d.block - 0.24) / 0.83)
    return Plan(
        strength,
        float(haze * strength),
        float((0.82 if strong else 0.61) * grain),
        float(blocking * strength),
        float(strength * (0.38 + 1.10 * d.softness)),
        0 if mono else float(strength * (0.14 + 0.4 * unit((22 - d.color) / 13))),
        mono,
    )


def channel_offsets(rgb, y, d, plan):
    """Estimate dark and bright stain separately, protecting monochrome/sepia."""
    if plan.monochrome:
        return np.zeros((256, 3), np.float32)
    a = rgb[::4, ::4].astype(np.float32)
    light = y[::4, ::4]
    p, q = np.percentile(light, [8, 94])
    c = a - light[:, :, None]
    dark = np.median(c[light <= p], axis=0)
    bright = np.median(c[light >= q], axis=0)
    # Neutralise only a fraction of offsets. Deep-black channels and warm
    # highlights carry little reliable evidence of the illuminant.
    dark = np.clip(dark, -23, 23) * unit((d.black - 3) / 26)
    # Detect a magenta stain on the scan rather than assuming the brightest
    # pixels or skin should be neutral. Avoid correcting intentional warm scenes.
    middle = np.median(c, axis=(0, 1))
    magenta = min(-middle[1], -dark[1] + 2, middle[0])
    if magenta >= 3 and middle[2] > -7 and bright[2] < 12 and dark[2] >= 0:
        stain = min(9, magenta + 1) * np.array([0.7, -0.6, 1.25])
        bright = 0.35 * bright + 1.5 * stain
        dark = 0.75 * dark + 0.5 * stain
    bright = np.clip(bright, -22, 22) * (0.35 if bright[2] < 0 else 0.68)
    t = unit((np.arange(256) - p) / max(1, q - p))[:, None]
    return (plan.strength * 0.84 * ((1 - t) * dark + t * bright)).astype(np.float32)


def tone_curve(d, plan):
    lo, hi = d.black, d.white
    # Soft toe and shoulder leave space for detail beyond the measured percentiles.
    black = min(max(0, lo - 6) * 0.8, 51) * plan.haze
    white = min(max(0, 244 - hi) * 0.78, 55) * plan.strength * unit((hi - lo) / 65)
    x = np.arange(256, dtype=np.float32)
    if hi - lo < 12 or flat_noise(d):
        return x
    curve = np.interp(
        x, [0, max(1, lo), min(254, hi), 255], [0, max(1, lo - black), min(254, hi + white), 255]
    )
    # Dark slides often have detail squeezed into a narrow midtone range.
    lift = unit((119 - d.median) / 51) * unit((213 - hi) / 65) * plan.strength
    curve += lift * 47 * np.sin(np.pi * curve / 255) ** 0.72
    return curve.astype(np.float32)


def regional_map(rgb, regions, d, plan):
    """Large-radius illumination, local contrast and face adjustments on the overview."""
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    if flat_noise(d) and not plan.haze:
        return np.zeros((*y.shape, 2), np.float32)
    radius = max(2, min(y.shape) / 38)
    base = cv2.GaussianBlur(y, (0, 0), radius)
    fine = cv2.GaussianBlur(y, (0, 0), 1.4)
    mask = face_mask(y.shape, regions.faces)
    # Compress strong backlighting without amplifying noise in featureless black areas.
    backlight = unit((d.white - 210) / 28) * unit((d.median - 98) / 50)
    exposure = backlight * 28 * unit((150 - base) / 70) * unit((y - 4) / 40)
    # Contrast on the scale of facial features and folds, not individual noise pixels.
    contrast = np.clip(fine - base, -34, 34) * (0.16 + 0.14 * mask)
    # Local dark channel complements global black recovery. Smooth the veil so
    # tree branches, hair and dust cannot produce sharp boundaries in the map.
    dark = rgb.min(axis=2).astype(np.float32)
    k = max(3, round(radius)) | 1
    veil = cv2.GaussianBlur(cv2.erode(dark, np.ones((k, k), np.uint8)), (0, 0), radius)
    remove = plan.haze * np.clip((veil - d.black) * 0.15, 0, 12) * unit((205 - base) / 75)
    # Apply each detected face's own exposure correction with a broad feather.
    change = np.zeros_like(y)
    for x, t, w, h in regions.faces:
        light = np.median(y[t + h // 6 : t + h * 5 // 6, x + w // 6 : x + w * 5 // 6])
        correction = 0.53 * max(0, 112 - light) - 0.79 * max(0, light - 161)
        correction = np.clip(correction, -42, 25)
        if correction:
            local = face_mask(y.shape, [(x, t, w, h)])
            change += local * correction
    amount = plan.strength * (exposure + contrast + np.clip(change, -42, 25)) - remove
    return np.dstack([amount, mask]).astype(np.float32)


def expand(array, box, size):
    """Resample in global coordinates, including the halo of a processing tile."""
    left, t, r, b = box
    w, h = size
    x = ((np.arange(left, r, dtype=np.float32) + 0.5) * array.shape[1] / w) - 0.5
    y = ((np.arange(t, b, dtype=np.float32) + 0.5) * array.shape[0] / h) - 0.5
    return cv2.remap(array, *np.meshgrid(x, y), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def deblock(src, strength):
    arr = src.astype(np.float32)
    for a in (arr, arr.transpose(1, 0, 2)):
        stop = a.shape[1] - 1
        if stop <= 8:
            continue
        left = a[:, 7 : stop - 1 : 8]
        right = a[:, 8:stop:8]
        step = right - left
        side = np.abs(left - a[:, 6 : stop - 2 : 8]) + np.abs(right - a[:, 9 : stop + 1 : 8])
        adjust = np.sign(step) * np.maximum(0, np.abs(step) - 0.6 * side)
        adjust *= unit((25 - np.abs(step)) / 15) * 0.37 * strength
        left += adjust
        right -= adjust
    return np.rint(arr).astype(np.uint8)


def clean_tile(src, pred, d, plan):
    """Blend heavily in flat regions and lightly along genuine edges."""
    y = cv2.cvtColor(src, cv2.COLOR_RGB2GRAY)
    # Speckled paper can have more contrast at a two-pixel scale than
    # at native resolution. Suppress these dots before recovering detail.
    textured = d.medium > 4.5 and d.medium > 0.85 * d.fine
    sigma = 3.6 if textured else 1.1 + 1.7 * unit(d.coarse / max(1, d.fine))
    low = cv2.GaussianBlur(y, (0, 0), sigma)
    dx = cv2.Sobel(low, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(low, cv2.CV_32F, 0, 1)
    threshold = float(1.5 + 0.64 * min(d.grain, 10))
    edges = unit((cv2.magnitude(dx, dy) / 8 - 0.25 * threshold) / (1.5 * threshold))
    edges = cv2.GaussianBlur(edges, (0, 0), 1.5)
    # A small edge-selective pass attenuates only discontinuities at
    # JPEG block boundaries that exceed both neighbouring differences.
    if plan.deblock:
        src = deblock(src, plan.deblock)
    # Edge-limited smoothing for block boundaries and the non-neural fallback.
    smooth = cv2.GaussianBlur(src, (0, 0), sigma if pred is None else 1.0)
    delta = smooth.astype(np.float32) - src
    blend = (plan.denoise if pred is None else 0) + 0.54 * plan.deblock
    arr = (
        src.astype(np.float32)
        + np.clip(delta, -12, 12) * (min(0.88, blend) * (1 - 0.85 * edges))[:, :, None]
    )
    if pred is not None:
        # Preserve native high-frequency information around edges. The model
        # supplies a bounded residual, never the full-size output itself.
        limit = min(56, 18 + 4 * d.grain)
        weight = plan.denoise * (1 - 0.62 * edges)
        arr += np.clip(pred.astype(np.float32) - src, -limit, limit) * weight[:, :, None]
    # Don't put the full contrast expansion back into the grain.
    extra = float(unit((d.grain - 1.6) / 3) * (0.16 + 0.19 * plan.haze))
    if textured:
        extra = 0.51 if plan.strength < 1 else 0.68
    if extra or plan.haze > 0.45:
        flat = cv2.GaussianBlur(arr, (0, 0), sigma)
        amount = np.maximum(extra, plan.haze * 0.35 * unit((98 - low.astype(np.float32)) / 40))
        arr += np.clip(flat - arr, -38, 38) * (amount * (1 - 0.98 * edges))[:, :, None]
    return arr.astype(np.float32, copy=False), edges


def finish_tile(arr, edges, regional, curve, offset, plan):
    y = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    index = np.rint(y).clip(0, 255).astype(np.uint8)
    chroma = arr - y[:, :, None]
    bias = offset[index]
    # Do not invert local colours to compensate for a cast detected elsewhere.
    chroma -= (
        bias
        * (0.28 + 0.72 * unit(np.sum(chroma * bias, axis=2) / (np.sum(bias * bias, axis=2) + 1)))[
            :, :, None
        ]
    )
    change, face = cv2.split(regional)
    # Suppress isolated chroma noise before applying selective vibrance.
    if not plan.monochrome:
        radius = 0.9 + 1.5 * plan.denoise
        softened = cv2.GaussianBlur(chroma, (0, 0), radius)
        chroma += (softened - chroma) * (
            (0.16 + 0.68 * plan.denoise + 0.16 * plan.deblock) * (1 - 0.7 * edges)
        )[:, :, None]
        vivid = unit(1 - np.max(np.abs(chroma), axis=2) / 90)
        chroma *= 1 + (plan.vibrance * vivid * (1 - 0.88 * face))[:, :, None]
    # A restrained two-band unsharp mask. Real edges get more gain than flat
    # backgrounds. A local envelope limits ringing at abrupt transitions.
    detail = 0.53 * (y - cv2.GaussianBlur(y, (0, 0), 1.25)) + 0.47 * (
        y - cv2.GaussianBlur(y, (0, 0), 3.6)
    )
    sharp = plan.sharpen * edges * np.clip(detail, -15, 15) * (1 + 0.12 * face)
    kernel = np.ones((7, 7), np.uint8)
    sharp = np.clip(sharp, cv2.erode(y, kernel) - y - 2, cv2.dilate(y, kernel) - y + 2)
    tone = curve[index] + change + sharp
    # Smoothly compress the last few levels at each gamut boundary.
    rgb = tone[:, :, None] + chroma
    under = np.minimum(rgb - 8, 0)
    over = np.maximum(rgb - 247, 0)
    rgb = np.clip(rgb, 8, 247) + under / (1 - under / 8) + over / (1 + over / 8)
    return np.rint(rgb).astype(np.uint8)


def descreen(arr, rates, strength):
    """Remove a narrow band around each print frequency and its harmonics."""
    t = np.arange(-24, 25, dtype=np.float32)
    g = cv2.getGaussianKernel(len(t), 7.5, cv2.CV_32F).ravel()

    def kernel(f):
        result = g * 2 * (np.cos(2 * np.pi * f * t) + 0.54 * np.cos(4 * np.pi * f * t))
        # A uniform field must retain its exact brightness.
        return result - result.sum() * g

    x, y = map(kernel, rates)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    dots = cv2.sepFilter2D(gray, -1, x, y + g) + cv2.sepFilter2D(gray, -1, g, y)
    return arr - (strength * np.clip(dots, -30, 30))[:, :, None]


def restore(image, small, regions, d, plan, pred, screen=None, balance=None):
    """Render at input resolution in bounded, overlapping tiles."""
    w, h = image.size
    result = Image.new("RGB", image.size)
    field = regional_map(small, regions, d, plan)
    offset = channel_offsets(small, cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), d, plan)
    curve = tone_curve(d, plan)
    step = 896
    halo = 64 if screen else 32
    for top in range(0, h, step):
        for left in range(0, w, step):
            right, bottom = min(w, left + step), min(h, top + step)
            box = (
                max(0, left - halo),
                max(0, top - halo),
                min(w, right + halo),
                min(h, bottom + halo),
            )
            source = np.asarray(image.crop(box).convert("RGB"))
            regional = expand(field, box, image.size)
            clean = expand(pred, box, image.size) if pred is not None else None
            arr, edges = clean_tile(source, clean, d, plan)
            if screen:
                arr = descreen(arr, screen, 0.72 + 0.23 * plan.strength)
            tile = finish_tile(arr, edges, regional, curve, offset, plan)
            x, y = left - box[0], top - box[1]
            piece = Image.fromarray(tile[y : y + bottom - top, x : x + right - left])
            if balance:
                # The RGB correction has already removed part of the stain.
                piece = Image.blend(piece, balance.apply(piece), 0.9 - 0.2 * plan.strength)
            result.paste(piece, (left, top))
    return result
