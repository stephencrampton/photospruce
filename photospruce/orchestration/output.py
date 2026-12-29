"""Common resource checks and non-destructive publication for the app and collections."""

import shutil
from pathlib import Path

from PIL import Image

from ..constants import MIB, OUTPUTS
from ..image.photos import load_photo, save_photo
from ..timing import stage
from .files import destination, linked, publish, signature


def decode(source: Path, out: Path, available: int, total_mb: int) -> Image.Image:
    reserve = max(512, total_mb // 10)
    limit = min(80_000_000, max(0, (available - reserve) * MIB // 48))
    if limit < 1:
        raise MemoryError("Insufficient free memory. Resume when memory is available.")
    with stage("decode"):
        image = load_photo(source, None, max_pixels=limit)
    pixels = image.width * image.height
    if shutil.disk_usage(out).free < max(source.stat().st_size, pixels * 5) + 64 * MIB:
        raise OSError("Insufficient disk space")
    return image


def save_result(
    source: Path,
    relative: Path,
    out: Path,
    image: Image.Image,
    target: Image.Image,
    method: str,
    expected: str,
    *,
    exif: Image.Exif | None = None,
) -> tuple[str, str]:
    if signature(source) != expected or linked(source):
        raise ValueError("Input changed during processing")
    unchanged = method == "original" and target.size == image.size
    if not unchanged and relative.suffix.lower() not in OUTPUTS:
        relative = Path(str(relative) + ".jpg")
    path = destination(out, relative)

    def write(staged: Path) -> None:
        if unchanged:
            shutil.copyfile(source, staged)
        else:
            save_photo(staged, target, image, exif=exif)
        if signature(source) != expected or linked(source):
            raise ValueError("Input changed before publication")

    with stage("publish"):
        publish(path, write)
    return str(relative), signature(path)
