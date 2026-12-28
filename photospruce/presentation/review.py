"""Build an offline, non-destructive comparison of two Quality collections."""

import argparse
import html
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import quote

from ..constants import STATIC_DIR
from ..orchestration.files import STATE, linked, scan
from ..orchestration.queue import reviews


def gallery(db, out):
    """Local static gallery. No server, embedded metadata, remote assets or JavaScript."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=out,
        prefix="PhotoSpruce-review-",
        suffix=".html",
        delete=False,
    ) as page:
        page.write(
            '<!doctype html><meta charset="utf-8"><title>PhotoSpruce review</title>'
            "<style>body{background:#f4f7f3;color:#153d30;font:16px system-ui;margin:4%}img{max-width:100%}article{margin:3em 0}</style>"
            "<h1>PhotoSpruce · Review</h1><p>Higher scores suggest a better match. Original is zero. "
            "Use --choose with the relative path and a method shown below to save another version.</p>"
        )
        for row in reviews(db):
            info = json.loads(row["report"])
            image = Path(info["review"])
            if image.parent != Path(STATE) or image.suffix != ".jpg":
                continue
            page.write(
                f"<article><h2>{html.escape(row['path'])}</h2>"
                f"<p>Saved {html.escape(info['method'])} · {html.escape(', '.join(info['scores']))}</p>"
                f'<img loading="lazy" src="{html.escape(image.as_posix())}" alt="Candidate previews"></article>'
            )
    return page.name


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
    template = (STATIC_DIR / "quality_review.html").read_text(encoding="utf-8")
    with destination.open("x", encoding="utf-8") as page:
        page.write(template.replace("/*COLLECTION*/", data))
    return len(rows)


def main(argv=None):
    """Build a local comparison page for the two Quality output folders."""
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
