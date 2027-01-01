"""Shared offline policy for the app and Lab. Inspect, plan, render and verify."""

import time
from dataclasses import asdict, dataclass

import cv2
import numpy as np
from PIL import Image

from .. import faces
from ..color import balance as color_balance
from ..constants import APP_PRESETS
from ..eval.diagnostics import (
    Diagnostics,
    Regions,
    measure,
    native_boxes,
    overview,
    preview,
    screen_periods,
)
from ..eval.quality import review_signals, validate_candidate
from ..image.regional import Denoiser, original, render_quality
from ..image.restoration import Lighting, Plan, plan_for
from ..timing import stage
from .preferences import PreferenceModel, apply_offsets, features
from .scene import Scene, classify, resolve


@dataclass
class Analysis:
    small: np.ndarray
    regions: Regions
    before: Diagnostics
    plan: Plan
    balance: color_balance.Balance | None
    screen: tuple[float, float] | None
    correction: str
    scene: Scene | None
    offsets: dict[str, int] | None

    @property
    def try_regional(self) -> bool:
        return self.balance is not None or needs_work(self.before, self.plan)


def inspect_photo(
    image: Image.Image,
    correction: str,
    dehaze: str = "auto",
    *,
    lighting: Lighting = Lighting(),
    preferences: PreferenceModel | None = None,
) -> Analysis:
    if preferences is not None and correction != "adaptive":
        raise ValueError("Use adaptive correction with a preference profile")
    if correction not in APP_PRESETS:
        raise ValueError("Unknown correction. Choose from " + ", ".join(APP_PRESETS))
    if dehaze not in ("auto", "off", "on"):
        raise ValueError("Choose auto, off or on for dehaze")
    with stage("features"):
        small = overview(image)
        y = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        flat, texture = native_boxes(y, image.size)
        original_preview = preview(image)
    with stage("faces"):
        regions = Regions(flat, texture, faces.detect(small))
    with stage("diagnostics"):
        before = measure(image, small, regions)
        scene = classify(y, regions.faces) if correction == "adaptive" else None
        correction, lighting = resolve(correction, scene, lighting)
        plan = plan_for(before, correction, dehaze)
        plan.lighting = lighting
        offsets = None
        if preferences is not None:
            offsets = preferences.predict(features(small, regions, before))
            apply_offsets(plan, offsets)
        # Persistent colour across multiple tonal bands can survive RGB offsets.
        balance = color_balance.estimate(original_preview)
        screen = (
            screen_periods(image, flat)
            if before.medium > 4.5 and before.medium > 0.85 * before.fine
            else None
        )
    return Analysis(small, regions, before, plan, balance, screen, correction, scene, offsets)


def wants_model(d: Diagnostics) -> bool:
    """Reserve the neural guide for grain. The local deblock filter handles JPEG edges."""
    return d.grain >= 2.2


def needs_work(d: Diagnostics, plan: Plan) -> bool:
    if d.white - d.black < 12 and d.grain < 1:
        return False
    return (
        (plan.strength == 1 and d.white - d.black >= 12)
        or plan.shadow_lift >= 1
        or plan.haze > 0.04
        or d.white < 226
        or d.grain > 1
        or d.block > 0.4
        or d.face_light is not None
        or (d.softness > 0.35 and d.detail > 2)
    )


def enhance(
    image: Image.Image,
    worker: Denoiser | None,
    correction: str,
    dehaze: str,
    forced: str | None = None,
    *,
    review_sheet: bool = True,
    lighting: Lighting = Lighting(),
    preferences: PreferenceModel | None = None,
) -> tuple[Image.Image, dict[str, object], Image.Image | None]:
    """Run Quality correction and return the accepted image, report and optional review sheet."""
    start = time.perf_counter()
    name = "quality-" + correction
    if forced and forced not in ("original", name):
        raise ValueError("Use the same Quality correction as the reviewed run")
    analysis = inspect_photo(image, correction, dehaze, lighting=lighting, preferences=preferences)
    before, plan, regions = analysis.before, analysis.plan, analysis.regions
    adjusted = plan.lighting != Lighting()
    small, balance, screen = analysis.small, analysis.balance, analysis.screen
    preview_s = time.perf_counter() - start
    errors = {}
    reasons = []
    guide_size = None
    scores = {"original": 0.0}
    method = "original"
    target = original(image)
    after = before
    mix = 0.0
    trial = forced == name or (not forced and (analysis.try_regional or adjusted))
    review = None
    render_info = {}
    if trial:
        use_model = worker is not None and min(image.size) >= 64 and wants_model(before)
        candidate, guide_size, errors = render_quality(
            image, small, regions, before, plan, screen, balance, worker if use_model else None
        )
        render_info = {
            key: candidate.info[key]
            for key in ("render_backend", "tile_workers", "face_detail_attempts")
            if key in candidate.info
        }
        with stage("validation"):
            candidate, result, mix, scores[name], reasons = validate_candidate(
                image,
                candidate,
                before,
                regions,
                balance,
                forced,
                # A requested lighting change can be useful without increasing contrast.
                offer_weak=analysis.correction == "aggressive" or adjusted,
            )
        render_info["candidate_face_compatibility"] = result.face_compatibility
        if errors:
            reasons.insert(0, "model unavailable")
        if mix:
            method, target, after = name, candidate, result
            reasons.extend(review_signals(before, result, screen is not None))
        if reasons and not forced and review_sheet:
            from ..image.sheets import sheet

            review = sheet({"original": preview(image), name: preview(candidate)}, scores)
    report: dict[str, object] = dict(
        method=method,
        face_compatibility=after.face_compatibility if mix else None,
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
            **render_info,
            correction=analysis.correction,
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
    if analysis.offsets is not None:
        report["preference_offsets"] = analysis.offsets
    if analysis.scene is not None:
        report["scene"] = analysis.scene.summary
    return target, report, review


def app_edit(
    image: Image.Image,
    correction: str,
    *,
    upscale: bool = False,
    mobile: bool = False,
    lighting: Lighting = Lighting(),
    preferences: PreferenceModel | None = None,
) -> tuple[Image.Image, dict[str, object]]:
    """Apply the offline settings shared by both Apple apps and spruce auto."""
    target, report, _ = enhance(
        image,
        None,
        correction,
        "auto",
        review_sheet=False,
        lighting=lighting,
        preferences=preferences,
    )
    if upscale:
        from ..image.upscale import upscale as double

        target = double(target, mobile=mobile, original=image, report=report)
        report["upscale_backend"] = target.info["upscale_backend"]
    return target, report
