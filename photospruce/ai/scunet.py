"""Isolated worker for the official SCUNet real-colour PSNR denoiser."""

from __future__ import annotations

import argparse
import hashlib
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

if TYPE_CHECKING:
    from spandrel import ImageModelDescriptor


FILENAME = "scunet_color_real_psnr.pth"
URL = f"https://github.com/cszn/KAIR/releases/download/v1.0/{FILENAME}"
DIGEST = "fa78899ba2caec9d235a900e91d96c689da71c42029230c2028b00f09f809c2e"


def installed() -> bool:
    """Check for the optional model without importing PyTorch in the parent process."""
    return find_spec("torch") is not None and find_spec("spandrel") is not None


def checkpoint_path() -> Path:
    cache = Path.home() / ".cache"
    path = cache / "photospruce" / FILENAME
    previous = cache / "photo-enhancer" / FILENAME
    if not path.exists() and previous.is_file():
        path = previous
    return path


def weights() -> Path:
    """Fetch missing weights and verify the checkpoint before loading it."""
    from torch.hub import download_url_to_file

    path = checkpoint_path()
    if not path.exists():
        path.parent.mkdir(exist_ok=True, parents=True)
        download_url_to_file(URL, str(path), hash_prefix=DIGEST)
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != DIGEST:
            raise RuntimeError(f"SCUNet checkpoint failed verification: {path}")
    return path


def load_model(device: str) -> ImageModelDescriptor:
    """Load verified weights onto the chosen device inside an inference process."""
    import torch
    from spandrel.architectures.SCUNet import SCUNetArch

    state = torch.load(weights(), map_location="cpu", weights_only=True)
    return SCUNetArch().load(state).eval().to(device)


def denoise(image: Image.Image, model: ImageModelDescriptor, device: str, tile: int) -> Image.Image:
    """Denoise an RGB image in overlapping tiles with a loaded SCUNet model."""
    import torch

    # Discard the 64-pixel context around each tile. Align starts with SCUNet's
    # 64-pixel attention grid so adjacent tiles agree on window boundaries.
    output = Image.new("RGB", image.size)
    for y in range(0, image.height, tile):
        for x in range(0, image.width, tile):
            right, bottom = min(x + tile, image.width), min(y + tile, image.height)
            x0, y0 = max(x - 64, 0), max(y - 64, 0)
            patch = image.crop(
                (x0, y0, min(right + 64, image.width), min(bottom + 64, image.height))
            )
            rgb = torch.from_numpy(np.array(patch)).permute(2, 0, 1).unsqueeze(0)
            result = model(rgb.to(device=device, dtype=torch.float32) / 255)[0]
            pixels = result[:, y - y0 : bottom - y0, x - x0 : right - x0].permute(1, 2, 0)
            data = pixels.clamp(0, 1).mul(255).round().byte().cpu().numpy()
            output.paste(Image.fromarray(data), (x, y))
    return output


def accelerator() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def main() -> None:
    """Process a single file or the PNGs staged by a batch job."""
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--low-ram", action="store_true")
    args = parser.parse_args()

    import torch

    device = accelerator()
    model = load_model(device)
    inputs = sorted(args.source.glob("*.png")) if args.source.is_dir() else [args.source]
    with torch.inference_mode():
        for path in inputs:
            with Image.open(path) as image:
                result = denoise(image.convert("RGB"), model, device, 384 if args.low_ram else 768)
            output = args.output.with_name(args.output.name.replace("{input_name}", path.stem))
            result.save(output)


if __name__ == "__main__":
    main()
