"""PhotoSpruce.app bridge. Send one JSON line per event, keeping pixels on disk."""

import argparse
import json
from collections.abc import Iterator
from pathlib import Path

from ..constants import APP_PRESETS, INPUTS, OUTPUTS
from ..orchestration.files import PACKAGES, STATE, linked, roots, scan, signature


def emit(**event: object) -> None:
    print(json.dumps(event), flush=True)


def selection(source: Path, *, recursive: bool = True) -> tuple[Path, list[Path]]:
    """Use the collection scanner for folders, and allow explicit single files."""
    path = source.resolve(strict=True)
    if linked(source) or any(p.name.lower().endswith(PACKAGES) for p in (path, *path.parents)):
        raise ValueError("Choose photos outside managed libraries and app packages.")
    if path.is_dir() and not (path / STATE).exists():
        return path, list(scan(path, recursive=recursive))
    if path.is_file() and path.suffix.lower() in INPUTS:
        return path.parent, [Path(path.name)]
    raise ValueError("Choose an original folder or a JPEG, PNG, HEIC or HEIF photo.")


def output(args: argparse.Namespace, folder: bool) -> tuple[Path, Path | None]:
    """Reserve a fresh tree, or choose an unused sibling name for a single photo."""
    parent = args.output_parent.resolve(strict=True)
    if not parent.is_dir() or any(
        p.name.lower().endswith(PACKAGES) for p in (parent, *parent.parents)
    ):
        raise ValueError("Choose an output folder outside managed libraries.")
    number = 0
    while True:
        number += 1
        extra = "" if number == 1 else f" {number}"
        if folder:
            args.output_dir = parent / f"{args.source.name} - Enhanced{extra}"
            _, out = roots(args)
            try:
                out.mkdir()
            except FileExistsError:
                continue
            (out / STATE).mkdir()
            return out, None
        name = Path(f"{args.source.stem}{extra}_enhanced{args.source.suffix}")
        paths = [parent / name]
        if name.suffix.lower() not in OUTPUTS:
            paths.append(parent / (name.name + ".jpg"))
        if not any(p.exists() or linked(p) for p in paths):
            return parent, name


def events(args: argparse.Namespace) -> Iterator[dict]:
    """List inputs quickly. Only import the image engine once enhancement starts."""
    root, photos = selection(args.source, recursive=args.recursive)
    if not photos:
        if not args.recursive and args.output_parent is None:
            # Keep the folder open so the user can turn subfolders back on.
            yield dict(photos=[])
            return
        raise ValueError("No supported photos found in this folder.")
    yield dict(photos=[str(root / photo) for photo in photos])
    if args.output_parent is None:
        return

    import psutil

    from ..constants import MIB
    from ..image.photos import capture_metadata
    from ..image.restoration import Lighting
    from ..orchestration.automatic import app_edit
    from ..orchestration.output import decode, save_result
    from ..orchestration.preferences import PreferenceModel

    if args.profile and args.correction != "adaptive":
        raise ValueError("Use --correction adaptive with --profile")
    preferences = PreferenceModel.load(args.profile) if args.profile else None
    lighting = Lighting(args.brightness, args.shadows, args.highlights)
    out, single = output(args, args.source.is_dir())
    for index, photo in enumerate(photos):
        source = root / photo
        try:
            if linked(source) or source.resolve(strict=True) != source:
                raise ValueError("The source path changed. Open the folder again.")
            expected = signature(source)
            memory = psutil.virtual_memory()
            image = decode(source, out, memory.available // MIB, memory.total // MIB)
            target, report = app_edit(
                image,
                args.correction,
                upscale=args.upscale,
                lighting=lighting,
                preferences=preferences,
            )
            unchanged = report["method"] == "original" and not args.upscale
            relative, _ = save_result(
                source,
                single or photo,
                out,
                image,
                target,
                report["method"],
                expected,
                exif=None if unchanged else capture_metadata(image, target),
            )
            del image, target
        except Exception as exc:
            # One unreadable file should not stop the rest of a folder.
            yield dict(index=index, error=str(exc) or type(exc).__name__)
        else:
            yield dict(
                index=index,
                result=str(out / relative),
                unchanged=unchanged,
                upscale_backend=report.get("upscale_backend"),
                review=report["reasons"],
                scene=report.get("scene"),
                preference_offsets=report.get("preference_offsets"),
                face_compatibility=report["face_compatibility"],
            )


def lighting_value(text: str) -> int:
    value = int(text)
    if not -100 <= value <= 100:
        raise argparse.ArgumentTypeError("choose a number between -100 and 100")
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", type=Path, help="Photo or folder (includes subfolders)")
    parser.add_argument("--output-parent", type=Path, help="Existing folder for new copies")
    parser.add_argument("--no-subfolders", dest="recursive", action="store_false")
    parser.add_argument(
        "--correction",
        choices=APP_PRESETS,
        default="aggressive",
        help="Default: %(default)s",
    )
    parser.add_argument(
        "--profile", type=Path, help="Learned JSON profile for --correction adaptive"
    )
    for field in ("brightness", "shadows", "highlights"):
        parser.add_argument(
            "--" + field,
            type=lighting_value,
            default=0,
            metavar="N",
            help="Adjustment relative to the preset (-100 to 100)",
        )
    parser.add_argument("--upscale", action="store_true", help="Double width and height")
    parser.set_defaults(mode="quality")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    try:
        for event in events(parser.parse_args()):
            emit(**event)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        emit(error=str(exc) or type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
