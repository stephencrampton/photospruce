"""Run with uv run python tests/orchestration/benchmark_collection.py. No user images or downloads."""

import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image


def psnr(pixels, reference):
    mse = np.mean((pixels.astype(float) - reference) ** 2)
    return "exact" if not mse else round(10 * math.log10(255**2 / mse), 2)


def measure(root):
    source = root / "source"
    output = root / "processed"
    folder = source / "day"
    folder.mkdir(parents=True)
    x = np.tile(np.linspace(0, 255, 1024), (768, 1))
    noise = np.random.default_rng(3).normal(0, 15, x.shape)
    for name, values in [
        ("clean", x),
        ("dark", x * 0.38),
        ("faded", x * 0.42 + 75),
        ("noisy", x + noise),
        ("noisy2", x + noise),
    ]:
        Image.fromarray(values.clip(0, 255).astype("uint8")).convert("RGB").save(
            folder / (name + ".png")
        )
    command = [
        sys.executable,
        "-m",
        "photospruce",
        "collection",
        str(source),
        "--mode",
        "fast",
        "-o",
        str(output),
    ]
    started = time.perf_counter()
    run = subprocess.run(command, capture_output=True, text=True)
    elapsed = time.perf_counter() - started
    if run.returncode:
        raise RuntimeError(run.stdout + run.stderr)
    rows = [json.loads(line) for line in run.stdout.splitlines()]
    reference = x.astype("uint8")
    for row in rows:
        if "path" not in row:
            print(json.dumps(row))
            continue
        metrics = {
            key: row[key]
            for key in (
                "path",
                "method",
                "confidence",
                "wall_s",
                "cpu_s",
                "peak_rss_mb",
                "gpu_calls",
            )
        }
        for name, directory in [("input_db", source), ("output_db", output)]:
            with Image.open(directory / row["path"]) as im:
                metrics[name] = psnr(np.asarray(im.convert("L")), reference)
        print(json.dumps(metrics))
    print(f"End-to-end including interpreter startup and exit: {elapsed:.2f} s")
    second = subprocess.check_output(command, text=True)
    if json.loads(second.splitlines()[-1])["skipped"] != 5:
        raise RuntimeError("Resume did not skip all five outputs")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        measure(Path(folder))
