"""Read local PhotoSpruce run history without opening any photographs."""

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from . import db as storage
from . import logging


def table(headers: Collection[str], rows: Iterable[Iterable[object]]) -> str:
    def line(cols: Iterable[object]) -> str:
        return "| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in cols) + " |"

    return "\n".join([line(headers), line(["---"] * len(headers)), *map(line, rows)]) + "\n\n"


def observations(
    db: sqlite3.Connection, run: int
) -> Iterator[tuple[sqlite3.Row, dict[str, Any], dict[str, list[float | None]]]]:
    for row in storage.observations(db, run):
        yield row, json.loads(row["detail"]), json.loads(row["stages"])


def summary(db: sqlite3.Connection, run: sqlite3.Row) -> dict[str, object]:
    counts = Counter()
    signals = []
    for photo, d, _ in observations(db, run["id"]):
        if photo["status"] == "failed":
            continue
        counts["edits"] += photo["method"] != "original"
        counts["reviews"] += photo["status"] == "review"
        counts["trials"] += len(d["scores"]) - 1 + len(d["errors"])
        if photo["method"] != "original":
            signals.append(d["score"])
    t = json.loads(run["totals"] or "{}")
    return {
        "Run": run["id"],
        "Mode": run["mode"],
        "Status": run["status"],
        "Photos": t.get("processed", 0),
        "Skipped": t.get("skipped", 0),
        "Failed": t.get("failed", 0),
        "Wall s": round(run["wall"] or 0, 3),
        "CPU s": round(t.get("cpu_s", 0), 3),
        "Peak MiB": t.get("peak_rss_mb", 0),
        "Trials": counts["trials"],
        "Saved": t.get("saved_trials", 0),
        "Edits": counts["edits"],
        "Review": counts["reviews"],
        "Mean edit gain": round(sum(signals) / len(signals), 3) if signals else "—",
    }


def bottlenecks(db: sqlite3.Connection, run: int) -> str:
    data = defaultdict(list)
    for _, _, samples in observations(db, run):
        for name, value in samples.items():
            data[name].append(value)
    rows = []
    for name, values in data.items():
        wall, cpu, rss = zip(*values, strict=True)
        rows.append(
            [
                name,
                len(values),
                round(sum(wall), 4),
                round(sum(cpu), 4),
                round(1000 * sum(wall) / len(values), 2),
                max((round(x, 1) for x in rss if x is not None), default="—"),
            ]
        )
    rows.sort(key=lambda row: row[2], reverse=True)
    return table(["Stage", "Calls", "Wall s", "CPU s", "Mean ms", "Max end RSS MiB"], rows)


def compare(db: sqlite3.Connection, a: int, b: int) -> str:
    def choices(run: int) -> dict[str, list[tuple[str | None, str, float | None]]]:
        result = defaultdict(list)
        for r, d, _ in observations(db, run):
            if r["image"]:
                result[r["image"]].append((r["method"], r["status"], d.get("score")))
        return result

    x, y = choices(a), choices(b)
    pairs = [p for k in x.keys() & y.keys() for p in zip(x[k], y[k], strict=False)]
    edits = sum(i[0] != j[0] for i, j in pairs)
    flags = sum(i[1] != j[1] for i, j in pairs)
    return f"Matched {len(pairs)} successful inputs by local ID. Method changes {edits}. Review status changes {flags}. Unmatched observations {sum(map(len, x.values())) + sum(map(len, y.values())) - 2 * len(pairs)}. Duplicate inputs are paired in processing order. These comparisons do not verify output bytes.\n\n"


def measurements(edits: list[dict[str, Any]]) -> str:
    """Summarize native Quality diagnostics or Fast features, including older histories."""
    if not edits:
        return ""
    if "quality" in edits[0]:
        pairs = [(edit["quality"]["before"], edit["quality"]["after"]) for edit in edits]
        fields = ("black", "median", "white", "fine", "medium", "coarse", "block", "detail", "clip")
    else:
        pairs = [(edit["features"], edit["after"]) for edit in edits if "after" in edit]
        fields = ("light", "spread", "cast", "noise", "edge", "clip")
    if not pairs:
        return ""
    rows = []
    for name in fields:
        before = sum(a[name] for a, _ in pairs) / len(pairs)
        after = sum(b[name] for _, b in pairs) / len(pairs)
        rows.append([name, round(before, 5), round(after, 5)])
    if "quality" in edits[0]:
        for key in ("face_detail", "face_compatibility"):
            measured = [
                (a[key], b[key])
                for a, b in pairs
                if a.get(key) is not None and b.get(key) is not None
            ]
            if measured:
                rows.append(
                    [
                        f"{key} ({len(measured)} photos)",
                        *[round(sum(v) / len(v), 5) for v in zip(*measured, strict=True)],
                    ]
                )
    return table(["Edited photos only", "Mean input", "Mean before encoding"], rows)


def report(db: sqlite3.Connection, run: int | None = None, baseline: int | None = None) -> str:
    """Build a Markdown report, optionally matching photos to a baseline run."""
    current = storage.load_run(db, run)
    runs = [current] if baseline is None else [storage.load_run(db, baseline), current]
    summaries = [summary(db, r) for r in runs]
    text = f"# PhotoSpruce run {current['id']}\n\n" + table(
        summaries[0].keys(), [s.values() for s in summaries]
    )
    if baseline is not None:
        text += compare(db, baseline, current["id"])
    for r in runs:
        hw = json.loads(r["hardware"] or "{}")
        text += f"## Run {r['id']} · {r['started']}\n\nPhotoSpruce {r['version']} · {r['system']} · {hw.get('cores', '—')} logical CPUs · {hw.get('threads', '—')} threads · {hw.get('total_mb', '—')} MiB · {hw.get('gpu', '—')} · logging {r['logging']}\n\n"
        methods = Counter(
            p["method"] for p, _, _ in observations(db, r["id"]) if p["status"] != "failed"
        )
        text += table(["Selected method", "Photos"], methods.most_common())
        edits = [
            d
            for p, d, _ in observations(db, r["id"])
            if p["status"] != "failed" and p["method"] != "original"
        ]
        text += measurements(edits)
        text += bottlenecks(db, r["id"])
    return (
        text
        + "Gain is a selection heuristic. Stage CPU is process time. End RSS samples are process snapshots, not allocations. Setup, queue work and metrics writes are outside stage totals.\n"
    )


def main(argv: Sequence[str], markdown: bool = False) -> int:
    """Handle metrics commands and optional Markdown output from spruce report."""
    parser = argparse.ArgumentParser(prog="spruce report" if markdown else "spruce metrics")
    if markdown:
        parser.add_argument("--compare", type=int)
        parser.add_argument("-o", "--output", type=Path)
    else:
        parser.add_argument(
            "action", choices=["summary", "history", "compare", "export", "bottlenecks", "clear"]
        )
        parser.add_argument("ids", nargs="*", type=int)
        parser.add_argument("--format", choices=["csv"], default="csv")
        parser.add_argument("--yes", action="store_true")
    parser.add_argument("--run", type=int)
    args = parser.parse_args(argv)
    try:
        with closing(storage.connect()) as db:
            if markdown:
                text = report(db, args.run, args.compare)
                if args.output:
                    with args.output.open("x", encoding="utf8") as f:
                        f.write(text)
                else:
                    sys.stdout.write(text)
                return 0
            if args.action == "compare":
                if len(args.ids) != 2:
                    parser.error("Supply two run IDs")
                print(report(db, args.ids[1], args.ids[0]))
            elif args.ids:
                parser.error("Use --run ID")
            elif args.action == "history":
                print(
                    table(
                        ["Run", "UTC", "Version", "Mode", "Status", "Wall s"],
                        storage.history(db),
                    )
                )
            elif args.action == "clear":
                if not args.yes or args.run is not None:
                    parser.error("Use clear --yes to erase all local history and event logs")
                storage.clear(db)
                logging.clear()
            else:
                run = storage.load_run(db, args.run)
                if args.action == "summary":
                    print(json.dumps(summary(db, run), indent=2))
                elif args.action == "bottlenecks":
                    print(bottlenecks(db, run["id"]))
                else:
                    writer = csv.writer(sys.stdout)
                    writer.writerow(
                        ["run", "ordinal", "image", "status", "method", "detail", "stages"]
                    )
                    writer.writerows(storage.observations(db, run["id"]))
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"PhotoSpruce history unavailable ({exc})\n")
    return 0
