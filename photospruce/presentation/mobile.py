"""Entry point called by the embedded interpreter. All paths are app-private."""

import json
from pathlib import Path

from PIL import Image, ImageOps

from ..image.photos import save_photo
from ..orchestration.automatic import enhance


def process(source: str, destination: str, correction: str, upscale: bool = False) -> str:
    """Accept an extensionless Photos export or a PNG decoded by ImageIO."""
    with Image.open(source, formats=["JPEG", "PNG"]) as photo:
        if photo.width * photo.height > 26_000_000:
            raise ValueError("Photo exceeds the 26 megapixel limit.")
        ImageOps.exif_transpose(photo, in_place=True)
        target, report, _ = enhance(photo, None, correction, "auto", review_sheet=False)
        if upscale:
            from ..image.upscale import upscale as double

            target = double(target, mobile=True, original=photo, report=report)
            report["upscale_backend"] = target.info["upscale_backend"]
        if upscale or report["method"] != "original":
            output = Path(destination)
            # Preserve the colour profile and PNG transparency, without exporting GPS data.
            photo.getexif().clear()
            save_photo(output, target, photo)
            report["output"] = output.name
    return json.dumps(report, allow_nan=False)
