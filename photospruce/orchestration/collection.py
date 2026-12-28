"""Process and publish one photo at a time from a resumable collection."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from argparse import Namespace
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

import psutil
from filelock import FileLock, Timeout

from .. import metrics
from ..ai.worker import Worker
from ..config import COLLECTION_STRENGTH
from ..constants import INPUTS, MIB, OUTPUTS
from ..eval.quality import enhance
from ..eval.selection import select
from ..eval.shoots import Group
from ..image.photos import load_photo, save_photo
from ..metrics import stage
from . import queue
from .files import STATE, destination, linked, publish, roots, scan, signature
from .resources import Resources, detect


def recipe(args: Namespace) -> str:
    """Identify settings that must match when a collection is resumed."""
    if args.mode == "fast":
        return f"2:{COLLECTION_STRENGTH}"
    return f"quality-v2:{args.correction}:{args.dehaze}:{args.neural}"


def process(
    source: Path,
    relative: Path,
    out: Path,
    hardware: Resources,
    cohort: dict[int, Group] | None,
    forced: str | None,
    fingerprint: str,
    report: dict[str, Any],
    worker: Worker,
    args: Namespace,
    *,
    save_review: bool = True,
) -> tuple[str, str]:
    """Check resources, evaluate an edit and publish it only if the source is unchanged."""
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
    if review and save_review:
        # Review sheets are private job artifacts, never scanned as new inputs.
        with tempfile.NamedTemporaryFile(dir=out / STATE, suffix=".jpg", delete=False) as f:
            review.save(f, "JPEG", quality=94)
            report["review"] = str(Path(f.name).relative_to(out))
    if forced:
        relative = relative.with_name(f"{relative.stem}.chosen-{forced}{relative.suffix}")
    if decision["method"] != "original" and relative.suffix.lower() not in OUTPUTS:
        relative = Path(str(relative) + ".jpg")
    path = destination(out, relative)

    def write(staged: Path) -> None:
        if decision["method"] == "original":
            shutil.copyfile(source, staged)
        else:
            save_photo(staged, target, image)
        if signature(source) + ":" + recipe(args) != fingerprint:
            raise ValueError("Input changed before publication")

    with stage("publish"):
        publish(path, write)
    return str(relative), signature(path)


def already_processed(row: sqlite3.Row | None, fingerprint: str, out: Path) -> bool:
    """Skip intact results on resume. Never replace a changed original or output."""
    if not row or row["status"] not in ("done", "review") or row["choice"]:
        return False
    previous = out / row["output"]
    if not previous.exists() and not linked(previous):
        return False
    if (
        row["fingerprint"] != fingerprint
        or linked(previous)
        or signature(previous) != row["output_sig"]
    ):
        raise ValueError("Source or output changed. Use a fresh destination.")
    return True


def run(
    db: sqlite3.Connection,
    root: Path,
    out: Path,
    args: Namespace,
    worker: Worker,
    session: metrics.Run,
) -> int:
    """Drain the queue, recording individual failures so later photos can still run."""
    start = session.start
    queue.state(db, "running")
    hardware = None
    cohort = None if args.independent else {}
    totals = dict(processed=0, skipped=0, failed=0, saved_trials=0, cpu_s=0.0, peak_rss_mb=0)
    for relative in queue.inventory(db, root, worker, args.choose[0] if args.choose else None):
        key = str(relative)
        source = root / relative
        row = queue.photo(db, key)
        report: dict[str, Any] = {}
        output = output_sig = fingerprint = None
        usage = None
        choice = row["choice"] if row else None
        manual = bool(choice)
        samples = {}
        try:
            if linked(source) or source.resolve() != source:
                raise ValueError("Source path changed during scan")
            fingerprint = signature(source) + ":" + recipe(args)
            if already_processed(row, fingerprint, out):
                queue.skip(db, key)
                totals["skipped"] += 1
                continue
            if choice and row is not None and row["fingerprint"] != fingerprint:
                raise ValueError("Review no longer matches this input")
            queue.start_photo(db, key, fingerprint, choice)
            if hardware is None:
                hardware = detect(not args.foreground)
                print(json.dumps(asdict(hardware)), flush=True)
            report["hardware"] = asdict(hardware)
            with metrics.process_usage() as usage, metrics.measure(session) as samples:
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
            if args.mode == "fast":
                totals["saved_trials"] += report["grouping"]["saved_trials"]
            choice = None
        except Exception as exc:
            status = "failed"
            totals["failed"] += 1
            report["error"] = str(exc)
        if usage:
            report.update(usage)
            totals["cpu_s"] += report["cpu_s"]
            totals["peak_rss_mb"] = max(totals["peak_rss_mb"], report["peak_rss_mb"])
        queue.finish_photo(db, key, fingerprint, status, output, output_sig, report, choice)
        metrics.record(session, source, status, report, manual, samples)
        print(json.dumps(dict(path=key, status=status, **report)), flush=True)
    status = queue.finish(db)
    metrics.finish(session, status, hardware, totals)
    print(
        json.dumps(
            dict(
                metrics_run=session.id,
                mode=args.mode,
                correction=args.correction if args.mode == "quality" else None,
                state=status,
                wall_s=round(time.monotonic() - start, 3),
                queue=queue.summary(db),
                **totals,
            )
        ),
        flush=True,
    )
    return 130 if status == "cancelled" else int(bool(totals["failed"]))


def launch(root: Path, out: Path, folder: Path, args: Namespace) -> None:
    """Start a detached copy of this command with progress redirected to the job folder."""
    cmd = [sys.executable, "-m", "photospruce", "collection", str(root), "-o", str(out)]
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
    if args.independent:
        cmd.append("--independent")
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".log", delete=False) as log:
        child = subprocess.Popen(
            cmd,
            env={**os.environ, "PHOTOSPRUCE_DETACHED": "1"},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )
    print(json.dumps(dict(pid=child.pid, log=log.name)))


def execute(args: Namespace) -> int:
    """Handle a collection command, locking the destination only for writers."""
    try:
        root, out = roots(args)
        if args.dry_run:
            print(json.dumps(dict(count=sum(1 for _ in scan(root)), output=str(out))))
            return 0
        folder = out / STATE
        with queue.connect(folder, root, create=args.action == "run") as db:
            if args.action == "review":
                from ..presentation.review import gallery

                print(gallery(db, out))
                return 0
            if args.action == "report":
                for report in queue.reports(db):
                    print(json.dumps(report))
                return 0
            if args.action != "run":
                print(json.dumps(queue.control(db, args.action)))
                return 0

            timeout = 2 if os.getenv("PHOTOSPRUCE_DETACHED") else 0
            with FileLock(str(folder / "worker.lock"), timeout=timeout):
                if args.background:
                    launch(root, out, folder, args)
                    return 0
                queue.prepare(db, recipe(args), args.choose)
                try:
                    with closing(Worker()) as worker, metrics.session(args) as session:
                        return run(db, root, out, args, worker, session)
                except BaseException:
                    queue.state(db, "interrupted")
                    raise
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, sqlite3.Error, Timeout) as exc:
        print(f"PhotoSpruce: {exc}", file=sys.stderr)
        return 1
