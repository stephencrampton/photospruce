"""Choose and combine processing methods for individual photos and collection trials."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image, ImageFilter

from .ai.inference import restore, seedvr2
from .config import COLLECTION_STRENGTH, DEFAULT_MODEL, DEFAULT_STRENGTH, DEFAULT_TIMEOUT
from .constants import DEFAULT_SEEDVR, MODEL_LABELS
from .faces import face_mask
from .image import restoration
from .image.faithful import PRESETS, faithful
from .metrics import stage

if TYPE_CHECKING:
    from .color.balance import Balance
    from .eval.diagnostics import Diagnostics, Regions

Denoiser = Callable[[Image.Image], Image.Image]

MODELS = ("seedvr2", "faithful", "hybrid", *MODEL_LABELS)
ALIASES = {"faithful": "natural", "seedvr2": "ai"}
AI_PRESETS = ("ai", "hybrid", *MODEL_LABELS)


def checkpoint(preset: str) -> str:
    return DEFAULT_SEEDVR if preset in ("ai", "hybrid") else preset


def validate(model: str, strength: float, timeout: int, comparisons: tuple[float, ...] = ()) -> str:
    """Check the request and resolve a CLI model alias to its processing preset."""
    preset = ALIASES.get(model, model)
    if preset not in PRESETS and preset not in AI_PRESETS:
        raise ValueError(f"Unknown model: {model}")
    if len(comparisons) > 6:
        raise ValueError("Choose at most six comparison strengths.")
    if any(not 0 <= value <= 1 for value in (strength, *comparisons)):
        raise ValueError("strength must be between 0 and 1")
    if timeout < 1:
        raise ValueError("timeout must be positive")
    return preset


def prepare(rgb: Image.Image, preset: str) -> Image.Image:
    """Apply the hybrid pre-pass before staging an image for inference."""
    return faithful(rgb, "restore") if preset == "hybrid" else rgb


def finish(prepared: Image.Image, ai: Image.Image, preset: str) -> Image.Image:
    """Blend model detail into protected hybrid edges or return the model output."""
    if preset != "hybrid":
        return ai
    # Concentrate generative detail at edges and avoid detected faces.
    edges = prepared.convert("L").filter(ImageFilter.FIND_EDGES)
    mask = edges.point(lambda v: min(190, 2 * v)).filter(ImageFilter.GaussianBlur(2))
    mask.paste(0, mask=face_mask(prepared))
    return Image.composite(ai, prepared, mask)


def enhance_image(
    image: Image.Image,
    *,
    model: str = DEFAULT_MODEL,
    strength: float = DEFAULT_STRENGTH,
    low_ram: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> Image.Image:
    """Enhance an oriented Pillow image and return RGB pixels."""
    preset = validate(model, strength, timeout)
    rgb = image.convert("RGB")
    if strength == 0:
        return rgb
    if preset == "scunet":
        target = restore(rgb, model=preset, low_ram=low_ram, timeout=timeout)
    elif preset in AI_PRESETS:
        prepared = prepare(rgb, preset)
        ai = seedvr2(prepared, model=checkpoint(preset), low_ram=low_ram, timeout=timeout)
        target = finish(prepared, ai, preset)
    else:
        target = faithful(rgb, preset)
    return target if strength == 1 else Image.blend(rgb, target, strength)


def render_fast(
    image: Image.Image,
    method: str,
    worker: Denoiser | None,
    levels: list[int],
    balance: Balance | None,
) -> Image.Image:
    """Render a Fast candidate using the same correction for previews and full images."""
    if method in ("balance", "balance-light"):
        if balance is None:
            raise ValueError("Colour balance requires an estimated correction")
        image = balance.apply(image)
        if method == "balance":
            return image
        method = "low-light"

    if method == "original":
        return image.convert("RGB")
    if method == "scunet":
        if worker is None:
            raise ValueError("SCUNet requires a denoising worker")
        rgb = image.convert("RGB")
        return Image.blend(rgb, worker(rgb), COLLECTION_STRENGTH)
    if method == "levels":
        return image.convert("RGB").point(levels * 3)
    return enhance_image(image, model=method, strength=COLLECTION_STRENGTH, low_ram=True)


def render_samples(
    parts: list[Image.Image],
    method: str,
    worker: Denoiser | None,
    levels: list[int],
    balance: Balance | None,
) -> list[Image.Image]:
    """Batch the overview and native crops into a single SCUNet call."""
    if method != "scunet":
        return [render_fast(part, method, worker, levels, balance) for part in parts]
    width = max(p.width for p in parts)
    strip = Image.new("RGB", (width, sum(p.height for p in parts)))
    boxes = []
    y = 0
    for part in parts:
        strip.paste(part, (0, y))
        boxes.append((0, y, part.width, y + part.height))
        y += part.height
    enhanced = render_fast(strip, method, worker, levels, balance)
    return [enhanced.crop(box) for box in boxes]


def predict_guide(image: Image.Image, worker: Denoiser) -> np.ndarray:
    """Denoise a bounded RGB proxy for the Quality pipeline."""
    # Work at the scale of the grain. The original pixels stay available to
    # the native-resolution edge and colour passes.
    proxy = image.convert("RGB")
    proxy.thumbnail((1280, 1280), Image.Resampling.LANCZOS, reducing_gap=2)
    result = worker(proxy)
    if result.size != proxy.size or result.mode != "RGB":
        raise RuntimeError("Unexpected model result")
    return np.asarray(result)


def render_quality(
    image: Image.Image,
    small: np.ndarray,
    regions: Regions,
    before: Diagnostics,
    plan: restoration.Plan,
    screen: tuple[float, float] | None,
    balance: Balance | None,
    worker: Denoiser | None,
) -> tuple[Image.Image, list[int] | None, dict[str, str]]:
    """Render a regional edit, falling back to filters if the optional guide fails."""
    guide = None
    errors = {}
    if worker is not None:
        with stage("scunet"):
            try:
                guide = predict_guide(image, worker)
            except (RuntimeError, OSError, cv2.error) as exc:
                errors["scunet"] = str(exc)
    with stage("render"):
        candidate = restoration.restore(image, small, regions, before, plan, guide, screen, balance)
    guide_size = list(guide.shape[1::-1]) if guide is not None else None
    return candidate, guide_size, errors
