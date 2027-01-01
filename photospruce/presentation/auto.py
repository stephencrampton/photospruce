"""Human-readable progress for the same file jobs as PhotoSpruce.app."""

import argparse
import sys
from collections.abc import Sequence

from .desktop import add_arguments, events


def auto(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="spruce auto",
        description="Enhance a photo or folder locally with the Apple app settings. "
        "Copies go beside the input unless you choose another parent folder.",
    )
    add_arguments(parser)
    args = parser.parse_args(argv)
    photos = []
    failed = False
    try:
        args.source = args.source.expanduser().absolute()
        if args.output_parent is None:
            args.output_parent = args.source.parent
        for event in events(args):
            if "photos" in event:
                photos = event["photos"]
                continue
            index = event["index"]
            progress = f"[{index + 1}/{len(photos)}]"
            if "error" in event:
                failed = True
                print(f"{progress} {photos[index]}: {event['error']}", file=sys.stderr)
                continue
            action = "Copied unchanged" if event["unchanged"] else "Enhanced"
            print(f"{progress} {action}: {event['result']}", flush=True)
            if event.get("scene"):
                print("  " + event["scene"], flush=True)
            if offsets := event.get("preference_offsets"):
                changes = [f"{key} {value:+d}" for key, value in offsets.items() if value]
                print("  Profile: " + (", ".join(changes) or "no adjustment"), flush=True)
            if event["review"]:
                print("  Check result: " + ", ".join(event["review"]), flush=True)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"spruce auto: {exc}", file=sys.stderr)
        return 1
    return int(failed)
