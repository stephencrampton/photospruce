"""Loopback-only local photo queue and comparison viewer."""

import secrets
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ..config import DEFAULT_MODEL, DEFAULT_TIMEOUT, default_strength
from ..constants import INPUTS, MODEL_LABELS, STATIC_DIR
from ..methods import validate
from ..orchestration.viewer import Job, lifespan

MAX_BYTES = 32 * 1024**2

app = FastAPI(
    title="PhotoSpruce", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local_only(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    origin = request.headers.get("origin")
    if origin and origin != f"http://{request.headers['host']}":
        return JSONResponse({"detail": "Use the local viewer."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@app.get("/")
async def viewer() -> HTMLResponse:
    page = (STATIC_DIR / "viewer.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("{{default_model}}", DEFAULT_MODEL))


@app.get("/logo.svg")
async def logo() -> FileResponse:
    return FileResponse(STATIC_DIR / "logo.svg", media_type="image/svg+xml")


@app.get("/models")
async def models() -> dict[str, str]:
    return MODEL_LABELS


@app.post("/jobs", status_code=202)
async def submit(
    request: Request,
    extension: str,
    preset: str = DEFAULT_MODEL,
    strength: float | None = Query(None, ge=0, le=1),
    upscale: bool = False,
    preview: int | None = Query(None, ge=64, le=4096),
    compare_models: bool = False,
) -> dict[str, str]:
    """Stage one bounded upload and return its job ID for status polling."""
    suffix = "." + extension.lower()
    if suffix not in INPUTS or request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Send a JPEG, PNG, HEIC or HEIF as application/octet-stream.")
    if compare_models and upscale:
        raise HTTPException(422, "Choose one preset or model for AI 2×.")
    if strength is None:
        strength = default_strength("compare" if compare_models else preset)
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
        job = Job(
            folder, source, preset, strength, preview, compare=compare_models, upscale=upscale
        )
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
async def status(key: str) -> dict[str, object]:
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
async def photo(key: str, version: str) -> FileResponse:
    job = find_job(key)
    if job.status != "done":
        raise HTTPException(409, "Photo is not ready.")
    if version in job.results.files:
        return FileResponse(job.results.files[version])
    if version not in ("before", "sheet" if job.compare else "after"):
        raise HTTPException(404, "Unknown image.")
    return FileResponse(job.source.parent / f"{version}.png")


def main() -> None:
    """Serve the viewer on the local loopback interface only."""
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
