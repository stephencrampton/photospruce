"""Run one restoration model per subprocess, optionally on a group of photos."""

import subprocess
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock, Timeout
from PIL import Image

from ..config import DEFAULT_TIMEOUT, mlxgen_path
from ..constants import DEFAULT_SEEDVR, MODEL_LABELS


@contextmanager
def gpu_lock() -> Generator[None, None, None]:
    """Reserve the GPU for one inference and fail immediately if it is busy."""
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


def run_model(
    source: Path, output: Path, *, low_ram: bool, timeout: int, model: str = DEFAULT_SEEDVR
) -> None:
    """Run one checkpoint on a file or a folder with an {input_name} output pattern."""
    if model not in MODEL_LABELS:
        raise ValueError(f"Unknown restoration model: {model}")
    if model == "scunet":
        from .scunet import installed

        if not installed():
            raise RuntimeError("Install SCUNet support with uv sync --locked --extra scunet")
        command = [sys.executable, "-m", "photospruce.ai.scunet", str(source), str(output)]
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
    image: Image.Image, *, model: str, low_ram: bool = False, timeout: int = DEFAULT_TIMEOUT
) -> Image.Image:
    """Round-trip a Pillow image through the model and restore its original dimensions."""
    with tempfile.TemporaryDirectory(prefix="photospruce-") as directory:
        source = Path(directory) / "input.png"
        output = Path(directory) / "output.png"
        image.save(source)
        run_model(source, output, low_ram=low_ram, timeout=timeout, model=model)
        return read_result(output, image.size)


def seedvr2(
    image: Image.Image,
    *,
    model: str = DEFAULT_SEEDVR,
    low_ram: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> Image.Image:
    return restore(image, model=model, low_ram=low_ram, timeout=timeout)
