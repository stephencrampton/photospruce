"""Decode, orient and safely write local photos."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()
OUTPUTS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}
INPUTS = {**OUTPUTS, ".heic": "HEIF", ".heif": "HEIF"}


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


def load_photo(source: Path, preview: int | None = None, *, max_pixels=None) -> Image.Image:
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


def save_photo(path: Path, result: Image.Image, original: Image.Image | None = None) -> None:
    fmt = OUTPUTS[path.suffix.lower()]
    options = {"quality": 95, "subsampling": 0} if fmt == "JPEG" else {}
    if original is not None:
        if fmt == "PNG" and ("A" in original.getbands() or "transparency" in original.info):
            result = result.copy()
            result.putalpha(original.convert("RGBA").getchannel("A"))
        if exif := original.getexif():
            options["exif"] = exif.tobytes()
        if original.mode in {"RGB", "RGBA"} and original.info.get("icc_profile"):
            options["icc_profile"] = original.info["icc_profile"]
    # Keep exclusive creation even after preflight, including for symlinks.
    file = path.open("xb")
    try:
        with file:
            result.save(file, format=fmt, **options)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def comparison(
    original: Image.Image, target: Image.Image, strengths: tuple[float, ...]
) -> Image.Image:
    """Labelled overview and matching 1:1 centre crops, using one inference."""
    width = 860 if len(strengths) == 1 else 480
    thumb = ImageOps.contain(original, (width, 800))
    w, h = thumb.size
    cw, ch = min(w, original.width), min(300, original.height)
    x, y = (original.width - cw) // 2, (original.height - ch) // 2
    box = (x, y, x + cw, y + ch)
    sheet = Image.new("RGB", ((width + 16) * (len(strengths) + 1) + 16, h + ch + 110), "#182024")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=20)
    after = target.resize(thumb.size, Image.Resampling.LANCZOS)
    for i, strength in enumerate((0, *strengths)):
        left = 16 + i * (width + 16)
        label = "Original" if i == 0 else f"Enhanced   {strength:.1%}"
        draw.text((left, 14), label, font=font)
        sheet.paste(Image.blend(thumb, after, strength), (left + (width - w) // 2, 48))
        draw.text((left, h + 60), "Centre detail   1:1", font=font)
        crop = Image.blend(original.crop(box), target.crop(box), strength)
        sheet.paste(crop, (left + (width - cw) // 2, h + 94))
    if original.info.get("icc_profile"):
        sheet.info["icc_profile"] = original.info["icc_profile"]
    return sheet
