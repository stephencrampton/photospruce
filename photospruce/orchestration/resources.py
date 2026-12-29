"""Choose process priority and check GPU and memory headroom for a collection."""

import json
import os
import subprocess
import sys
from dataclasses import dataclass

import cv2
import psutil

from ..ai.scunet import checkpoint_path, installed
from ..constants import MIB


@dataclass(frozen=True)
class Resources:
    cores: int
    threads: int
    total_mb: int
    gpu: str
    name: str | None
    free_vram_mb: int | None
    cached: bool

    def permits_scunet(self, available_mb: int, pixels: int) -> bool:
        # Leave headroom for the OS, full RGB buffers and the isolated torch worker.
        return (
            self.cached
            and self.gpu in ("cuda", "mps", "metal")
            and (self.gpu != "cuda" or (self.free_vram_mb or 0) >= 3072)
            and available_mb >= 4096 + pixels * 32 / MIB
        )


def detect(background: bool = True, *, probe_gpu: bool = True) -> Resources:
    """Configure CPU use and identify the local rendering device."""
    cores = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    threads = max(1, min(4, cores // 2)) if background else cores
    cv2.setNumThreads(threads)
    if background:
        proc = psutil.Process()
        try:
            if os.name == "nt":
                proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            else:
                proc.nice(max(10, proc.nice()))
        except psutil.Error:
            pass
    if not probe_gpu:
        return Resources(
            cores, threads, psutil.virtual_memory().total // MIB, "cpu", None, None, False
        )
    cached = installed() and checkpoint_path().is_file()
    # Probe the bundled renderer directly. Only start torch on a Mac when
    # a photo actually requires the optional SCUNet guide.
    if sys.platform == "darwin":
        import numpy as np

        from ..image.upscale import predict

        _, backend = predict(np.zeros((1, 1), np.float32))
        if backend == "metal":
            return Resources(
                cores,
                threads,
                psutil.virtual_memory().total // MIB,
                backend,
                "Apple Metal",
                None,
                cached,
            )
        if not cached:
            return Resources(
                cores, threads, psutil.virtual_memory().total // MIB, "cpu", None, None, False
            )
    # Isolate the optional SCUNet probe from the parent process.
    try:
        device, name, free = json.loads(
            subprocess.check_output(
                [sys.executable, "-m", "photospruce.ai.probe"],
                timeout=30,
                stderr=subprocess.DEVNULL,
            )
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        device, name, free = "unknown", None, None
    return Resources(
        cores,
        threads,
        psutil.virtual_memory().total // MIB,
        device,
        name,
        free,
        cached,
    )
