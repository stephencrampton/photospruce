"""Shared processing for the Python API, CLI and local server."""

from pathlib import Path

from PIL import Image, ImageFilter

from .faithful import PRESETS, face_mask, faithful
from .inference import DEFAULT_SEEDVR, DEFAULT_TIMEOUT, MODEL_LABELS, mlxgen_path, restore, seedvr2
from .photos import (
    check_output,
    comparison,
    comparison_path,
    enhanced_path,
    load_photo,
    save_photo,
)

DEFAULT_MODEL = "seedvr2" if mlxgen_path() else "faithful"
DEFAULT_STRENGTH = 0.35
MODELS = ("seedvr2", "faithful", "hybrid", *MODEL_LABELS)
ALIASES = {"faithful": "natural", "seedvr2": "ai"}
AI_PRESETS = ("ai", "hybrid", *MODEL_LABELS)


def checkpoint(preset: str) -> str:
    return DEFAULT_SEEDVR if preset in ("ai", "hybrid") else preset


def validate(model: str, strength: float, timeout: int, comparisons: tuple[float, ...] = ()) -> str:
    preset = ALIASES.get(model, model)
    if preset not in PRESETS and preset not in AI_PRESETS:
        raise ValueError(f"Unknown model: {model}")
    if len(comparisons) > 6:
        raise ValueError("Choose at most six comparison strengths.")
    if any(not 0 <= value <= 1 for value in (strength, *comparisons)):
        raise ValueError("strength must be between 0 and 1")
    if timeout < 1:
        raise ValueError("timeout must be positive")
    return preset


def prepare(rgb: Image.Image, preset: str) -> Image.Image:
    return faithful(rgb, "restore") if preset == "hybrid" else rgb


def finish(prepared: Image.Image, ai: Image.Image, preset: str) -> Image.Image:
    if preset != "hybrid":
        return ai
    # Concentrate generative detail at edges and avoid detected faces.
    edges = prepared.convert("L").filter(ImageFilter.FIND_EDGES)
    mask = edges.point(lambda v: min(190, 2 * v)).filter(ImageFilter.GaussianBlur(2))
    mask.paste(0, mask=face_mask(prepared))
    return Image.composite(ai, prepared, mask)


def enhance_image(
    image: Image.Image,
    *,
    model: str = DEFAULT_MODEL,
    strength: float = DEFAULT_STRENGTH,
    low_ram: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> Image.Image:
    """Enhance an oriented Pillow image and return RGB pixels."""
    preset = validate(model, strength, timeout)
    rgb = image.convert("RGB")
    if strength == 0:
        return rgb
    if preset == "scunet":
        target = restore(rgb, model=preset, low_ram=low_ram, timeout=timeout)
    elif preset in AI_PRESETS:
        prepared = prepare(rgb, preset)
        ai = seedvr2(prepared, model=checkpoint(preset), low_ram=low_ram, timeout=timeout)
        target = finish(prepared, ai, preset)
    else:
        target = faithful(rgb, preset)
    return target if strength == 1 else Image.blend(rgb, target, strength)


def write_results(
    original: Image.Image,
    target: Image.Image,
    output: Path,
    strength: float,
    comparisons: tuple[float, ...],
) -> None:
    rgb = original.convert("RGB")
    save_photo(output, Image.blend(rgb, target, strength), original)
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
    strength: float = DEFAULT_STRENGTH,
    output: Path | None = None,
    preview: int | None = None,
    compare: bool = False,
    strengths: tuple[float, ...] = (),
    low_ram: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> Path:
    """Enhance a photo and optionally write a comparison without overwriting files."""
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
    write_results(original, target, output, strength, comparisons)
    return output
