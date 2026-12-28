"""Collection Quality mode. Measure the defects first, then validate the same regions."""

import time
from dataclasses import asdict

import cv2
import numpy as np
from PIL import Image

from .. import faces
from ..color import balance as color_balance
from ..image.restoration import Plan, plan_for
from ..image.sheets import sheet
from ..methods import Denoiser, render_quality
from ..metrics import stage
from .diagnostics import Diagnostics, Regions, measure, native_boxes, overview, screen_periods
from .features import preview


def wants_model(d: Diagnostics) -> bool:
    """Reserve the neural guide for grain. The local deblock filter handles JPEG edges."""
    return d.grain >= 2.2


def needs_work(d: Diagnostics, plan: Plan) -> bool:
    if d.white - d.black < 12 and d.grain < 1:
        return False
    return (
        plan.haze > 0.04
        or d.white < 226
        or d.grain > 1
        or d.block > 0.4
        or d.face_light is not None
        or (d.softness > 0.35 and d.detail > 2)
    )


def evidence(a: Diagnostics, b: Diagnostics) -> float:
    """Score changes measured at the same locations in the original and candidate."""

    # Capped contributions, in heuristic units. Do not reward additional
    # acutance indefinitely or let a big contrast change buy unlimited blur.
    def span(x: Diagnostics) -> float:
        return min(220, x.white - x.black)

    recovery = (span(b) - span(a)) * 0.05
    texture = np.clip((a.grain - b.grain) * 1.2, -3, 4)
    detail = np.clip(b.detail / max(a.detail, 1) - 1, -0.4, 0.22) * 4
    block = np.clip(a.block - b.block, -1, 1)
    face = 0
    if a.face_light is not None and b.face_light is not None:

        def error(light: float) -> float:
            return max(0, 104 - light, light - 178)

        face = (error(a.face_light) - error(b.face_light)) * 0.07
    if a.face_span is not None and b.face_span is not None:
        face += np.clip((b.face_span - a.face_span) * 0.04, -1, 1)
    return round(float(recovery + texture + detail + block + face), 3)


def unsafe(a: Diagnostics, b: Diagnostics) -> str | None:
    """Return the first defect introduced by a candidate, or None if it passes."""
    if b.clip > a.clip + 0.005:
        return "increased clipping"
    if a.detail > 4 and b.detail < a.detail * 0.72 and a.grain < 5:
        return "lost detail"
    if b.grain > max(a.grain * 1.4, a.grain + 1.25):
        return "amplified grain"
    if a.face_span is not None and b.face_span is not None and b.face_span < 0.70 * a.face_span:
        return "lost facial contrast"
    if a.face_light is not None and b.face_light is not None:
        if b.face_light > max(208, a.face_light + 8) or b.face_light < min(74, a.face_light - 8):
            return "face exposure"
    return None


def validate_candidate(
    image: Image.Image,
    candidate: Image.Image,
    before: Diagnostics,
    regions: Regions,
    balance: color_balance.Balance | None,
    forced: str | None,
) -> tuple[Image.Image, Diagnostics, float, float, list[str]]:
    """Retry a risky edit at half strength, then score the version shown for review."""
    reasons = []
    mix = 1.0
    result = measure(candidate, overview(candidate), regions)
    risk = unsafe(before, result)
    if risk and not forced:
        reasons.append(risk)
        mix = 0.5
        candidate = Image.blend(image.convert("RGB"), candidate, mix)
        result = measure(candidate, overview(candidate), regions)
        risk = unsafe(before, result)
    score = evidence(before, result)
    if balance:
        residual_gain = balance.improvement(preview(candidate))
        score = round(score + 0.15 * residual_gain, 3)
        if residual_gain <= 0:
            reasons.append("check colour cast")
    if not forced and (risk or score <= 0):
        mix = 0.0
        reasons.append(risk or "weak regional gain")
    return candidate, result, mix, score, reasons


def enhance(
    image: Image.Image,
    worker: Denoiser | None,
    correction: str,
    dehaze: str,
    forced: str | None = None,
) -> tuple[Image.Image, dict[str, object], Image.Image | None]:
    """Run Quality correction and return the accepted image, report and optional review sheet."""
    start = time.perf_counter()
    name = "quality-" + correction
    if forced and forced not in ("original", name):
        raise ValueError("Use the same Quality correction as the reviewed run")
    with stage("features"):
        small = overview(image)
        y = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        flat, texture = native_boxes(y, image.size)
        original_preview = preview(image)
    with stage("faces"):
        regions = Regions(flat, texture, faces.detect(small))
    with stage("diagnostics"):
        before = measure(image, small, regions)
        plan = plan_for(before, correction, dehaze)
        # Persistent colour across multiple tonal bands can survive RGB offsets.
        balance = color_balance.estimate(original_preview)
        screen = (
            screen_periods(image, flat)
            if before.medium > 4.5 and before.medium > 0.85 * before.fine
            else None
        )
    preview_s = time.perf_counter() - start
    errors = {}
    reasons = []
    guide_size = None
    scores = {"original": 0.0}
    method = "original"
    target = image
    after = before
    mix = 0.0
    trial = forced == name or (not forced and (balance is not None or needs_work(before, plan)))
    review = None
    if trial:
        use_model = worker is not None and min(image.size) >= 64 and wants_model(before)
        candidate, guide_size, errors = render_quality(
            image, small, regions, before, plan, screen, balance, worker if use_model else None
        )
        with stage("validation"):
            candidate, result, mix, scores[name], reasons = validate_candidate(
                image, candidate, before, regions, balance, forced
            )
        if errors:
            reasons.insert(0, "model unavailable")
        if mix:
            method, target, after = name, candidate, result
            if result.grain > before.grain + 0.4:
                reasons.append("residual grain")
            if result.detail > max(8, 1.7 * before.detail):
                reasons.append("strong local contrast")
            if screen or result.grain > 4:
                reasons.append("check texture")
        if reasons and not forced:
            review = sheet({"original": original_preview, name: preview(candidate)}, scores)
    report: dict[str, object] = dict(
        method=method,
        scores=scores,
        score=scores[method],
        full_gain=scores[method],
        proposed=name if trial else "original",
        errors=errors,
        reasons=list(dict.fromkeys(reasons)),
        confidence="manual" if forced else "low" if reasons else "unrated",
        confidence_score=None,
        margin=None,
        preview_s=round(preview_s, 4),
        quality=dict(
            correction=correction,
            dehaze=dehaze,
            faces=len(regions.faces),
            model="scunet" if guide_size is not None else None,
            model_size=guide_size,
            plan=asdict(plan),
            screen_frequencies=screen,
            balance_shifts=balance.shifts.astype(float).round(2).tolist() if balance else None,
            mix=mix,
            before=before.report(),
            after=after.report(),
        ),
    )
    return target, report, review
