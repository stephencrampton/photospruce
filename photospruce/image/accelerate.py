"""Optional GPU backends shared by Quality and 2× super-resolution."""

import ctypes
import os
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

import cv2
import numpy as np


def build_library(destination: Path) -> None:
    subprocess.run(
        [
            "/usr/bin/clang",
            "-O2",
            "-fobjc-arc",
            "-dynamiclib",
            "-framework",
            "Foundation",
            "-framework",
            "Metal",
            str(Path(__file__).with_name("metal.m")),
            "-o",
            str(destination),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )


@cache
def _metal():
    if sys.platform not in ("ios", "darwin") or os.getenv("PHOTOSPRUCE_CPU") == "1":
        return None
    try:
        path = Path(__file__).with_name("spruce.dylib")
        if sys.platform == "ios":
            library = ctypes.CDLL(None)
        elif path.is_file():
            library = ctypes.CDLL(str(path))
        else:
            # Source CLI on a Mac with developer tools. Never write into site-packages.
            with tempfile.TemporaryDirectory(prefix="spruce-metal-") as temp:
                path = Path(temp) / "spruce.dylib"
                build_library(path)
                library = ctypes.CDLL(str(path))
        function = library.spruceMetal
        function.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]
        return function, Path(__file__).with_name("filters.metal").read_bytes()
    except (OSError, AttributeError, subprocess.SubprocessError):
        return None


def dispatch(result, *inputs):
    backend = _metal()
    if not backend:
        return False
    function, source = backend
    arrays = [np.ascontiguousarray(x, dtype=np.float32) for x in inputs]
    count = len(arrays)
    h, w = result.shape[:2]
    if count == 2:
        expected = (w * h, 1428)
        output = (h, w, 4), np.float32
    else:
        expected = (w * h * 3, w * h, w * h * 2, 256, 768, 52)
        output = (h, w, 3), np.uint8
    if (
        tuple(x.size for x in arrays) != expected
        or (result.shape, result.dtype) != output
        or not result.flags.c_contiguous
        or not result.flags.writeable
    ):
        raise ValueError("Invalid Metal buffers")
    addresses = (ctypes.c_void_p * count)(*(x.ctypes.data for x in arrays))
    sizes = (ctypes.c_size_t * count)(*(x.nbytes for x in arrays))
    return bool(function(source, w, h, count, addresses, sizes, result.ctypes.data, result.nbytes))


@cache
def torch_device():
    if sys.platform in ("darwin", "ios") or os.getenv("PHOTOSPRUCE_CPU") == "1":
        return None
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch, "xpu") and torch.xpu.is_available():
            return "xpu"
    except (ImportError, RuntimeError, OSError):
        pass
    return None


def finish(arr, edges, regional, curve, offset, plan):
    if not _metal():
        if device := torch_device():
            try:
                return torch_finish(device, arr, edges, regional, curve, offset, plan)
            except (RuntimeError, OSError):
                pass
        return None
    config = np.zeros(52, np.float32)
    if not plan.monochrome:
        config[0] = 0.16 + 0.68 * plan.denoise + 0.16 * plan.deblock
    config[1:3] = plan.vibrance, plan.sharpen
    for i, sigma in enumerate((0.9 + 1.5 * plan.denoise, 1.25, 3.6)):
        radius = round(sigma * 8 + 1) // 2
        start = 4 + i * 16
        config[start : start + radius + 1] = cv2.getGaussianKernel(
            radius * 2 + 1, sigma, cv2.CV_32F
        )[radius:, 0]
    result = np.empty(arr.shape, np.uint8)
    if dispatch(result, arr, edges, regional, curve, offset, config):
        return result
    return None


def torch_finish(device, arr, edges, regional, curve, offset, plan):
    """Equivalent GPU finishing pass for CUDA, ROCm and Intel XPU builds of PyTorch."""
    import torch
    import torch.nn.functional as F

    def tensor(x):
        return torch.as_tensor(x, device=device, dtype=torch.float32)

    def blur(x, sigma):
        radius = round(sigma * 8 + 1) // 2
        kernel = tensor(cv2.getGaussianKernel(radius * 2 + 1, sigma, cv2.CV_32F))
        channels = x.shape[-1]
        kernel = kernel.reshape(1, 1, 1, -1).expand(channels, 1, 1, -1)
        a = F.pad(x.permute(2, 0, 1)[None], [radius] * 4, mode="reflect")
        a = F.conv2d(a, kernel, groups=channels)
        return F.conv2d(a, kernel.transpose(-1, -2), groups=channels)[0].permute(1, 2, 0)

    with torch.inference_mode():
        rgb, edge = tensor(arr), tensor(edges)
        change, face = tensor(regional).unbind(-1)
        y = (rgb * tensor([0.299, 0.587, 0.114])).sum(-1)
        index = y.round().clamp(0, 255).long()
        c = rgb - y[..., None]
        bias = tensor(offset)[index]
        magnitude2 = bias.square().sum(-1)
        weight = 0.28 + 0.72 * ((c * bias).sum(-1) / (magnitude2 + 1)).clamp(0, 1)
        weight *= 1 - face * (1 - 24 / (magnitude2 + 1).sqrt()).clamp(0, 1)
        c -= bias * weight[..., None]
        if not plan.monochrome:
            amount = (0.16 + 0.68 * plan.denoise + 0.16 * plan.deblock) * (1 - 0.7 * edge)
            c += (blur(c, 0.9 + 1.5 * plan.denoise) - c) * amount[..., None]
            vivid = (1 - c.abs().amax(-1) / 90).clamp(0, 1)
            c *= 1 + (plan.vibrance * vivid * (1 - 0.88 * face))[..., None]
        detail = (
            y - 0.53 * blur(y[..., None], 1.25)[..., 0] - 0.47 * blur(y[..., None], 3.6)[..., 0]
        )
        sharp = plan.sharpen * edge * detail.clamp(-15, 15) * (1 + 0.12 * face)
        lo = -F.max_pool2d(-y[None], 7, 1, 3)[0]
        hi = F.max_pool2d(y[None], 7, 1, 3)[0]
        tone = tensor(curve)[index] + change + sharp.clamp(lo - y - 2, hi - y + 2)
        rgb = tone[..., None] + c
        under, over = (rgb - 8).clamp_max(0), (rgb - 247).clamp_min(0)
        rgb = rgb.clamp(8, 247) + under / (1 - under / 8) + over / (1 + over / 8)
        return rgb.round().byte().cpu().numpy()
