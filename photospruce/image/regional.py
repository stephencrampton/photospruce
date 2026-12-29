"""Render a planned regional enhancement with an optional denoising guide."""

from collections.abc import Callable

import cv2
import numpy as np
from PIL import Image

from ..color.balance import Balance
from ..eval.diagnostics import Diagnostics, Regions
from ..timing import stage
from . import restoration

Denoiser = Callable[[Image.Image], Image.Image]


def original(image: Image.Image) -> Image.Image:
    """Identity treatment. Preserve mode, metadata and pixels without a conversion."""
    return image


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
