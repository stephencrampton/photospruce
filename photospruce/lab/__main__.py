"""PhotoSpruce Lab. Print a comparison without modifying files."""

import argparse
import json
import math
import sys
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path

from ..image.faithful import PRESETS
from ..image.photos import load_photo
from . import PSNR, REGIONAL, SSIM, compare, preset, pyiqa_metric
from .evaluation import PYIQA


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument(
        "--reference", type=Path, help="Aligned clean target for full-reference metrics"
    )
    parser.add_argument(
        "--correction", choices=("conservative", "aggressive"), default="conservative"
    )
    parser.add_argument("--preset", action="append", choices=PRESETS, default=[])
    parser.add_argument("--metric", action="append", choices=("psnr", "ssim", *PYIQA), default=[])
    parser.add_argument("--veto-regressions", action="store_true")
    args = parser.parse_args(argv)
    local = {"psnr": PSNR, "ssim": SSIM}
    metrics = [local.get(name) or pyiqa_metric(name) for name in args.metric]
    if not metrics and args.reference:
        metrics = [PSNR, SSIM]
    if any(m.needs_reference for m in metrics) and not args.reference:
        parser.error("PSNR, SSIM and LPIPS require --reference")
    try:
        # Weight download messages from PyIQA belong on stderr, outside the JSON.
        with redirect_stdout(sys.stderr):
            result = compare(
                load_photo(args.photo),
                correction=args.correction,
                methods=[REGIONAL, *map(preset, args.preset)],
                metrics=metrics,
                reference=load_photo(args.reference) if args.reference else None,
                veto_regressions=args.veto_regressions,
            )
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    trials = {name: asdict(trial) for name, trial in result.trials.items()}
    for trial in trials.values():
        if trial["measurements"].get("psnr") == math.inf:
            trial["measurements"]["psnr"] = "Infinity"
    print(
        json.dumps(
            dict(
                correction=args.correction,
                lower_better=[m.name for m in metrics if m.lower_better],
                winner=result.winner,
                skipped=result.skipped,
                trials=trials,
            ),
            allow_nan=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
