"""Decode, orient and safely write local photos."""

import sys
from pathlib import Path

from PIL import Image, ImageOps

from ..constants import INPUTS, OUTPUTS

# On iOS ImageIO decodes HEIF before handing pixels to the shared engine.
if sys.platform != "ios":
    from pillow_heif import register_heif_opener

    register_heif_opener()


def enhanced_path(source: Path, preview: bool = False) -> Path:
    suffix = source.suffix if source.suffix.lower() in OUTPUTS else ".jpg"
    return source.with_name(f"{source.stem}_{'preview' if preview else 'enhanced'}{suffix}")


def comparison_path(output: Path) -> Path:
    return output.with_name(output.stem + "_comparison.jpg")


def check_output(path: Path) -> None:
    if path.suffix.lower() not in OUTPUTS:
        raise ValueError("Choose a JPEG or PNG output.")
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"Output already exists: {path}")


def load_photo(
    source: Path, preview: int | None = None, *, max_pixels: int | None = None
) -> Image.Image:
    """Decode a supported image, optionally limit its size and apply EXIF orientation."""
    expected = INPUTS.get(source.suffix.lower())
    if not expected:
        raise ValueError("Choose a JPEG, PNG, HEIC or HEIF photo.")
    if preview is not None and preview < 1:
        raise ValueError("Preview size must be positive.")
    with Image.open(source, formats=[expected]) as original:
        if max_pixels and original.width * original.height > max_pixels:
            raise ValueError("Photo exceeds pixel limit.")
        if preview:
            original.thumbnail((preview, preview), Image.Resampling.LANCZOS)
        return ImageOps.exif_transpose(original)


def save_photo(
    path: Path,
    result: Image.Image,
    original: Image.Image | None = None,
    *,
    exif: Image.Exif | None = None,
) -> None:
    """Create a new file, copying supported metadata and PNG alpha from the original."""
    fmt = OUTPUTS[path.suffix.lower()]
    options: dict[str, int | bytes] = {"quality": 95, "subsampling": 0} if fmt == "JPEG" else {}
    if original is not None:
        if fmt == "PNG" and ("A" in original.getbands() or "transparency" in original.info):
            result = result.copy()
            alpha = original.convert("RGBA").getchannel("A")
            if alpha.size != result.size:
                alpha = alpha.resize(result.size, Image.Resampling.BICUBIC)
            result.putalpha(alpha)
        if exif is None:
            exif = original.getexif()
        if original.mode in {"RGB", "RGBA"} and original.info.get("icc_profile"):
            options["icc_profile"] = original.info["icc_profile"]
    if exif:
        options["exif"] = exif.tobytes()
    # Keep exclusive creation even after preflight, including for symlinks.
    file = path.open("xb")
    try:
        with file:
            result.save(file, format=fmt, **options)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
