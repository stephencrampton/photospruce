"""Process individual photos or groups that can share one model invocation."""

import sys
import tempfile
from argparse import Namespace
from pathlib import Path

import cv2
from PIL import Image

from ..ai.inference import read_result, run_model
from ..constants import GENERATED_SUFFIXES, INPUTS, MODEL_LABELS
from ..enhancement import enhance_file, write_results
from ..image.comparison import compare_models, model_sheet_path
from ..image.faithful import analyze
from ..image.photos import check_output, comparison_path, enhanced_path, load_photo
from ..methods import AI_PRESETS, checkpoint, finish, prepare, validate

ERRORS = (OSError, ValueError, RuntimeError, Image.DecompressionBombError, SyntaxError, cv2.error)


def sources(args: Namespace) -> list[Path]:
    """List a single input or the supported, non-generated files in a batch folder."""
    if not args.batch:
        return [args.image]
    if args.output:
        raise ValueError("Use --output-dir with --batch.")
    files = sorted(
        p
        for p in args.image.iterdir()
        if p.is_file()
        and p.suffix.lower() in INPUTS
        and not p.stem.lower().endswith(GENERATED_SUFFIXES)
    )
    if not files:
        raise ValueError("No supported photos in this directory.")
    return files


def report(output: Path, comparisons: tuple[float, ...]) -> None:
    print(output)
    if comparisons:
        print(comparison_path(output))


def run_group(
    jobs: list[tuple[Path, Path]], args: Namespace, preset: str, comparisons: tuple[float, ...]
) -> int:
    """Stage individually decoded photos, then load one model per group."""
    failures = 0
    with tempfile.TemporaryDirectory(prefix="photo-batch-") as directory:
        root = Path(directory)
        inputs = root / "inputs"
        inputs.mkdir()
        ready = []
        for index, (source, output) in enumerate(jobs):
            try:
                modified = source.stat().st_mtime_ns
                image = load_photo(source, args.preview)
                prepare(image.convert("RGB"), preset).save(inputs / f"{index}.png")
                ready.append((index, source, output, modified))
                del image
            except ERRORS as exc:
                (inputs / f"{index}.png").unlink(missing_ok=True)
                print(f"{source}: {exc}", file=sys.stderr)
                failures += 1
        if not ready:
            return failures
        try:
            run_model(
                inputs,
                root / "out_{input_name}.png",
                low_ram=args.low_ram,
                timeout=args.timeout,
                model=checkpoint(preset),
            )
        except ERRORS as exc:
            print(f"Batch inference: {exc}", file=sys.stderr)
        for index, source, output, modified in ready:
            try:
                if source.stat().st_mtime_ns != modified:
                    raise ValueError("Input changed during inference. Please retry.")
                original = load_photo(source, args.preview)
                with Image.open(inputs / f"{index}.png") as prepared:
                    ai = read_result(root / f"out_{index}.png", prepared.size)
                    target = finish(prepared, ai, preset)
                    write_results(
                        original, target, output, args.strength, comparisons, args.upscale
                    )
                report(output, comparisons)
            except ERRORS as exc:
                print(f"{source}: {exc}", file=sys.stderr)
                failures += 1
    return failures


def describe(source: Path, output: Path, preset: str, args: Namespace) -> None:
    """Inspect the requested input and destination without running any model."""
    photo = load_photo(source, args.preview)
    stats = analyze(photo)
    description = ", ".join(MODEL_LABELS) if args.compare_models else preset
    print(
        f"{source} ({photo.width}x{photo.height}, brightness {stats.brightness:.0f}, "
        f"noise {stats.noise:.1f}) -> {output} [{description}, {args.strength:.0%}]"
        + (" [AI 2x]" if args.upscale else "")
        + (" [exists]" if output.exists() else "")
    )


def compare(source: Path, output: Path, args: Namespace) -> int:
    """Report each available model result and count a partial failure once."""
    results = compare_models(
        load_photo(source, args.preview),
        output,
        strength=args.strength,
        timeout=args.timeout,
        low_ram=args.low_ram,
        progress=lambda key: print(f"Running {MODEL_LABELS[key]}…", file=sys.stderr, flush=True),
    )
    for key, message in results.errors.items():
        print(f"{source} ({key}): {message}", file=sys.stderr)
    print(output, *results.files.values(), sep="\n")
    return int(bool(results.errors))


def run(args: Namespace) -> int:
    """Process files independently, grouping up to four AI inputs per subprocess."""
    model = args.preset or args.model
    comparisons = tuple(args.strengths or ([args.strength] if args.compare else []))
    if args.compare_models and args.upscale:
        raise ValueError("Choose a single preset or model for --upscale.")
    if args.compare_models and comparisons:
        raise ValueError(
            "Choose --compare-models alone or use --compare / --strengths for one model."
        )
    preset = validate(model, args.strength, args.timeout, comparisons)
    if args.preview is not None and args.preview < 1:
        raise ValueError("Preview size must be positive.")
    files = sources(args)
    if args.output_dir and not args.dry_run:
        args.output_dir.mkdir(parents=True, exist_ok=True)
    pending = []
    failures = 0
    grouped = args.batch and preset in AI_PRESETS and any((args.strength, *comparisons))
    for i, source in enumerate(files, 1):
        if args.batch:
            print(f"[{i}/{len(files)}] {source.name}", file=sys.stderr, flush=True)
        naming = model_sheet_path if args.compare_models else enhanced_path
        output = args.output or naming(source, args.preview is not None)
        if args.output_dir:
            output = args.output_dir / output.name
        try:
            if args.dry_run:
                describe(source, output, preset, args)
            elif args.compare_models:
                failures += compare(source, output, args)
            elif grouped:
                check_output(output)
                if comparisons:
                    check_output(comparison_path(output))
                pending.append((source, output))
                if len(pending) == 4:
                    group, pending = pending, []
                    failures += run_group(group, args, preset, comparisons)
            else:
                enhance_file(
                    source,
                    model=model,
                    strength=args.strength,
                    output=output,
                    preview=args.preview,
                    strengths=comparisons,
                    upscale=args.upscale,
                    low_ram=args.low_ram,
                    timeout=args.timeout,
                )
                report(output, comparisons)
        except ERRORS as exc:
            print(f"PhotoSpruce: {source}: {exc}", file=sys.stderr)
            failures += 1
    if pending:
        failures += run_group(pending, args, preset, comparisons)
    if args.batch:
        print(f"{len(files)} photos, {failures} failed", file=sys.stderr)
    return int(bool(failures))
