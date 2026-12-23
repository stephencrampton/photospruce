"""Loopback-only local photo queue and comparison viewer."""

import asyncio
import logging
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .comparison import Results, compare_models
from .enhancement import DEFAULT_MODEL, DEFAULT_STRENGTH, enhance_image, validate
from .inference import DEFAULT_TIMEOUT, MODEL_LABELS
from .photos import INPUTS, load_photo, save_photo

MAX_BYTES = 32 * 1024**2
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
    active: str | None = None
    results: Results = field(default_factory=Results)
    status: str = "queued"
    error: str | None = None
    expires: float | None = None

    def progress(self, model: str):
        self.active = MODEL_LABELS[model]

    def process(self):
        photo = load_photo(self.source, self.preview, max_pixels=MAX_PIXELS)
        save_photo(self.source.parent / "before.png", photo.convert("RGB"), photo)
        if self.compare:
            self.results = compare_models(
                photo,
                self.source.parent / "sheet.png",
                strength=self.strength,
                low_ram=True,
                progress=self.progress,
            )
            return
        target = enhance_image(photo, model=self.model, strength=self.strength, low_ram=True)
        save_photo(self.source.parent / "after.png", target, photo)


async def worker(queue):
    while True:
        job = await queue.get()
        job.status = "processing"
        try:
            await asyncio.to_thread(job.process)
            job.status = "done"
        except Exception as exc:
            logging.exception("Enhancement failed")
            job.status = "failed"
            job.error = str(exc) if isinstance(exc, RuntimeError) else "Cannot process this photo."
        finally:
            job.active = None
            job.expires = time.monotonic() + TTL
            queue.task_done()


async def expire(jobs):
    while True:
        await asyncio.sleep(15)
        for key, job in list(jobs.items()):
            if job.expires is not None and job.expires <= time.monotonic():
                jobs.pop(key).folder.cleanup()


@asynccontextmanager
async def lifespan(app):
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


app = FastAPI(
    title="PhotoSpruce", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and origin != f"http://{request.headers['host']}":
        return JSONResponse({"detail": "Use the local viewer."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@app.get("/")
async def viewer():
    page = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("{{default_model}}", DEFAULT_MODEL))


@app.get("/logo.svg")
async def logo():
    return FileResponse(Path(__file__).with_name("logo.svg"), media_type="image/svg+xml")


@app.get("/models")
async def models():
    return MODEL_LABELS


@app.post("/jobs", status_code=202)
async def submit(
    request: Request,
    extension: str,
    preset: str = DEFAULT_MODEL,
    strength: float = Query(DEFAULT_STRENGTH, ge=0, le=1),
    preview: int | None = Query(None, ge=64, le=4096),
    compare_models: bool = False,
):
    suffix = "." + extension.lower()
    if suffix not in INPUTS or request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Send a JPEG, PNG, HEIC or HEIF as application/octet-stream.")
    try:
        validate(preset, strength, DEFAULT_TIMEOUT)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if app.state.queue.full() or len(app.state.jobs) >= 16:
        raise HTTPException(429, "Queue is full. Please try again later.")
    folder = tempfile.TemporaryDirectory(prefix="photo-job-")
    source = Path(folder.name) / ("source" + suffix)
    try:
        with source.open("wb") as file:
            async for chunk in request.stream():
                if file.tell() + len(chunk) > MAX_BYTES:
                    raise HTTPException(413, "Choose a file up to 32 MB.")
                file.write(chunk)
        if not source.stat().st_size:
            raise HTTPException(400, "Empty upload.")
        if app.state.queue.full() or len(app.state.jobs) >= 16:
            raise HTTPException(429, "Queue is full. Please try again later.")
        key = secrets.token_urlsafe(18)
        job = Job(folder, source, preset, strength, preview, compare=compare_models)
        app.state.queue.put_nowait(job)
        app.state.jobs[key] = job
        return {"id": key}
    except BaseException:
        folder.cleanup()
        raise


def find_job(key: str) -> Job:
    if key not in app.state.jobs:
        raise HTTPException(404, "Unknown or expired job.")
    return app.state.jobs[key]


@app.get("/jobs/{key}")
async def status(key: str):
    job = find_job(key)
    payload = {"status": job.status, "error": job.error}
    if job.compare:
        payload.update(
            active=job.active,
            models={name: MODEL_LABELS[name] for name in job.results.files},
            seconds=job.results.seconds,
            errors=job.results.errors,
        )
    return payload


@app.get("/jobs/{key}/{version}")
async def photo(key: str, version: str):
    job = find_job(key)
    if job.status != "done":
        raise HTTPException(409, "Photo is not ready.")
    if version in job.results.files:
        return FileResponse(job.results.files[version])
    if version not in ("before", "sheet" if job.compare else "after"):
        raise HTTPException(404, "Unknown image.")
    return FileResponse(job.source.parent / f"{version}.png")


def main():
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
