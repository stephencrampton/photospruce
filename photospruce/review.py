"""Build an offline, non-destructive comparison of two Quality collections."""

import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote

from .collection import linked, scan


def build(source, conservative, aggressive, destination, previous=None, focus=None):
    """Optional focus maps relative POSIX names to (note, normalized x, normalized y)."""
    focus = focus or {}
    base = destination.parent.resolve()

    def url(path):
        try:
            return quote(Path(os.path.relpath(path.resolve(), base)).as_posix(), safe="/")
        except ValueError:
            return path.resolve().as_uri()  # separate Windows drives

    folders = [source]
    labels = ["Original"]
    if previous:
        folders.append(previous)
        labels.append("Earlier")
    folders.extend([conservative, aggressive])
    labels.extend(["Conservative", "Aggressive"])
    if any(not p.is_dir() or linked(p) for p in folders):
        raise ValueError("Select existing photo directories without links.")
    rows = []
    for relative in scan(source):
        urls = []
        for folder in folders:
            path = folder / relative
            if not path.exists():
                path = path.with_name(path.name + ".jpg")
            if (
                not path.is_file()
                or linked(path)
                or not path.resolve().is_relative_to(folder.resolve())
            ):
                raise ValueError(f"Missing or linked photo in {folder.name}: {relative}")
            urls.append(url(path))
        name = relative.as_posix()
        note, x, y = focus.get(name, ("", 0.5, 0.5))
        rows.append(dict(name=name, urls=urls, note=note, x=x, y=y))
    if not rows:
        raise ValueError("No images to compare")
    order = {key: i for i, key in enumerate(focus)}
    rows.sort(key=lambda r: (order.get(r["name"], len(order)), r["name"]))
    data = json.dumps(dict(labels=labels, photos=rows), ensure_ascii=True).replace("<", "\\u003c")
    template = Path(__file__).with_name("quality_review.html").read_text(encoding="utf-8")
    with destination.open("x", encoding="utf-8") as page:
        page.write(template.replace("/*COLLECTION*/", data))
    return len(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="spruce review",
        description="Create a local side-by-side preference gallery after both Quality runs.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--conservative", type=Path)
    parser.add_argument("--aggressive", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    source = args.source.absolute()
    output = args.output or source.with_name("PhotoSpruce-review-" + source.name + ".html")
    try:
        count = build(
            source,
            args.conservative or source.with_name(source.name + "-enhanced-conservative"),
            args.aggressive or source.with_name(source.name + "-enhanced-aggressive"),
            output,
            args.previous,
        )
        print(f"{count} comparisons in {output}")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"PhotoSpruce: {exc}\n")
    return 0
