"""Tiled 2× luminance super-resolution. Keep colour on a bicubic baseline."""

from functools import cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .. import faces
from ..eval.diagnostics import overview
from ..faces.detail import MIN_COMPATIBILITY, REVIEW_COMPATIBILITY, compatibility
from . import accelerate


@cache
def weights():
    with np.load(Path(__file__).with_name("upscale.npz"), allow_pickle=False) as model:
        return tuple(model[f"arr_{i}"] for i in range(6))


def predict(gray):
    result = np.empty((*gray.shape, 4), np.float32)
    layers = weights()
    if accelerate.dispatch(result, gray, np.concatenate([w.ravel() for w in layers])):
        return result, "metal"
    if device := accelerate.torch_device():
        import torch
        import torch.nn.functional as F

        try:
            with torch.inference_mode():
                image = torch.from_numpy(gray).to(device)[None, None]
                patches = F.unfold(F.pad(image, [2] * 4, mode="reflect"), 5)[0].T
                x = (patches - patches[:, 12:13]) / 64
                for i in range(0, 6, 2):
                    x = x @ torch.from_numpy(layers[i]).to(device) + torch.from_numpy(
                        layers[i + 1]
                    ).to(device)
                    if i < 4:
                        x.relu_()
                return (x * 16).reshape(result.shape).cpu().numpy(), device
        except (RuntimeError, OSError):
            pass
    patches = np.lib.stride_tricks.sliding_window_view(np.pad(gray, 2, mode="reflect"), (5, 5))
    x = (patches.reshape(-1, 25) - gray.reshape(-1, 1)) / 64
    for i in range(0, 6, 2):
        x = x @ layers[i] + layers[i + 1]
        if i < 4:
            np.maximum(x, 0, out=x)
    return (x * 16).reshape(result.shape), "cpu"


def upscale(
    image: Image.Image,
    *,
    mobile=False,
    original: Image.Image | None = None,
    report: dict | None = None,
) -> Image.Image:
    """Check 2× facial detail against the actual input, including pre-scale edits."""
    source = original if original is not None else image
    if source.size != image.size:
        raise ValueError("AI 2× needs an aligned original of the same size.")
    _check_size(image, mobile)
    small = overview(source)
    boxes = faces.detect(small)
    output = _render(image)
    if not boxes:
        return output
    size = small.shape[1], small.shape[0]
    score = compatibility(source, output, boxes, size)
    fallback = score is not None and score < MIN_COMPATIBILITY
    if fallback:
        # Release the large canvas before making a replacement. Keep the requested
        # dimensions, but discard unsupported detail even if it came from an earlier edit.
        del output
        output = source.convert("RGB").resize(
            (source.width * 2, source.height * 2), Image.Resampling.BICUBIC
        )
        output.info["upscale_backend"] = "bicubic"
    if report is not None:
        report["face_compatibility"] = None if fallback else score
        metrics = report.get("quality", report)
        metrics["upscale_face_compatibility"] = score
        if fallback or (score is not None and score < REVIEW_COMPATIBILITY):
            reason = "face check: enlarged original" if fallback else "check facial detail"
            if reason not in report.setdefault("reasons", []):
                report["reasons"].append(reason)
            report["confidence"] = "low"
    return output


def _check_size(image: Image.Image, mobile: bool) -> None:
    w, h = image.size
    limit = 13_000_000 if mobile else 20_000_000
    if w * h > limit or max(w, h) > 32750:
        raise ValueError(
            f"AI 2× supports photos up to {limit // 1_000_000} MP and 32,750 pixels per side. Turn off AI 2× for this photo."
        )
    if not mobile:
        import psutil

        if psutil.virtual_memory().available < 512 * 1024**2 + w * h * 48:
            raise ValueError("Insufficient free memory for AI 2×.")


def _render(image: Image.Image) -> Image.Image:
    """Discard the receptive-field halo. Only the output canvas scales with area."""
    w, h = image.size
    output = Image.new("RGB", (2 * w, 2 * h))
    step = 320
    backends = set()
    for y in range(0, h, step):
        for x in range(0, w, step):
            left, top = max(0, x - 2), max(0, y - 2)
            right, bottom = min(w, x + step + 2), min(h, y + step + 2)
            tile = np.asarray(image.crop((left, top, right, bottom)).convert("RGB"), np.float32)
            gray = cv2.cvtColor(tile, cv2.COLOR_RGB2GRAY)
            residual, backend = predict(gray)
            backends.add(backend)
            base = cv2.resize(tile, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            delta = (
                residual.reshape(*gray.shape, 2, 2).transpose(0, 2, 1, 3).reshape(base.shape[:2])
            )
            # Suppress DC drift in flat fields and limit uncertain high-contrast predictions.
            span = cv2.dilate(gray, None) - cv2.erode(gray, None)
            bound = np.minimum(24, span * 0.30).repeat(2, 0).repeat(2, 1)
            base += np.clip(delta, -bound, bound)[:, :, None]
            u, v = 2 * (x - left), 2 * (y - top)
            piece = base[v : v + step * 2, u : u + step * 2]
            output.paste(
                Image.fromarray(piece.clip(0, 255).round().astype(np.uint8)), (x * 2, y * 2)
            )
    output.info["upscale_backend"] = "+".join(sorted(backends))
    return output
