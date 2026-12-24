"""Command-line interface and bounded batch processing."""

import argparse
import sys
import tempfile
import time
from pathlib import Path

import cv2
from PIL import Image

from .comparison import compare_models, model_sheet_path
from .enhancement import (
    AI_PRESETS,
    DEFAULT_MODEL,
    DEFAULT_STRENGTH,
    MODELS,
    PRESETS,
    checkpoint,
    enhance_file,
    finish,
    prepare,
    validate,
    write_results,
)
from .faithful import analyze
from .inference import DEFAULT_TIMEOUT, MODEL_LABELS, read_result, run_model
from .photos import INPUTS, check_output, comparison_path, enhanced_path, load_photo

ERRORS = (OSError, ValueError, RuntimeError, Image.DecompressionBombError, SyntaxError, cv2.error)


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        description="Enhance photos locally with PhotoSpruce.",
        epilog="Run 'spruce web' to start the local viewer or 'spruce collection --help' for folders.",
    )
    cli.add_argument("image", type=Path, help="JPEG, PNG, HEIC, HEIF or batch directory")
    choice = cli.add_mutually_exclusive_group()
    choice.add_argument(
        "--model", choices=MODELS, default=DEFAULT_MODEL, help="Default: %(default)s"
    )
    choice.add_argument("--preset", choices=(*PRESETS, *AI_PRESETS))
    choice.add_argument(
        "--compare-models",
        action="store_true",
        help="Save a labelled sheet and individual PNGs for all four models",
    )
    cli.add_argument(
        "--strength",
        type=float,
        default=DEFAULT_STRENGTH,
        help="Blend for any preset, 0 to 1 (default: %(default)s)",
    )
    cli.add_argument("--compare", action="store_true", help="Write labelled before/after crops")
    cli.add_argument("--strengths", type=float, nargs="+", help="Compare up to six blends")
    cli.add_argument("--preview", type=int, metavar="PIXELS", help="Limit the longest edge")
    destination = cli.add_mutually_exclusive_group()
    destination.add_argument("--output", "-o", type=Path, help="Custom JPEG or PNG file")
    destination.add_argument("--output-dir", type=Path, help="Destination folder")
    cli.add_argument(
        "--batch", action="store_true", help="Process a directory, skipping generated files"
    )
    cli.add_argument(
        "--dry-run", action="store_true", help="Inspect inputs without writing or running AI"
    )
    cli.add_argument(
        "--low-ram", action="store_true", help="Limit MLX cache or reduce SCUNet tile size"
    )
    cli.add_argument(
        "--stats", action="store_true", help="Report elapsed time and peak resident memory"
    )
    cli.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help="Seconds per model invocation (default: %(default)s)",
    )
    return cli


def sources(args):
    if not args.batch:
        return [args.image]
    if args.output:
        raise ValueError("Use --output-dir with --batch.")
    files = sorted(
        p
        for p in args.image.iterdir()
        if p.is_file()
        and p.suffix.lower() in INPUTS
        and not p.stem.lower().endswith(("_enhanced", "_comparison", "_preview"))
    )
    if not files:
        raise ValueError("No supported photos in this directory.")
    return files


def report(output, comparisons):
    print(output)
    if comparisons:
        print(comparison_path(output))


def run_group(jobs, args, preset, comparisons):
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
                    write_results(original, target, output, args.strength, comparisons)
                report(output, comparisons)
            except ERRORS as exc:
                print(f"{source}: {exc}", file=sys.stderr)
                failures += 1
    return failures


def run(args) -> int:
    model = args.preset or args.model
    comparisons = tuple(args.strengths or ([args.strength] if args.compare else []))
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
                photo = load_photo(source, args.preview)
                stats = analyze(photo)
                description = ", ".join(MODEL_LABELS) if args.compare_models else preset
                print(
                    f"{source} ({photo.width}x{photo.height}, brightness {stats.brightness:.0f}, "
                    f"noise {stats.noise:.1f}) -> {output} [{description}, {args.strength:.0%}]"
                    + (" [exists]" if output.exists() else "")
                )
            elif args.compare_models:
                results = compare_models(
                    load_photo(source, args.preview),
                    output,
                    strength=args.strength,
                    timeout=args.timeout,
                    low_ram=args.low_ram,
                    progress=lambda key: print(
                        f"Running {MODEL_LABELS[key]}…", file=sys.stderr, flush=True
                    ),
                )
                for key, message in results.errors.items():
                    print(f"{source} ({key}): {message}", file=sys.stderr)
                failures += int(bool(results.errors))
                print(output, *results.files.values(), sep="\n")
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


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] in ("metrics", "report"):
        from .history import main as history

        return history(argv[1:], markdown=argv[0] == "report")
    if argv[:1] == ["review"]:
        from .review import main as review

        return review(argv[1:])
    if argv[:1] == ["collection"]:
        from .collection import main as collection

        return collection(argv[1:])
    if argv == ["web"]:
        from .server import main as serve

        serve()
        return 0
    cli = parser()
    args = cli.parse_args(argv)
    start = time.monotonic()
    try:
        return run(args)
    except ERRORS as exc:
        cli.exit(1, f"{cli.prog}: {exc}\n")
    finally:
        if args.stats:
            report_stats(time.monotonic() - start)


def report_stats(elapsed: float) -> None:
    message = f"Elapsed {elapsed:.2f}s"
    if sys.platform in {"darwin", "linux"}:
        import resource

        divisor = 1024**2 if sys.platform == "darwin" else 1024
        for name, scope in (("CLI", resource.RUSAGE_SELF), ("child", resource.RUSAGE_CHILDREN)):
            peak = resource.getrusage(scope).ru_maxrss / divisor
            if peak:
                message += f", {name} peak RSS {peak:.0f} MiB"
    print(message, file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
