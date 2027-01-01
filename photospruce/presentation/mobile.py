"""Entry point called by the embedded interpreter. All paths are app-private."""

import json
import shutil
from pathlib import Path

from PIL import Image, ImageOps

from ..image.photos import capture_metadata, save_photo
from ..image.restoration import Lighting
from ..orchestration.automatic import app_edit
from ..orchestration.preferences import PreferenceModel
from ..orchestration.scene import describe


def describe_scene(source: str) -> str:
    """Label a bounded, oriented lighting preview supplied by the photo picker."""
    with Image.open(source, formats=["PNG"]) as photo:
        if max(photo.size) > 960:
            raise ValueError("Use a thumbnail for scene previews.")
        return describe(photo).summary


def process(
    source: str,
    destination: str,
    correction: str,
    upscale: bool = False,
    brightness: int = 0,
    shadows: int = 0,
    highlights: int = 0,
    *,
    preferences: PreferenceModel | None = None,
) -> str:
    """Accept an extensionless Photos export or a PNG decoded by ImageIO."""
    with Image.open(source, formats=["JPEG", "PNG"]) as photo:
        if photo.width * photo.height > 26_000_000:
            raise ValueError("Photo exceeds the 26 megapixel limit.")
        if upscale:
            from ..image.upscale import check_size

            check_size(photo, mobile=True)
        # Allow one uncompressed RGBA frame for the next temporary edit.
        required = photo.width * photo.height * (16 if upscale else 4)
        if shutil.disk_usage(Path(destination).parent).free < required:
            raise OSError("Free up storage on this device before enhancing more photos.")
        ImageOps.exif_transpose(photo, in_place=True)
        target, report = app_edit(
            photo,
            correction,
            upscale=upscale,
            mobile=True,
            lighting=Lighting(brightness, shadows, highlights),
            preferences=preferences,
        )
        if upscale or report["method"] != "original":
            output = Path(destination)
            save_photo(output, target, photo, exif=capture_metadata(photo, target))
            report["output"] = output.name
    return json.dumps(report, allow_nan=False)
