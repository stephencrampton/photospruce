"""Bounded local restoration. No generative reconstruction or replacement of faces."""

from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image

from ..color.cast import channel_offsets
from ..faces import regional_mask
from ..faces.detail import detail_map
from . import accelerate

if TYPE_CHECKING:
    from ..color.balance import Balance
    from ..eval.diagnostics import Box, Diagnostics, Regions

MAX_SHADOW_LIFT = 22.0


@dataclass(frozen=True)
class Lighting:
    brightness: int = 0
    shadows: int = 0
    highlights: int = 0

    def __post_init__(self):
        if not all(-100 <= v <= 100 for v in (self.brightness, self.shadows, self.highlights)):
            raise ValueError("Lighting adjustments must be between -100 and 100.")

    def apply(self, curve: np.ndarray) -> np.ndarray:
        """Adjust luminance while keeping black, white and the order of tones."""
        if self == Lighting():
            return curve
        # A smooth midtone shift followed by two independent half-range
        # curves. Each has a maximum slope change below 1 even at full scale.
        x = unit(curve / 255)
        x = x + (self.brightness / 100) * 0.6 * x * (1 - x)
        band = np.where(x < 0.5, self.shadows, self.highlights)
        return (255 * x + 0.24 * band * np.sin(2 * np.pi * x) ** 2).astype(np.float32)


@dataclass
class Plan:
    strength: float
    haze: float
    denoise: float
    deblock: float
    sharpen: float
    vibrance: float
    monochrome: bool
    shadow_lift: float = 0.0
    lighting: Lighting = Lighting()
    preserve_detail: bool = False


def unit(x):
    return np.clip(x, 0, 1)


def flat_noise(d: Diagnostics) -> bool:
    # When the robust tonal span is mostly noise, stretching it magnifies the defect.
    return d.white - d.black < min(65, 15 * d.grain)


def plan_for(d: Diagnostics, correction: str, dehaze: str) -> Plan:
    """Turn scan diagnostics and the requested correction level into filter strengths."""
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
    # Bright reflections can prevent the normal low-light lift even when most
    # of a scan is dark. Require shadow separation above the measured noise.
    shadows = (
        unit((108 - d.median) / 40)
        * unit((d.white - 205) / 32)
        * unit((d.median - d.black - max(6, 3 * d.grain)) / 22)
    )
    plan = Plan(
        strength,
        float(haze * strength),
        float((0.82 if strong else 0.61) * grain),
        float(blocking * strength),
        float(strength * ((0.58 if strong else 0.38) + 1.10 * d.softness)),
        0
        if mono
        else float(strength * ((0.36 if strong else 0.14) + 0.4 * unit((22 - d.color) / 13))),
        mono,
        float(MAX_SHADOW_LIFT * strength * shadows),
    )
    if correction == "detail":
        plan.preserve_detail = True
        plan.denoise *= 0.3
        plan.deblock *= 0.5
        plan.sharpen = min(plan.sharpen, 0.35)
    return plan


def tone_curve(d: Diagnostics, plan: Plan) -> np.ndarray:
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
    if plan.strength == 1:
        # S-curve with fixed black/white endpoints. Spare lifted shadows on dark scans.
        amount = 9 * unit((hi - lo) / 105)
        curve -= amount * np.sin(2 * np.pi * curve / 255) * (1 - 0.75 * lift)
    if plan.shadow_lift:
        # Smooth peak at level 64. Leave black and highlights above 192 fixed.
        t = unit(curve / 192)
        curve += plan.shadow_lift * (6.75 * t * (1 - t) ** 2) ** 2
    return curve.astype(np.float32)


def regional_map(rgb: np.ndarray, regions: Regions, d: Diagnostics, plan: Plan) -> np.ndarray:
    """Large-radius illumination, local contrast and face adjustments on the overview."""
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    if flat_noise(d) and not plan.haze:
        return np.zeros((*y.shape, 2), np.float32)
    radius = max(2, min(y.shape) / 38)
    base = cv2.GaussianBlur(y, (0, 0), radius)
    fine = cv2.GaussianBlur(y, (0, 0), 1.4)
    mask = regional_mask(y.shape, regions.faces)
    # Compress strong backlighting without amplifying noise in featureless black areas.
    backlight = unit((d.white - 210) / 28) * unit((d.median - 98) / 50)
    exposure = backlight * 28 * unit((150 - base) / 70) * unit((y - 4) / 40)
    # Contrast on the scale of facial features and folds, not individual noise pixels.
    contrast = np.clip(fine - base, -34, 34) * (
        0.28 + 0.06 * mask if plan.strength == 1 else 0.16 + 0.14 * mask
    )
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
            local = regional_mask(y.shape, [(x, t, w, h)])
            change += local * correction
    amount = plan.strength * (exposure + contrast + np.clip(change, -42, 25)) - remove
    return np.dstack([amount, mask]).astype(np.float32)


def expand(array: np.ndarray, box: Box, size: tuple[int, int]) -> np.ndarray:
    """Resample in global coordinates, including the halo of a processing tile."""
    left, t, r, b = box
    w, h = size
    x = ((np.arange(left, r, dtype=np.float32) + 0.5) * array.shape[1] / w) - 0.5
    y = ((np.arange(t, b, dtype=np.float32) + 0.5) * array.shape[0] / h) - 0.5
    return cv2.remap(array, *np.meshgrid(x, y), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def deblock(src: np.ndarray, strength: float) -> np.ndarray:
    """Reduce visible eight-pixel grid steps without smoothing genuine edges."""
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


def shadow_smoothing(d: Diagnostics, plan: Plan, pred: np.ndarray | None) -> float:
    """Scale the extra local pass with the lift and grain, skipping neural guides."""
    if pred is not None or not plan.shadow_lift:
        return 0.0
    return float(plan.shadow_lift / MAX_SHADOW_LIFT * unit((d.grain - 0.8) / 1.4))


def fine_edges(y: np.ndarray, grain: float) -> np.ndarray:
    """Find narrow, aligned strokes that disappear in the broad edge detector."""
    # Local gradient directions agree along a blade of grass, even on
    # opposite sides of it. Random grain has little directional agreement.
    dx = cv2.Sobel(y, cv2.CV_32F, 1, 0, scale=0.125)
    dy = cv2.Sobel(y, cv2.CV_32F, 0, 1, scale=0.125)
    xx = cv2.blur(dx * dx, (7, 7))
    yy = cv2.blur(dy * dy, (7, 7))
    xy = cv2.blur(dx * dy, (7, 7))
    energy = xx + yy
    coherence = cv2.magnitude(xx - yy, 2 * xy) / (energy + 1)
    threshold = max(2, min(8, grain * 0.75))
    return unit((coherence - 0.42) / 0.4) * unit(energy / threshold**2 - 0.5)


def clean_tile(
    src: np.ndarray, pred: np.ndarray | None, d: Diagnostics, plan: Plan
) -> tuple[np.ndarray, np.ndarray]:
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
    # Protect native strokes from smoothing without sharpening them as well.
    sharp_edges = edges
    if plan.strength < 1 and (plan.denoise or textured or plan.preserve_detail):
        edges = np.maximum(edges, fine_edges(y, d.grain))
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
    if plan.preserve_detail:
        extra *= 0.2
    if extra or plan.haze > 0.45:
        flat = cv2.GaussianBlur(arr, (0, 0), sigma)
        amount = np.maximum(extra, plan.haze * 0.35 * unit((98 - low.astype(np.float32)) / 40))
        arr += np.clip(flat - arr, -38, 38) * (amount * (1 - 0.98 * edges))[:, :, None]
    # Shadow lift can reveal coarse grain. Estimate the local background at
    # half resolution and limit smoothing to flat shadows without a neural guide.
    if strength := shadow_smoothing(d, plan, pred):
        shadow = unit((145 - low.astype(np.float32)) / 60)
        weight = 0.78 * strength * shadow * (1 - edges) ** 2
        base = cv2.GaussianBlur(cv2.pyrDown(arr), (0, 0), 2.5)
        flat = cv2.pyrUp(base, dstsize=(arr.shape[1], arr.shape[0]))
        arr += np.clip(flat - arr, -10, 10) * weight[:, :, None]
    return arr.astype(np.float32, copy=False), sharp_edges


def finish_tile(
    arr: np.ndarray,
    edges: np.ndarray,
    regional: np.ndarray,
    curve: np.ndarray,
    offset: np.ndarray,
    plan: Plan,
) -> np.ndarray:
    y = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    index = np.rint(y).clip(0, 255).astype(np.uint8)
    chroma = arr - y[:, :, None]
    bias = offset[index]
    # Do not invert local colours to compensate for a cast detected elsewhere.
    change, face = cv2.split(regional)
    magnitude2 = np.sum(bias * bias, axis=2)
    weight = 0.28 + 0.72 * unit(np.sum(chroma * bias, axis=2) / (magnitude2 + 1))
    # Feather large corrections down to the facial colour drift budget.
    weight *= 1 - face * unit(1 - 24 / np.sqrt(magnitude2 + 1))
    chroma -= bias * weight[:, :, None]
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


def descreen(arr: np.ndarray, rates: tuple[float, float], strength: float) -> np.ndarray:
    """Remove a narrow band around each print frequency and its harmonics."""
    t = np.arange(-24, 25, dtype=np.float32)
    g = cv2.getGaussianKernel(len(t), 7.5, cv2.CV_32F).ravel()

    def kernel(f: float) -> np.ndarray:
        result = g * 2 * (np.cos(2 * np.pi * f * t) + 0.54 * np.cos(4 * np.pi * f * t))
        # A uniform field must retain its exact brightness.
        return result - result.sum() * g

    x, y = map(kernel, rates)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    dots = cv2.sepFilter2D(gray, -1, x, y + g) + cv2.sepFilter2D(gray, -1, g, y)
    return arr - (strength * np.clip(dots, -30, 30))[:, :, None]


def restore(
    image: Image.Image,
    small: np.ndarray,
    regions: Regions,
    d: Diagnostics,
    plan: Plan,
    pred: np.ndarray | None,
    screen: tuple[float, float] | None = None,
    balance: Balance | None = None,
) -> Image.Image:
    """Render at input resolution in bounded, overlapping tiles."""
    w, h = image.size
    result = Image.new("RGB", image.size)
    field = regional_map(small, regions, d, plan)
    if plan.strength == 1 and regions.faces:
        detail, count = detail_map(small, regions.faces, image.size, d.grain)
        field[:, :, 0] += detail
        result.info["face_detail_attempts"] = count
    offset = channel_offsets(small, cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), d, plan)
    curve = plan.lighting.apply(tone_curve(d, plan))
    step = 896
    # The half-resolution shadow filter needs additional neighbouring pixels.
    halo = 64 if screen or shadow_smoothing(d, plan, pred) else 32
    positions = [(left, top) for top in range(0, h, step) for left in range(0, w, step)]

    def render(position):
        left, top = position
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
        tile = accelerate.finish(arr, edges, regional, curve, offset, plan)
        backend = "metal" if sys.platform in ("ios", "darwin") else accelerate.torch_device()
        if tile is None:
            backend = "cpu"
            tile = finish_tile(arr, edges, regional, curve, offset, plan)
        x, y = left - box[0], top - box[1]
        piece = Image.fromarray(tile[y : y + bottom - top, x : x + right - left])
        if balance:
            # The RGB correction has already removed part of the stain.
            piece = Image.blend(piece, balance.apply(piece), 0.9 - 0.2 * plan.strength)
        return piece, backend

    # Each concurrent tile owns its large temporaries. Only the caller writes
    # to the destination. Keep a single tile in flight on memory-limited phones.
    workers = 1
    if sys.platform != "ios" and len(positions) > 1 and not os.getenv("PHOTOSPRUCE_DETACHED"):
        import psutil

        available = psutil.virtual_memory().available
        workers = max(
            1, min(len(positions), cv2.getNumThreads() // 2, available // (512 * 1024**2))
        )
        # Resolve the optional native library once, before starting worker threads.
        if accelerate._metal():
            workers = min(workers, 3)
        elif accelerate.torch_device():
            workers = min(workers, 2)
    backends = set()
    if workers == 1:
        for position in positions:
            piece, backend = render(position)
            result.paste(piece, position)
            backends.add(backend)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for position, (piece, backend) in zip(
                positions, pool.map(render, positions), strict=True
            ):
                result.paste(piece, position)
                backends.add(backend)
    result.info["render_backend"] = "+".join(sorted(backends))
    result.info["tile_workers"] = workers
    return result
