"""Argument parsing for photo and collection jobs."""

import argparse
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from .config import DEFAULT_MODEL, DEFAULT_TIMEOUT, LOG_LEVELS, default_strength
from .main import main
from .methods import AI_PRESETS, MODELS, PRESETS
from .metrics import report_stats
from .orchestration.batch import ERRORS, run


def parser() -> argparse.ArgumentParser:
    """Build the shared parser for a single photo or a batch directory."""
    cli = argparse.ArgumentParser(
        prog="python -m photospruce" if Path(sys.argv[0]).name == "__main__.py" else None,
        description="Enhance photos locally with PhotoSpruce.",
        epilog=(
            "Use 'spruce auto PHOTO_OR_FOLDER' for the Apple app settings, "
            "'spruce collection --help' for resumable jobs or "
            "'spruce lab --help' to compare treatments."
        ),
    )
    cli.add_argument("image", type=Path, help="JPEG, PNG, HEIC, HEIF or batch directory")
    choice = cli.add_mutually_exclusive_group()
    choice.add_argument(
        "--model", choices=MODELS, default=DEFAULT_MODEL, help="Default: %(default)s"
    )
    choice.add_argument("--preset", choices=("pop", *PRESETS, *AI_PRESETS))
    choice.add_argument(
        "--compare-models",
        action="store_true",
        help="Save a labelled sheet and individual PNGs for all four models",
    )
    cli.add_argument(
        "--strength",
        type=float,
        default=None,
        help="Blend from 0 to 1 (default 1 for Pop, 0.35 for other models)",
    )
    cli.add_argument(
        "--upscale",
        action="store_true",
        help="Use on-device AI to double width and height after correction",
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


def photos(argv: Sequence[str]) -> int:
    """Run a photo command and report optional process statistics, including on failure."""
    cli = parser()
    args = cli.parse_args(argv)
    if args.strength is None:
        args.strength = default_strength(
            "compare" if args.compare_models else args.preset or args.model
        )
    start = time.monotonic()
    try:
        return run(args)
    except ERRORS as exc:
        cli.exit(1, f"{cli.prog}: {exc}\n")
    finally:
        if args.stats:
            report_stats(time.monotonic() - start)


def collection(argv: Sequence[str]) -> int:
    """Check collection options and run paired corrections as separate jobs."""
    from .orchestration.collection import execute

    parser = argparse.ArgumentParser(prog="spruce collection")
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output-dir", type=Path)
    parser.add_argument(
        "--action",
        choices=["run", "pause", "resume", "cancel", "status", "report", "review"],
        default="run",
    )
    parser.add_argument(
        "--mode",
        choices=["quality", "fast"],
        default="quality",
        help="Quality (default) uses regional restoration. Fast runs the previous preset selector.",
    )
    parser.add_argument(
        "--correction",
        choices=["conservative", "aggressive", "both"],
        default=None,
        help="Quality strength. Both runs two separate sibling jobs in sequence.",
    )
    parser.add_argument(
        "--dehaze",
        choices=["auto", "on", "off"],
        default="auto",
        help="Control black-level and local haze correction in Quality mode.",
    )
    parser.add_argument(
        "--neural",
        choices=["auto", "off"],
        default="auto",
        help="Permit cached SCUNet when resources and image evidence allow.",
    )
    parser.add_argument(
        "--upscale", action="store_true", help="Use on-device AI to double width and height"
    )
    parser.add_argument("--choose", nargs=2, metavar=("RELATIVE_PATH", "METHOD"))
    parser.add_argument(
        "--foreground", action="store_true", help="Use normal priority and all OpenCV threads"
    )
    parser.add_argument(
        "--background", action="store_true", help="Detach and log progress in the destination"
    )
    parser.add_argument(
        "--independent",
        action="store_true",
        help="Compare every eligible method for each photo without shoot reuse",
    )
    parser.add_argument(
        "--no-metrics", action="store_true", default=os.getenv("PHOTOSPRUCE_METRICS") == "0"
    )
    parser.add_argument(
        "--log-level",
        choices=LOG_LEVELS,
        default=os.getenv("PHOTOSPRUCE_LOG_LEVEL", "info").lower(),
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.log_level not in LOG_LEVELS:
        parser.error("Invalid log level")
    if args.background and (args.foreground or args.choose or args.action != "run"):
        parser.error("--background starts a normal collection run")
    if args.choose and args.action != "run":
        parser.error("Use --choose separately from --action")
    if args.mode == "fast" and (
        args.dehaze != "auto" or args.correction is not None or args.neural != "auto"
    ):
        parser.error("--correction, --dehaze and --neural are Quality options")
    args.correction = args.correction or (
        "aggressive" if args.mode == "quality" else "conservative"
    )
    if args.correction == "both":
        if args.output_dir or args.choose or args.background or args.action != "run":
            parser.error(
                "Use a single correction for custom destinations, background jobs and job actions"
            )
        for level in ("conservative", "aggressive"):
            args.correction = level
            result = execute(args)
            if result:
                return result
        return 0
    return execute(args)


if __name__ == "__main__":
    raise SystemExit(main())
