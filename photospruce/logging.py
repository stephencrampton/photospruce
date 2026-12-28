"""Local, rotating JSON events. Keep paths and exception messages out of this log."""

import json
import logging
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler

from filelock import FileLock

from .config import data_directory
from .constants import MIB

BACKUPS = 3


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Journal(RotatingFileHandler):
    """Serialize rotation across processes and release the file after each write."""

    def emit(self, record: logging.LogRecord) -> None:
        with FileLock(str(data_directory() / "events.lock"), timeout=0.2):
            super().emit(record)
            if self.stream:
                self.stream.close()
                self.stream = None

    def handleError(self, record: logging.LogRecord) -> None:
        raise OSError("Log unavailable")


def warn(what: str) -> None:
    print(f"PhotoSpruce {what} unavailable. Continuing without it.", file=sys.stderr)


def open_journal(level: str) -> Journal | None:
    """Open an optional event sink. An unavailable log must never stop a job."""
    if level == "off":
        return None
    try:
        folder = data_directory()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        handler = Journal(
            folder / "events.jsonl", maxBytes=MIB, backupCount=BACKUPS, delay=True, encoding="utf8"
        )
        handler.setLevel(level.upper())
        return handler
    except OSError:
        warn("logging")
        return None


def event(
    handler: Journal | None, run_id: int | None, level: str, name: str, **fields: object
) -> None:
    """Write a structured event, disabling this handler after an I/O failure."""
    if handler is None or logging.getLevelNamesMapping()[level] < handler.level:
        return
    try:
        message = json.dumps(dict(time=now(), level=level, event=name, run=run_id, **fields))
        handler.emit(logging.makeLogRecord({"msg": message}))
    except (OSError, TimeoutError):
        handler.close()
        handler.setLevel(logging.CRITICAL + 1)
        warn("logging")


def decision(
    handler: Journal | None,
    run_id: int | None,
    ordinal: int,
    status: str,
    report: dict[str, object],
) -> None:
    """Log only the outcome, method and ordinal of a photo."""
    if status == "failed":
        event(handler, run_id, "ERROR", "failed", ordinal=ordinal)
    elif report.get("errors"):
        event(handler, run_id, "WARNING", "model_unavailable", ordinal=ordinal)
    else:
        event(
            handler,
            run_id,
            "DEBUG",
            "decision",
            ordinal=ordinal,
            method=report.get("method"),
            status=status,
        )


def clear() -> None:
    """Delete the event journal and its rotated files when clearing history."""
    for index in range(BACKUPS + 1):
        suffix = f".{index}" if index else ""
        (data_directory() / ("events.jsonl" + suffix)).unlink(missing_ok=True)
