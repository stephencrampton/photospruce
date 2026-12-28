"""Collect optional per-run history and measure process and stage costs."""

from __future__ import annotations

import hashlib
import json
import platform
import sqlite3
import sys
import threading
import time
from argparse import Namespace
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from . import db, logging
from .constants import MIB

if TYPE_CHECKING:
    from .orchestration.resources import Resources

StageSamples = dict[str, list[float | None]]
_active: ContextVar[StageSamples | None] = ContextVar("stage_samples", default=None)


def rss() -> float | None:
    try:
        return psutil.Process().memory_info().rss / MIB
    except (psutil.Error, OSError):
        return None


@contextmanager
def stage(name: str) -> Generator[None, None, None]:
    """Time a named step inside measure(). Outside a measured run this is a no-op."""
    samples = _active.get()
    if samples is None:
        yield
        return
    start = time.perf_counter()
    cpu = time.process_time()
    try:
        yield
    finally:
        samples[name] = [time.perf_counter() - start, time.process_time() - cpu, rss()]


@contextmanager
def measure(run: Run) -> Generator[StageSamples, None, None]:
    """Scope stage samples to one photo, even when processing fails."""
    samples: StageSamples = {}
    token = _active.set(samples if run.connection else None)
    try:
        yield samples
    finally:
        _active.reset(token)


@dataclass
class Run:
    """One collection invocation, including any buffered observations."""

    handler: logging.Journal | None
    start: float = field(default_factory=time.monotonic)
    connection: sqlite3.Connection | None = None
    id: int | None = None
    salt: bytes = b""
    pending: list[tuple] = field(default_factory=list)
    ordinal: int = 0
    finished: bool = False


def disable(run: Run) -> None:
    if run.connection:
        run.connection.close()
        run.connection = None
    logging.warn("metrics")


@contextmanager
def session(args: Namespace) -> Generator[Run, None, None]:
    """Own the log and database for a run. Record interruption on early exit."""
    run = Run(logging.open_journal(args.log_level))
    try:
        if not args.no_metrics:
            try:
                run.connection = db.connect()
                try:
                    release = version("photospruce")
                except PackageNotFoundError:
                    release = "source"
                mode = "manual" if args.choose else "independent" if args.independent else "auto"
                if getattr(args, "mode", "fast") == "quality" and not args.choose:
                    mode = "quality-" + args.correction
                run.id, run.salt = db.start_run(
                    run.connection, logging.now(), release, platform.system(), mode, args.log_level
                )
            except (OSError, sqlite3.Error, TypeError):
                disable(run)
        logging.event(run.handler, run.id, "INFO", "started")
        yield run
    finally:
        if not run.finished:
            finish(run, "interrupted", None, {})
        if run.connection:
            run.connection.close()
        if run.handler:
            run.handler.close()


def observation_detail(report: dict[str, Any], manual: bool) -> dict[str, Any]:
    """Allow only selected measurements and model names into persistent history."""
    detail = {
        k: report[k]
        for k in (
            "mode",
            "quality",
            "features",
            "after",
            "pixels",
            "scores",
            "score",
            "confidence_score",
            "grouping",
            "reasons",
            "cpu_s",
            "wall_s",
            "peak_rss_mb",
            "preview_s",
            "prior",
            "full_gain",
            "dimensions",
            "format",
        )
        if k in report
    }
    detail["manual"] = manual
    detail["errors"] = list(report.get("errors", {}))
    return detail


def record(
    run: Run, source: Path, status: str, report: dict[str, Any], manual: bool, samples: StageSamples
) -> None:
    """Buffer a photo outcome using a local ID so history never needs the path."""
    run.ordinal += 1
    logging.decision(run.handler, run.id, run.ordinal, status, report)
    if not run.connection:
        return
    try:
        image = None
        if status != "failed":
            with source.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").digest()
            image = hashlib.blake2b(digest, key=run.salt, digest_size=16).hexdigest()
        detail = observation_detail(report, manual)
        run.pending.append(
            (
                run.id,
                run.ordinal,
                image,
                status,
                report.get("method"),
                json.dumps(detail),
                json.dumps(samples),
            )
        )
        if len(run.pending) >= 25:
            flush(run)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        disable(run)


def flush(run: Run) -> None:
    if run.connection is None:
        return
    db.save_observations(run.connection, run.pending)
    run.pending.clear()


def finish(run: Run, status: str, hardware: Resources | None, totals: dict[str, float]) -> None:
    """Commit the last batch and record run totals before closing the session."""
    if run.connection and run.id is not None:
        try:
            flush(run)
            keys = ("cores", "threads", "total_mb", "gpu", "name", "cached")
            info = {k: getattr(hardware, k) for k in keys} if hardware else {}
            db.finish_run(
                run.connection, run.id, status, info, time.monotonic() - run.start, totals
            )
        except (sqlite3.Error, OSError):
            disable(run)
    logging.event(run.handler, run.id, "INFO", status, **totals)
    run.finished = True


@contextmanager
def process_usage() -> Generator[dict[str, float], None, None]:
    """Yield a dict filled on exit with elapsed time, process-tree CPU and sampled peak RSS."""
    start = time.perf_counter()
    process = psutil.Process()
    cpu_start = time.process_time()
    child_cpu = {}
    peak = 0
    stop = threading.Event()

    def sample() -> None:
        nonlocal peak
        rss = 0
        try:
            rss = process.memory_info().rss
            for child in process.children(recursive=True):
                with child.oneshot():
                    rss += child.memory_info().rss
                    cpu = child.cpu_times()
                    child_cpu[child.pid] = cpu.user + cpu.system
        except (psutil.Error, OSError):
            pass
        peak = max(peak, rss)

    def monitor() -> None:
        while not stop.wait(0.15):
            sample()

    usage = {}
    sample()
    baseline = child_cpu.copy()
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        yield usage
    finally:
        stop.set()
        thread.join()
        sample()
        wall = time.perf_counter() - start
        cpu = (
            time.process_time()
            - cpu_start
            + sum(max(0, v - baseline.get(k, 0)) for k, v in child_cpu.items())
        )
        usage.update(
            wall_s=round(wall, 4),
            cpu_s=round(cpu, 4),
            cpu_cores=round(cpu / max(wall, 1e-6), 2),
            peak_rss_mb=round(peak / MIB, 1),
        )


def report_stats(elapsed: float) -> None:
    """Print CLI timing and available peak memory figures for --stats."""
    message = f"Elapsed {elapsed:.2f}s"
    if sys.platform in {"darwin", "linux"}:
        import resource

        divisor = 1024**2 if sys.platform == "darwin" else 1024
        for name, scope in (("CLI", resource.RUSAGE_SELF), ("child", resource.RUSAGE_CHILDREN)):
            peak = resource.getrusage(scope).ru_maxrss / divisor
            if peak:
                message += f", {name} peak RSS {peak:.0f} MiB"
    print(message, file=sys.stderr)
