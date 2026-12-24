"""Portable inventory and sampled process-tree telemetry for a single worker."""

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

import cv2
import psutil

from .scunet import checkpoint_path

MIB = 1024**2
# Probe out of process so a GPU driver failure or a large torch import does
# not leave the orchestrator holding an accelerator context.
PROBE = """
import json
from photospruce.scunet import accelerator
import torch
device = accelerator()
info = [device, None, None]
if device == 'cuda':
    info[1] = torch.cuda.get_device_name()
    info[2] = torch.cuda.mem_get_info()[0] // 1048576
elif device == 'mps':
    info[1] = 'Apple Metal (shared memory)'
print(json.dumps(info))
"""


@dataclass(frozen=True)
class Resources:
    cores: int
    threads: int
    total_mb: int
    gpu: str
    name: str | None
    free_vram_mb: int | None
    cached: bool

    def permits_scunet(self, available_mb, pixels):
        # Leave headroom for the OS, full RGB buffers and the isolated torch worker.
        return (
            self.cached
            and self.gpu in ("cuda", "mps")
            and (self.gpu != "cuda" or (self.free_vram_mb or 0) >= 3072)
            and available_mb >= 4096 + pixels * 32 / MIB
        )


def detect(background=True):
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
    try:
        device, name, free = json.loads(
            subprocess.check_output(
                [sys.executable, "-c", PROBE], timeout=30, stderr=subprocess.DEVNULL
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
        checkpoint_path().is_file(),
    )


class Meter:
    """CPU seconds and sampled peak RSS. Child lifetimes may fall between samples."""

    def __enter__(self):
        self.start = time.perf_counter()
        self.process = psutil.Process()
        self.cpu_start = time.process_time()
        self.child_cpu = {}
        self.peak = 0
        self.stop = threading.Event()
        self.sample()
        self.baseline = self.child_cpu.copy()
        self.thread = threading.Thread(target=self.monitor, daemon=True)
        self.thread.start()
        return self

    def monitor(self):
        while not self.stop.wait(0.15):
            self.sample()

    def sample(self):
        rss = self.process.memory_info().rss
        try:
            for child in self.process.children(recursive=True):
                with child.oneshot():
                    rss += child.memory_info().rss
                    cpu = child.cpu_times()
                    self.child_cpu[child.pid] = cpu.user + cpu.system
        except psutil.Error:
            pass
        self.peak = max(self.peak, rss)

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        self.sample()
        wall = time.perf_counter() - self.start
        cpu = (
            time.process_time()
            - self.cpu_start
            + sum(max(0, v - self.baseline.get(k, 0)) for k, v in self.child_cpu.items())
        )
        self.metrics = dict(
            wall_s=round(wall, 4),
            cpu_s=round(cpu, 4),
            cpu_cores=round(cpu / max(wall, 1e-6), 2),
            peak_rss_mb=round(self.peak / MIB, 1),
        )
