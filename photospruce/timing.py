"""Optional engine stage timings shared with Lab runs."""

import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from .constants import MIB

StageSamples = dict[str, list[float | None]]
_active: ContextVar[StageSamples | None] = ContextVar("stage_samples", default=None)


def rss() -> float | None:
    import psutil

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
