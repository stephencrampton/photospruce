"""Serial viewer jobs and cleanup of their temporary files."""

from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ..constants import MODEL_LABELS
from ..image.comparison import Results, compare_models
from ..image.photos import load_photo, save_photo
from ..methods import enhance_image

if TYPE_CHECKING:
    from fastapi import FastAPI

MAX_PIXELS = 24_000_000
TTL = 600


@dataclass
class Job:
    folder: tempfile.TemporaryDirectory
    source: Path
    model: str
    strength: float
    preview: int | None
    compare: bool = False
    upscale: bool = False
    active: str | None = None
    results: Results = field(default_factory=Results)
    status: str = "queued"
    error: str | None = None
    expires: float | None = None


def process(job: Job) -> None:
    """Write the before image and the requested comparison or enhanced result."""

    def progress(model: str) -> None:
        job.active = MODEL_LABELS[model]

    photo = load_photo(job.source, job.preview, max_pixels=MAX_PIXELS)
    save_photo(job.source.parent / "before.png", photo.convert("RGB"), photo)
    if job.compare:
        job.results = compare_models(
            photo,
            job.source.parent / "sheet.png",
            strength=job.strength,
            low_ram=True,
            progress=progress,
        )
        return
    target = enhance_image(photo, model=job.model, strength=job.strength, low_ram=True)
    if job.upscale:
        from ..image.upscale import upscale

        target = upscale(target, original=photo)
    save_photo(job.source.parent / "after.png", target, photo)


async def worker(queue: asyncio.Queue[Job]) -> None:
    """Process viewer jobs one at a time without blocking the event loop."""
    while True:
        job = await queue.get()
        job.status = "processing"
        try:
            await asyncio.to_thread(process, job)
            job.status = "done"
        except Exception as exc:
            logging.exception("Enhancement failed")
            job.status = "failed"
            job.error = str(exc) if isinstance(exc, RuntimeError) else "Cannot process this photo."
        finally:
            job.active = None
            job.expires = time.monotonic() + TTL
            queue.task_done()


async def expire(jobs: dict[str, Job]) -> None:
    while True:
        await asyncio.sleep(15)
        for key, job in list(jobs.items()):
            if job.expires is not None and job.expires <= time.monotonic():
                jobs.pop(key).folder.cleanup()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Own the queue, background tasks and temporary folders for one viewer instance."""
    app.state.jobs = {}
    app.state.queue = asyncio.Queue(maxsize=4)
    tasks = [
        asyncio.create_task(worker(app.state.queue)),
        asyncio.create_task(expire(app.state.jobs)),
    ]
    try:
        yield
    finally:
        await app.state.queue.join()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for job in app.state.jobs.values():
            job.folder.cleanup()
