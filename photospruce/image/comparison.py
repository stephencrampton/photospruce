"""Run the same photo through each model and retain labelled, aligned results."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..config import DEFAULT_STRENGTH, DEFAULT_TIMEOUT
from ..constants import MODEL_LABELS
from ..methods import enhance_image, validate
from .photos import check_output, save_photo


@dataclass
class Results:
    files: dict[str, Path] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    seconds: dict[str, float] = field(default_factory=dict)


def model_sheet_path(source: Path, preview: bool) -> Path:
    suffix = "_preview" if preview else ""
    return source.with_name(f"{source.stem}{suffix}_models_comparison.png")


def compare_models(
    original: Image.Image,
    sheet_path: Path,
    *,
    strength: float = DEFAULT_STRENGTH,
    timeout: int = DEFAULT_TIMEOUT,
    low_ram: bool = False,
    progress: Callable[[str], None] | None = None,
) -> Results:
    """Save individual PNGs and a contact sheet without holding all images in memory."""
    validate("ai", strength, timeout)
    prefix = sheet_path.stem.removesuffix("_models_comparison")
    paths = {key: sheet_path.with_name(f"{prefix}_{key}_enhanced.png") for key in MODEL_LABELS}
    for path in (sheet_path, *paths.values()):
        check_output(path)

    rgb = original.convert("RGB")
    width = 512
    overview = ImageOps.contain(rgb, (width, 720), Image.Resampling.LANCZOS)
    w, h = overview.size
    cw, ch = min(width, original.width), min(384, original.height)
    x, y = (original.width - cw) // 2, (original.height - ch) // 2
    sheet = Image.new("RGB", (16 + (width + 16) * (1 + len(paths)), h + ch + 140), "#152421")
    if original.mode in ("RGB", "RGBA") and original.info.get("icc_profile"):
        sheet.info["icc_profile"] = original.info["icc_profile"]
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.load_default(size=23)
    caption = ImageFont.load_default(size=17)

    def column(index: int, label: str, image: Image.Image | None, detail: str) -> None:
        left = 16 + index * (width + 16)
        draw.text((left, 14), label, font=title, fill="#ffffff")
        draw.text((left, 45), detail, font=caption, fill="#acd5c5")
        if image is None:
            return
        thumb = image.resize((w, h), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (left + (width - w) // 2, 76))
        draw.text((left, h + 90), "Centre detail   1:1", font=caption, fill="#acd5c5")
        sheet.paste(image.crop((x, y, x + cw, y + ch)), (left + (width - cw) // 2, h + 120))

    column(0, "Original", rgb, f"{rgb.width} x {rgb.height} px")
    results = Results()
    for i, (key, path) in enumerate(paths.items(), 1):
        if progress:
            progress(key)
        start = time.monotonic()
        try:
            image = enhance_image(
                rgb, model=key, strength=strength, low_ram=low_ram, timeout=timeout
            )
        except (RuntimeError, OSError, ValueError) as exc:
            results.errors[key] = str(exc)
            column(i, MODEL_LABELS[key], None, "Unavailable")
            continue
        seconds = round(time.monotonic() - start, 2)
        results.seconds[key] = seconds
        save_photo(path, image, original)
        results.files[key] = path
        column(i, MODEL_LABELS[key], image, f"{strength:.1%} strength   /   {seconds:.2f} s")
        del image
    if not results.files:
        raise RuntimeError("All models failed. " + " ".join(results.errors.values()))
    save_photo(sheet_path, sheet)
    return results
