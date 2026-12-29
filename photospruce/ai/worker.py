"""Lazy, isolated SCUNet worker shared by preview and full-size inference."""

from __future__ import annotations

import multiprocessing as mp
import sys
import time
from dataclasses import dataclass, field
from functools import lru_cache
from multiprocessing.pool import Pool
from typing import TYPE_CHECKING

from ..config import DEFAULT_TIMEOUT
from ..constants import MIB
from .inference import gpu_lock

if TYPE_CHECKING:
    from PIL import Image
    from spandrel import ImageModelDescriptor


@lru_cache(maxsize=1)
def load() -> tuple[ImageModelDescriptor, str]:
    """Cache one model in the worker process. Collection jobs only use local weights."""
    import torch

    from .scunet import accelerator, checkpoint_path, load_model

    torch.set_num_threads(2)
    if not checkpoint_path().is_file():
        raise RuntimeError("SCUNet checkpoint is unavailable")
    device = accelerator()
    if device == "cpu":
        raise RuntimeError("GPU unavailable")
    return load_model(device), device


def infer(image: Image.Image) -> tuple[Image.Image, dict[str, float]]:
    """Run in the child process and return the denoised image and GPU statistics."""
    import torch

    from .scunet import denoise

    model, device = load()
    if device == "cuda":
        if torch.cuda.mem_get_info()[0] < 2 * 1024**3:
            raise RuntimeError("CUDA memory is low")
        torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        result = denoise(image, model, device, 384)
    if device == "cuda":
        stats = {"cuda_peak_allocated_mb": torch.cuda.max_memory_allocated() / MIB}
    else:
        stats = {"mps_driver_mb_after": torch.mps.driver_allocated_memory() / MIB}
        torch.mps.empty_cache()
    return result, stats


@dataclass
class Worker:
    """One collection's lazy process pool and per-photo inference timings."""

    pool: Pool | None = None
    calls: list[dict] = field(default_factory=list)
    unavailable: bool = False

    def close(self) -> None:
        if self.pool is not None:
            self.pool.terminate()
            self.pool.join()
            self.pool = None

    def __call__(self, image: Image.Image) -> Image.Image:
        """Start the child on demand and discard it after an error or timeout."""
        if self.unavailable:
            raise RuntimeError("SCUNet accelerator unavailable for this run")
        start = time.perf_counter()
        try:
            with gpu_lock():
                if self.pool is None:
                    self.pool = mp.get_context("spawn").Pool(1)
                    if sys.platform == "darwin":
                        # Bound torch startup separately from full model inference.
                        from .scunet import accelerator

                        self.unavailable = True
                        if self.pool.apply_async(accelerator).get(30) != "mps":
                            raise RuntimeError("SCUNet needs PyTorch Metal support")
                        self.unavailable = False
                result, stats = self.pool.apply_async(infer, (image,)).get(DEFAULT_TIMEOUT)
        except Exception as exc:
            self.close()
            raise RuntimeError(str(exc) or "SCUNet worker timed out") from exc
        self.calls.append(dict(seconds=round(time.perf_counter() - start, 4), **stats))
        return result

    def begin(self) -> None:
        self.calls = []
