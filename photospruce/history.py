"""Read local PhotoSpruce run history without opening any photographs."""

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from .telemetry import connect, directory


def table(headers, rows):
    def line(cols):
        return "| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in cols) + " |"

    return "\n".join([line(headers), line(["---"] * len(headers)), *map(line, rows)]) + "\n\n"


def observations(db, run):
    for row in db.execute("SELECT * FROM observations WHERE run=? ORDER BY ordinal", (run,)):
        yield row, json.loads(row["detail"]), json.loads(row["stages"])


def load(db, run):
    if run is None:
        row = db.execute(
            "SELECT * FROM runs WHERE status='finished' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    else:
        row = db.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone()
    if not row:
        raise ValueError("No matching run")
    return row


def summary(db, run):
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


def bottlenecks(db, run):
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
    rows.sort(key=lambda row: -row[2])
    return table(["Stage", "Calls", "Wall s", "CPU s", "Mean ms", "Max end RSS MiB"], rows)


def compare(db, a, b):
    def choices(run):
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


def report(db, run=None, baseline=None):
    current = load(db, run)
    runs = [current] if baseline is None else [load(db, baseline), current]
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
            if p["status"] != "failed" and p["method"] != "original" and "after" in d
        ]
        if edits:
            rows = []
            for feature in ("light", "spread", "cast", "noise", "edge", "clip"):
                means = [
                    sum(d[side][feature] for d in edits) / len(edits)
                    for side in ("features", "after")
                ]
                rows.append([feature, *[round(x, 5) for x in means]])
            text += table(["Edited photos only", "Mean input", "Mean before encoding"], rows)
        text += bottlenecks(db, r["id"])
    return (
        text
        + "Gain is a selection heuristic. Stage CPU is process time. End RSS samples are process snapshots, not allocations. Setup, queue work and metrics writes are outside stage totals.\n"
    )


def main(argv, markdown=False):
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
        with closing(connect()) as db:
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
                        db.execute(
                            "SELECT id,started,version,mode,status,round(wall,3) FROM runs ORDER BY id DESC"
                        ),
                    )
                )
            elif args.action == "clear":
                if not args.yes or args.run is not None:
                    parser.error("Use clear --yes to erase all local history and event logs")
                with db:
                    db.execute("DELETE FROM observations")
                    db.execute("DELETE FROM runs")
                    db.execute("DELETE FROM settings")
                for suffix in ("", ".1", ".2", ".3"):
                    (directory() / ("events.jsonl" + suffix)).unlink(missing_ok=True)
            else:
                run = load(db, args.run)
                if args.action == "summary":
                    print(json.dumps(summary(db, run), indent=2))
                elif args.action == "bottlenecks":
                    print(bottlenecks(db, run["id"]))
                else:
                    writer = csv.writer(sys.stdout)
                    writer.writerow(
                        ["run", "ordinal", "image", "status", "method", "detail", "stages"]
                    )
                    writer.writerows(
                        db.execute(
                            "SELECT * FROM observations WHERE run=? ORDER BY ordinal", (run["id"],)
                        )
                    )
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"PhotoSpruce history unavailable ({exc})\n")
    return 0
