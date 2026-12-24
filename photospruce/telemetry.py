"""Local collection telemetry. Only explicitly selected fields leave the job queue."""

import hashlib
import json
import logging
import os
import platform
import sqlite3
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from logging.handlers import RotatingFileHandler
from pathlib import Path

import psutil
from filelock import FileLock

_active = ContextVar("stage_samples", default=None)


def directory():
    if path := os.getenv("PHOTOSPRUCE_DATA_DIR"):
        return Path(path).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/PhotoSpruce"
    if os.name == "nt":
        return Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "PhotoSpruce"
    return Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state")) / "photospruce"


def connect():
    folder = directory()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "metrics.sqlite", timeout=2)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value BLOB);
        CREATE TABLE IF NOT EXISTS runs(
          id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, version TEXT, system TEXT,
          mode TEXT, logging TEXT, hardware TEXT, status TEXT, wall REAL, totals TEXT);
        CREATE TABLE IF NOT EXISTS observations(
          run INTEGER, ordinal INTEGER, image TEXT, status TEXT, method TEXT,
          detail TEXT, stages TEXT, PRIMARY KEY(run,ordinal));
        """)
        with db:
            db.execute("INSERT OR IGNORE INTO settings VALUES('salt',?)", (os.urandom(32),))
        return db
    except Exception:
        db.close()
        raise


def rss():
    try:
        return psutil.Process().memory_info().rss / 1048576
    except (psutil.Error, OSError):
        return None


@contextmanager
def stage(name):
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


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Journal(RotatingFileHandler):
    def emit(self, record):
        with FileLock(str(directory() / "events.lock"), timeout=0.2):
            super().emit(record)
            if self.stream:
                self.stream.close()
                self.stream = None

    def handleError(self, record):
        raise OSError("Log unavailable")


class Session:
    def __init__(self, args):
        self.db = self.handler = self.id = None
        self.level = args.log_level
        self.pending = []
        self.ordinal = 0
        self.start = time.monotonic()
        if self.level != "off":
            try:
                directory().mkdir(mode=0o700, parents=True, exist_ok=True)
                self.handler = Journal(
                    directory() / "events.jsonl",
                    maxBytes=1024 * 1024,
                    backupCount=3,
                    delay=True,
                    encoding="utf8",
                )
            except OSError:
                self.warn("logging")
        if not args.no_metrics:
            try:
                self.db = connect()
                self.salt = self.db.execute(
                    "SELECT value FROM settings WHERE key='salt'"
                ).fetchone()[0]
                try:
                    release = version("photospruce")
                except PackageNotFoundError:
                    release = "source"
                mode = "manual" if args.choose else "independent" if args.independent else "auto"
                if getattr(args, "mode", "fast") == "quality" and not args.choose:
                    mode = "quality-" + args.correction
                with self.db:
                    self.id = self.db.execute(
                        "INSERT INTO runs(started,version,system,mode,logging,status) VALUES(?,?,?,?,?,?)",
                        (now(), release, platform.system(), mode, self.level, "running"),
                    ).lastrowid
            except (OSError, sqlite3.Error, TypeError):
                self.disable()
        self.event("INFO", "started")

    def warn(self, what):
        print(f"PhotoSpruce {what} unavailable. Continuing without it.", file=sys.stderr)

    def disable(self):
        if self.db:
            self.db.close()
        self.db = None
        self.warn("metrics")

    def event(self, level, event, **fields):
        if not self.handler or logging.getLevelName(level) < logging.getLevelName(
            self.level.upper()
        ):
            return
        try:
            message = json.dumps(dict(time=now(), level=level, event=event, run=self.id, **fields))
            self.handler.emit(logging.makeLogRecord({"msg": message}))
        except (OSError, TimeoutError):
            self.handler.close()
            self.handler = None
            self.warn("logging")

    @contextmanager
    def measure(self):
        self.samples = {}
        token = _active.set(self.samples if self.db else None)
        try:
            yield
        finally:
            _active.reset(token)

    def record(self, source, status, r, manual):
        self.ordinal += 1
        if status == "failed":
            self.event("ERROR", "failed", ordinal=self.ordinal)
        elif r.get("errors"):
            self.event("WARNING", "model_unavailable", ordinal=self.ordinal)
        else:
            self.event(
                "DEBUG", "decision", ordinal=self.ordinal, method=r.get("method"), status=status
            )
        if not self.db:
            return
        try:
            image = None
            if status != "failed":
                with source.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").digest()
                image = hashlib.blake2b(digest, key=self.salt, digest_size=16).hexdigest()
            detail = {
                k: r[k]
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
                    "individual_skip",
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
                if k in r
            }
            detail["manual"] = manual
            detail["errors"] = list(r.get("errors", {}))
            self.pending.append(
                (
                    self.id,
                    self.ordinal,
                    image,
                    status,
                    r.get("method"),
                    json.dumps(detail),
                    json.dumps(self.samples),
                )
            )
            if len(self.pending) >= 25:
                self.flush()
        except (OSError, sqlite3.Error, ValueError, TypeError):
            self.disable()

    def flush(self):
        with self.db:
            self.db.executemany("INSERT INTO observations VALUES(?,?,?,?,?,?,?)", self.pending)
        self.pending.clear()

    def finish(self, status, hardware, totals):
        if self.db:
            try:
                self.flush()
                hw = (
                    {
                        k: getattr(hardware, k)
                        for k in ("cores", "threads", "total_mb", "gpu", "name", "cached")
                    }
                    if hardware
                    else {}
                )
                with self.db:
                    self.db.execute(
                        "UPDATE runs SET status=?,hardware=?,wall=?,totals=? WHERE id=?",
                        (
                            status,
                            json.dumps(hw),
                            time.monotonic() - self.start,
                            json.dumps(totals),
                            self.id,
                        ),
                    )
            except (sqlite3.Error, OSError):
                self.disable()
        self.event("INFO", status, **totals)
        self.finished = True

    def close(self):
        if not getattr(self, "finished", False):
            self.finish("interrupted", None, {})
        if self.db:
            self.db.close()
        if self.handler:
            self.handler.close()
