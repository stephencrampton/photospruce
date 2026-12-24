"""One resumable, filesystem-backed collection per destination."""

import argparse
import html
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from dataclasses import asdict
from itertools import islice
from pathlib import Path

import psutil
from filelock import FileLock, Timeout

from .photos import INPUTS, OUTPUTS, load_photo, save_photo
from .quality import enhance
from .resources import MIB, Meter, detect
from .selection import STRENGTH, select
from .telemetry import Session, stage
from .worker import Worker

STATE = ".photospruce"
VERSION = f"2:{STRENGTH}"
PACKAGES = (".photoslibrary", ".photolibrary", ".aplibrary", ".app", ".bundle", ".framework")


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def scan(root):
    def fail(exc):
        raise exc

    for folder, dirs, names in os.walk(root, onerror=fail):
        base = Path(folder)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and not d.lower().endswith(PACKAGES)
            and not linked(base / d)
            and not (base / d / STATE).exists()
        )
        for name in sorted(names):
            p = base / name
            if (
                not name.startswith(".")
                and p.suffix.lower() in INPUTS
                and not p.stem.lower().endswith(("_enhanced", "_preview", "_comparison"))
                and not linked(p)
                and p.is_file()
            ):
                yield p.relative_to(root)


def signature(path):
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def destination(root, relative):
    path = root
    for part in relative.parent.parts:
        path /= part
        if linked(path):
            raise ValueError(f"Linked destination: {path}")
        path.mkdir(exist_ok=True)
    return path / relative.name


def publish(path, writer):
    """Publish only complete files, without replacing existing destinations."""
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".spruce-") as folder:
        staged = Path(folder) / path.name
        writer(staged)
        try:
            os.link(staged, path)
        except FileExistsError:
            raise
        except OSError:
            # Some removable/network volumes lack hard links. Exclusive creation
            # still protects existing files, even when another writer races us.
            with staged.open("rb") as src, path.open("xb") as dst:
                try:
                    shutil.copyfileobj(src, dst)
                except BaseException:
                    dst.close()
                    path.unlink(missing_ok=True)
                    raise


def initialise(db, root):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS job (id INTEGER PRIMARY KEY, root TEXT, state TEXT);
        CREATE TABLE IF NOT EXISTS queue (path TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS photos (
          path TEXT PRIMARY KEY, fingerprint TEXT, status TEXT, output TEXT,
          output_sig TEXT, report TEXT, choice TEXT);
    """)
    db.execute("INSERT OR IGNORE INTO job VALUES(1,?,'ready')", (str(root),))
    if db.execute("SELECT root FROM job").fetchone()[0] != str(root):
        raise ValueError("This destination belongs to a different source.")
    db.commit()


def state(db, value=None):
    if value:
        with db:
            db.execute("UPDATE job SET state=?", (value,))
    return db.execute("SELECT state FROM job").fetchone()[0]


def summary(db):
    return dict(db.execute("SELECT status,count(*) FROM photos GROUP BY status"))


def inventory(db, root, worker, only):
    # Keep the pending list on disk. A restart reconciles it with the filesystem.
    with db:
        db.execute("DELETE FROM queue")
    files = scan(root)
    while checkpoint(db, worker):
        batch = list(islice(files, 512))
        if not batch:
            break
        with db:
            db.executemany(
                "INSERT INTO queue VALUES (?)",
                [(str(p),) for p in batch if not only or str(p) == only],
            )
    total = db.execute("SELECT count(*) FROM queue").fetchone()[0]
    print(json.dumps(dict(total=total)), flush=True)
    if only and not total:
        raise ValueError("Review input is no longer available")
    while checkpoint(db, worker):
        rows = db.execute("SELECT path FROM queue ORDER BY rowid LIMIT 128").fetchall()
        if not rows:
            break
        for row in rows:
            if not checkpoint(db, worker):
                return
            yield Path(row[0])


def checkpoint(db, worker):
    current = state(db)
    while current == "paused":
        worker.close()
        time.sleep(0.3)
        current = state(db)
    return current == "running"


def recipe(args):
    if args.mode == "fast":
        return VERSION
    return f"quality-v2:{args.correction}:{args.dehaze}:{args.neural}"


def process(source, relative, out, hardware, cohort, forced, fingerprint, report, worker, args):
    available = psutil.virtual_memory().available // MIB
    report["available_mb"] = available
    reserve = max(512, hardware.total_mb // 10)
    limit = min(80_000_000, max(0, (available - reserve) * MIB // 48))
    if limit < 1:
        worker.close()
        raise MemoryError("Insufficient free memory. Resume when memory is available.")
    with stage("decode"):
        image = load_photo(source, None, max_pixels=limit)
    report.update(dimensions=image.size, format=INPUTS[source.suffix.lower()])
    pixels = image.width * image.height
    if shutil.disk_usage(out).free < max(source.stat().st_size, pixels * 5) + 64 * MIB:
        raise OSError("Insufficient disk space")
    allow = args.neural != "off" and hardware.permits_scunet(available, pixels)
    if forced == "scunet" and not allow:
        raise ValueError("SCUNet needs cached weights and sufficient GPU and RAM headroom")
    report.update(pixels=pixels, scunet_eligible=allow)
    if not allow:
        worker.close()
    worker.begin()
    report["mode"] = args.mode
    if args.mode == "quality":
        target, decision, review = enhance(
            image, worker if allow else None, args.correction, args.dehaze, forced
        )
    else:
        target, decision, review = select(
            image, worker if allow else None, cohort, forced, INPUTS[source.suffix.lower()]
        )
    report["gpu_calls"] = worker.calls
    report.update(decision)
    if signature(source) + ":" + recipe(args) != fingerprint or linked(source):
        raise ValueError("Input changed during processing")
    if review:
        # Review sheets are private job artifacts, never scanned as new inputs.
        with tempfile.NamedTemporaryFile(dir=out / STATE, suffix=".jpg", delete=False) as f:
            review.save(f, "JPEG", quality=94)
            report["review"] = str(Path(f.name).relative_to(out))
    if forced:
        relative = relative.with_name(f"{relative.stem}.chosen-{forced}{relative.suffix}")
    if decision["method"] != "original" and relative.suffix.lower() not in OUTPUTS:
        relative = Path(str(relative) + ".jpg")
    path = destination(out, relative)

    def write(staged):
        if decision["method"] == "original":
            shutil.copyfile(source, staged)
        else:
            save_photo(staged, target, image)
        if signature(source) + ":" + recipe(args) != fingerprint:
            raise ValueError("Input changed before publication")

    with stage("publish"):
        publish(path, write)
    return str(relative), signature(path)


def run(db, root, out, args, worker, session):
    start = session.start
    state(db, "running")
    hardware = None
    cohort = None if args.independent else {}
    totals = dict(processed=0, skipped=0, failed=0, saved_trials=0, cpu_s=0.0, peak_rss_mb=0)
    for relative in inventory(db, root, worker, args.choose[0] if args.choose else None):
        key = str(relative)
        source = root / relative
        row = db.execute("SELECT * FROM photos WHERE path=?", (key,)).fetchone()
        report = {}
        output = output_sig = fingerprint = None
        meter = None
        choice = row["choice"] if row else None
        manual = bool(choice)
        session.samples = {}
        try:
            if linked(source) or source.resolve() != source:
                raise ValueError("Source path changed during scan")
            fingerprint = signature(source) + ":" + recipe(args)
            if row and row["status"] in ("done", "review") and not choice:
                previous = out / row["output"]
                if previous.exists() or linked(previous):
                    if (
                        row["fingerprint"] != fingerprint
                        or linked(previous)
                        or signature(previous) != row["output_sig"]
                    ):
                        raise ValueError("Source or output changed. Use a fresh destination.")
                    with db:
                        db.execute("DELETE FROM queue WHERE path=?", (key,))
                    totals["skipped"] += 1
                    continue
            if choice and row["fingerprint"] != fingerprint:
                raise ValueError("Review no longer matches this input")
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO photos VALUES(?,?,'running',NULL,NULL,'{}',?)",
                    (key, fingerprint, choice),
                )
            if hardware is None:
                hardware = detect(not args.foreground)
                print(json.dumps(asdict(hardware)), flush=True)
            report["hardware"] = asdict(hardware)
            with Meter() as meter, session.measure():
                output, output_sig = process(
                    source,
                    relative,
                    out,
                    hardware,
                    cohort,
                    choice,
                    fingerprint,
                    report,
                    worker,
                    args,
                )
            status = "review" if "review" in report else "done"
            totals["processed"] += 1
            totals["saved_trials"] += report["grouping"]["saved_trials"]
            choice = None
        except Exception as exc:
            status = "failed"
            totals["failed"] += 1
            report["error"] = str(exc)
        if meter is not None:
            report.update(meter.metrics)
            totals["cpu_s"] += report["cpu_s"]
            totals["peak_rss_mb"] = max(totals["peak_rss_mb"], report["peak_rss_mb"])
        with db:
            db.execute("DELETE FROM queue WHERE path=?", (key,))
            db.execute(
                "INSERT OR REPLACE INTO photos VALUES(?,?,?,?,?,?,?)",
                (key, fingerprint, status, output, output_sig, json.dumps(report), choice),
            )
        session.record(source, status, report, manual)
        print(json.dumps(dict(path=key, status=status, **report)), flush=True)
    with db:
        db.execute("UPDATE job SET state='finished' WHERE state!='cancelled'")
    session.finish(state(db), hardware, totals)
    print(
        json.dumps(
            dict(
                metrics_run=session.id,
                mode=args.mode,
                correction=args.correction if args.mode == "quality" else None,
                state=state(db),
                wall_s=round(time.monotonic() - start, 3),
                queue=summary(db),
                **totals,
            )
        ),
        flush=True,
    )
    return 130 if state(db) == "cancelled" else int(bool(totals["failed"]))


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
        for row in db.execute("SELECT * FROM photos WHERE status='review' ORDER BY path"):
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


def launch(root, out, folder, independent, args):
    cmd = [sys.executable, "-m", "photospruce.cli", "collection", str(root), "-o", str(out)]
    cmd.extend(
        [
            "--log-level",
            args.log_level,
            "--mode",
            args.mode,
            "--correction",
            args.correction,
            "--neural",
            args.neural,
            "--dehaze",
            args.dehaze,
        ]
    )
    if args.no_metrics:
        cmd.append("--no-metrics")
    if independent:
        cmd.append("--independent")
    opts = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".log", delete=False) as log:
        child = subprocess.Popen(
            cmd,
            env={**os.environ, "PHOTOSPRUCE_DETACHED": "1"},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            **opts,
        )
    print(json.dumps(dict(pid=child.pid, log=log.name)))


def main(argv=None):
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
        default="conservative",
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
        choices=["off", "error", "warning", "info", "debug"],
        default=os.getenv("PHOTOSPRUCE_LOG_LEVEL", "info").lower(),
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.log_level not in ("off", "error", "warning", "info", "debug"):
        parser.error("Invalid log level")
    if args.background and (args.foreground or args.choose or args.action != "run"):
        parser.error("--background starts a normal collection run")
    if args.choose and args.action != "run":
        parser.error("Use --choose separately from --action")
    if args.mode == "fast" and (
        args.dehaze != "auto" or args.correction != "conservative" or args.neural != "auto"
    ):
        parser.error("--correction, --dehaze and --neural are Quality options")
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


def execute(args):
    try:
        root = args.source.resolve(strict=True)
        if (
            not root.is_dir()
            or linked(args.source)
            or (root / STATE).exists()
            or any(p.name.lower().endswith(PACKAGES) for p in (root, *root.parents))
        ):
            raise ValueError("Choose a regular source folder outside managed libraries")
        suffix = " - Enhanced" if args.mode == "fast" else "-enhanced-" + args.correction
        destination_root = args.output_dir or root.with_name(root.name + suffix)
        if linked(destination_root):
            raise ValueError("Choose a destination folder instead of a link")
        out = destination_root.resolve()
        if any(p.name.lower().endswith(PACKAGES) for p in (out, *out.parents)):
            raise ValueError("Choose a destination outside managed libraries")
        if out == root or out in root.parents or root in out.parents:
            raise ValueError("Source and destination must be separate trees")
        if args.dry_run:
            print(json.dumps(dict(count=sum(1 for _ in scan(root)), output=str(out))))
            return 0
        folder = out / STATE
        file = folder / "queue.sqlite"
        if linked(folder) or linked(file) or linked(folder / "worker.lock"):
            raise ValueError("Linked queue path")
        if args.action != "run" and not file.is_file():
            raise ValueError("No existing collection")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(file, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            initialise(db, root)
            if args.background:
                with FileLock(str(folder / "worker.lock"), timeout=0):
                    launch(root, out, folder, args.independent, args)
                return 0
            if args.action == "review":
                print(gallery(db, out))
                return 0
            if args.action == "report":
                for row in db.execute("SELECT * FROM photos ORDER BY path"):
                    print(
                        json.dumps(
                            dict(
                                path=row["path"],
                                status=row["status"],
                                output=row["output"],
                                **json.loads(row["report"]),
                            )
                        )
                    )
                return 0
            if args.action != "run":
                desired = {"pause": "paused", "resume": "running", "cancel": "cancelled"}
                if args.action in desired and state(db) in ("running", "paused"):
                    state(db, desired[args.action])
                print(
                    json.dumps(
                        dict(
                            state=state(db),
                            queue=summary(db),
                            remaining=db.execute("SELECT count(*) FROM queue").fetchone()[0],
                        )
                    )
                )
                return 0
            with FileLock(
                str(folder / "worker.lock"), timeout=2 if os.getenv("PHOTOSPRUCE_DETACHED") else 0
            ):
                # Never invalidate previous rows by trying to resume a different recipe.
                previous = db.execute(
                    "SELECT fingerprint FROM photos WHERE fingerprint IS NOT NULL LIMIT 1"
                ).fetchone()
                if previous and previous[0].split(":", 2)[-1] != recipe(args):
                    raise ValueError(
                        "Different processing settings. Use the previous mode/options or a fresh destination."
                    )
                if args.choose:
                    key, method = args.choose
                    row = db.execute(
                        "SELECT * FROM photos WHERE path=? AND status='review'", (key,)
                    ).fetchone()
                    if not row or method not in json.loads(row["report"])["scores"]:
                        raise ValueError("Choose a review path and a listed method")
                    with db:
                        db.execute("UPDATE photos SET choice=? WHERE path=?", (method, key))
                try:
                    with closing(Worker()) as worker, closing(Session(args)) as session:
                        return run(db, root, out, args, worker, session)
                except BaseException:
                    state(db, "interrupted")
                    raise
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, sqlite3.Error, Timeout) as exc:
        print(f"PhotoSpruce: {exc}", file=sys.stderr)
        return 1
