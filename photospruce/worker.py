"""Lazy, isolated SCUNet worker shared by preview and full-size inference."""

import multiprocessing as mp
import time
from functools import lru_cache

from .inference import DEFAULT_TIMEOUT, gpu_lock


@lru_cache(maxsize=1)
def load():
    import torch
    from spandrel.architectures.SCUNet import SCUNetArch

    from .scunet import accelerator, checkpoint_path, weights

    torch.set_num_threads(2)
    if not checkpoint_path().is_file():
        raise RuntimeError("SCUNet checkpoint is unavailable")
    device = accelerator()
    if device == "cpu":
        raise RuntimeError("GPU unavailable")
    state = torch.load(weights(), map_location="cpu", weights_only=True)
    return SCUNetArch().load(state).eval().to(device), device


def infer(image):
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
        stats = {"cuda_peak_allocated_mb": torch.cuda.max_memory_allocated() / 1024**2}
    else:
        stats = {"mps_driver_mb_after": torch.mps.driver_allocated_memory() / 1024**2}
        torch.mps.empty_cache()
    return result, stats


class Worker:
    def __init__(self):
        self.pool = None
        self.calls = []

    def close(self):
        if self.pool is not None:
            self.pool.terminate()
            self.pool.join()
            self.pool = None

    def __call__(self, image):
        start = time.perf_counter()
        try:
            with gpu_lock():
                if self.pool is None:
                    self.pool = mp.get_context("spawn").Pool(1)
                result, stats = self.pool.apply_async(infer, (image,)).get(DEFAULT_TIMEOUT)
        except Exception as exc:
            self.close()
            raise RuntimeError(str(exc) or "SCUNet worker timed out") from exc
        self.calls.append(dict(seconds=round(time.perf_counter() - start, 4), **stats))
        return result

    def begin(self):
        self.calls = []
