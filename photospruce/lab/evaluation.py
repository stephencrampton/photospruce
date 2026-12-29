"""Independent measurements for experiments. No model imports at startup."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Metric:
    """A scalar measurement. The second argument is None for blind metrics."""

    name: str
    measure: Callable[[Image.Image, Image.Image | None], float]
    needs_reference: bool = False
    lower_better: bool = False

    def __call__(self, image: Image.Image, reference: Image.Image | None = None) -> float:
        if self.needs_reference:
            if reference is None or reference.size != image.size:
                raise ValueError(f"{self.name} needs an aligned, same-size reference")
        value = float(self.measure(image, reference if self.needs_reference else None))
        if not math.isfinite(value) and not (self is PSNR and value == math.inf):
            raise ValueError(f"{self.name} produced a non-finite score")
        return value


def _psnr(image, reference):
    error = cv2.norm(
        np.asarray(image.convert("RGB")), np.asarray(reference.convert("RGB")), cv2.NORM_L2SQR
    )
    if not error:
        return math.inf
    return 10 * math.log10(255**2 * 3 * image.width * image.height / error)


def _ssim(image, reference):
    """RGB SSIM, valid 11x11 Gaussian windows, no downsampling or border padding."""
    if min(image.size) < 11:
        raise ValueError("SSIM needs at least 11 pixels along both axes")

    def average(plane):
        return cv2.GaussianBlur(plane, (11, 11), 1.5)[5:-5, 5:-5]

    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    a, b = image.convert("RGB"), reference.convert("RGB")
    total = 0.0
    # Overlap strips by 10 rows so each valid centre is counted exactly once.
    for y in range(0, a.height - 10, 128):
        box = (0, y, a.width, min(a.height, y + 138))
        left, right = a.crop(box), b.crop(box)
        for band in "RGB":
            x = np.asarray(left.getchannel(band), dtype=np.float64)
            z = np.asarray(right.getchannel(band), dtype=np.float64)
            u, v = average(x), average(z)
            power = u * u + v * v
            luminance = (2 * u * v + c1) / (power + c1)
            covariance = average(x * z) - u * v
            variance = average(x * x + z * z) - power
            total += np.sum(luminance * ((2 * covariance + c2) / (variance + c2)))
    return total / (3 * (a.height - 10) * (a.width - 10))


PSNR = Metric("psnr", _psnr, needs_reference=True)
SSIM = Metric("ssim", _ssim, needs_reference=True)
PYIQA = ("niqe", "brisque", "musiq", "maniqa", "clipiqa", "lpips")


def pyiqa_metric(name: str, device: str = "cpu") -> Metric:
    """Opt into one PyIQA model. Load its weights only on the first measurement."""
    if name not in PYIQA:
        raise ValueError(f"Unknown PyIQA metric: {name}")
    model = None

    def score(image, reference):
        nonlocal model
        try:
            import pyiqa
            import torch
        except ImportError as exc:
            raise RuntimeError("Install PyIQA in a Lab environment to use " + name) from exc
        if model is None:
            model = pyiqa.create_metric(name, device=device)

        def tensor(photo):
            rgb = np.array(photo.convert("RGB"), dtype=np.float32) / 255
            return torch.from_numpy(np.ascontiguousarray(rgb.transpose(2, 0, 1)[None]))

        with torch.inference_mode():
            data = tensor(image)
            result = model(data) if reference is None else model(data, tensor(reference))
            return result.item()

    return Metric(name, score, name == "lpips", name in ("lpips", "niqe", "brisque"))
