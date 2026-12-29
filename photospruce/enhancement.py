"""Public file and Pillow APIs for a single photo."""

from pathlib import Path

from PIL import Image

from .config import DEFAULT_MODEL, DEFAULT_TIMEOUT, default_strength
from .image.photos import (
    check_output,
    comparison_path,
    enhanced_path,
    load_photo,
    save_photo,
)
from .image.sheets import comparison
from .methods import enhance_image, validate


def write_results(
    original: Image.Image,
    target: Image.Image,
    output: Path,
    strength: float,
    comparisons: tuple[float, ...],
    upscale: bool = False,
) -> None:
    """Save one blend and roll it back if the requested comparison cannot be written."""
    rgb = original.convert("RGB")
    result = Image.blend(rgb, target, strength)
    if upscale:
        from .image.upscale import upscale as double

        result = double(result, original=original)
    save_photo(output, result, original)
    if comparisons:
        try:
            save_photo(comparison_path(output), comparison(rgb, target, comparisons))
        except BaseException:
            output.unlink(missing_ok=True)
            raise


def enhance_file(
    source: Path,
    *,
    model: str = DEFAULT_MODEL,
    strength: float | None = None,
    upscale: bool = False,
    output: Path | None = None,
    preview: int | None = None,
    compare: bool = False,
    strengths: tuple[float, ...] = (),
    low_ram: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> Path:
    """Enhance a photo and optionally write a comparison without overwriting files."""
    if strength is None:
        strength = default_strength(model)
    source = Path(source)
    output = Path(output) if output else enhanced_path(source, preview is not None)
    comparisons = strengths or ((strength,) if compare else ())
    validate(model, strength, timeout, comparisons)
    check_output(output)
    if comparisons:
        check_output(comparison_path(output))
    original = load_photo(source, preview)
    target = enhance_image(
        original,
        model=model,
        strength=1 if any((strength, *comparisons)) else 0,
        low_ram=low_ram,
        timeout=timeout,
    )
    write_results(original, target, output, strength, comparisons, upscale)
    return output
