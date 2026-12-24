"""Run one restoration model per subprocess, optionally on a group of photos."""

import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout
from PIL import Image

DEFAULT_TIMEOUT = 600
DEFAULT_SEEDVR = "seedvr2-3b-4bit"
MODEL_LABELS = {
    DEFAULT_SEEDVR: "SeedVR2 3B 4-bit",
    "seedvr2-3b-8bit": "SeedVR2 3B 8-bit",
    "seedvr2-7b-4bit": "SeedVR2 7B 4-bit",
    "scunet": "SCUNet PSNR",
}


@contextmanager
def gpu_lock():
    path = Path(tempfile.gettempdir()) / "photo-enhancer-mlx.lock"
    lock = FileLock(str(path))
    try:
        lock.acquire(timeout=0)
    except Timeout as exc:
        raise RuntimeError("Another enhancement is using the GPU. Try again later.") from exc
    try:
        yield
    finally:
        lock.release()


def mlxgen_path() -> str | None:
    return shutil.which("mlxgen", path=str(Path(sys.executable).parent)) or shutil.which("mlxgen")


def run_model(
    source: Path, output: Path, *, low_ram: bool, timeout: int, model: str = DEFAULT_SEEDVR
) -> None:
    if model not in MODEL_LABELS:
        raise ValueError(f"Unknown restoration model: {model}")
    if model == "scunet":
        command = [sys.executable, "-m", "photospruce.scunet", str(source), str(output)]
        if low_ram:
            command.append("--low-ram")
    else:
        executable = mlxgen_path()
        if not executable:
            raise RuntimeError(
                "SeedVR2 requires uv sync --extra seedvr2 on Apple Silicon. Alternatively, use SCUNet."
            )
        command = [
            executable,
            "upscale",
            "--model",
            f"AbstractFramework/{model}",
            "--image-path",
            str(source),
            "--resolution",
            "1x",
            "--softness",
            "0.0",
            "--seed",
            "42",
            "--vae-tiling",
            "--output",
            str(output),
        ]
        if low_ram:
            command.extend(["--low-ram", "--mlx-cache-limit-gb", "2"])
    try:
        with gpu_lock():
            subprocess.run(command, check=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"{MODEL_LABELS[model]} exceeded {timeout}s. Try --preview or increase --timeout."
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"{MODEL_LABELS[model]} failed (exit {exc.returncode}). Check weights and memory."
        ) from exc


def read_result(path: Path, size: tuple[int, int]) -> Image.Image:
    if not path.is_file():
        raise RuntimeError("The model produced no image.")
    with Image.open(path) as result:
        return result.convert("RGB").resize(size, Image.Resampling.LANCZOS)


def restore(
    image: Image.Image, *, model: str, low_ram=False, timeout=DEFAULT_TIMEOUT
) -> Image.Image:
    with tempfile.TemporaryDirectory(prefix="photospruce-") as directory:
        source = Path(directory) / "input.png"
        output = Path(directory) / "output.png"
        image.save(source)
        run_model(source, output, low_ram=low_ram, timeout=timeout, model=model)
        return read_result(output, image.size)


def seedvr2(
    image: Image.Image, *, model=DEFAULT_SEEDVR, low_ram=False, timeout=DEFAULT_TIMEOUT
) -> Image.Image:
    return restore(image, model=model, low_ram=low_ram, timeout=timeout)
