"""Collection Quality mode. Measure the defects first, then validate the same regions."""

import time
from dataclasses import asdict

import cv2
import numpy as np
from PIL import Image

from . import colour
from .diagnostics import Regions, faces, measure, native_boxes, overview, screen_periods
from .restoration import plan_for, restore
from .selection import features, samples, sheet
from .telemetry import stage


def wants_model(d):
    # Coarse print texture can survive native pixel filtering. Fast mode uses
    # only a single frequency band and misses these scans.
    return d.grain >= 2.2 or d.block > 1 or (d.fine < 1 and d.coarse > 1.2 and d.block > 0.35)


def needs_work(d, plan):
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


def evidence(a, b):
    # Capped contributions, in heuristic units. Do not reward additional
    # acutance indefinitely or let a big contrast change buy unlimited blur.
    def span(x):
        return min(220, x.white - x.black)

    recovery = (span(b) - span(a)) * 0.05
    texture = np.clip((a.grain - b.grain) * 1.2, -3, 4)
    detail = np.clip(b.detail / max(a.detail, 1) - 1, -0.4, 0.22) * 4
    block = np.clip(a.block - b.block, -1, 1)
    face = 0
    if a.face_light is not None:

        def error(x):
            return max(0, 104 - x.face_light, x.face_light - 178)

        face = (error(a) - error(b)) * 0.07
        face += np.clip((b.face_span - a.face_span) * 0.04, -1, 1)
    return round(float(recovery + texture + detail + block + face), 3)


def unsafe(a, b):
    if b.clip > a.clip + 0.005:
        return "increased clipping"
    if a.detail > 4 and b.detail < a.detail * 0.72 and a.grain < 5:
        return "lost detail"
    if b.grain > max(a.grain * 1.4, a.grain + 1.25):
        return "amplified grain"
    if a.face_light is not None:
        if b.face_span < 0.70 * a.face_span:
            return "lost facial contrast"
        if b.face_light > max(208, a.face_light + 8) or b.face_light < min(74, a.face_light - 8):
            return "face exposure"
    return None


def predict(image, worker):
    # Work at the scale of the grain. The original pixels stay available to
    # the native-resolution edge and colour passes.
    proxy = image.convert("RGB")
    proxy.thumbnail((1280, 1280), Image.Resampling.LANCZOS, reducing_gap=2)
    result = worker(proxy)
    if result.size != proxy.size or result.mode != "RGB":
        raise RuntimeError("Unexpected model result")
    return np.asarray(result)


def enhance(image, worker, correction, dehaze, forced=None):
    start = time.perf_counter()
    name = "quality-" + correction
    if forced and forced not in ("original", name):
        raise ValueError("Use the same Quality correction as the reviewed run")
    with stage("features"):
        small = overview(image)
        y = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        flat, texture = native_boxes(y, image.size)
        parts = samples(image)
        legacy = features(parts)
    with stage("faces"):
        regions = Regions(flat, texture, faces(small))
    with stage("diagnostics"):
        before = measure(image, small, regions)
        plan = plan_for(before, correction, dehaze)
        # Persistent colour across multiple tonal bands can survive RGB offsets.
        balance = colour.estimate(parts[0])
        screen = (
            screen_periods(image, flat)
            if before.medium > 4.5 and before.medium > 0.85 * before.fine
            else None
        )
    preview_s = time.perf_counter() - start
    errors = {}
    reasons = []
    pred = None
    scores = {"original": 0.0}
    method = "original"
    target = image
    after = before
    mix = 0.0
    trial = forced == name or (not forced and (balance is not None or needs_work(before, plan)))
    if trial:
        if worker is not None and wants_model(before) and min(image.size) >= 64:
            with stage("scunet"):
                try:
                    pred = predict(image, worker)
                except (RuntimeError, OSError, cv2.error) as exc:
                    errors["scunet"] = str(exc)
                    reasons.append("model unavailable")
        with stage("render"):
            candidate = restore(image, small, regions, before, plan, pred, screen, balance)
        with stage("validation"):
            result = measure(candidate, overview(candidate), regions)
            risk = unsafe(before, result)
            mix = 1.0
            if risk and not forced:
                reasons.append(risk)
                mix = 0.5
                candidate = Image.blend(image.convert("RGB"), candidate, mix)
                result = measure(candidate, overview(candidate), regions)
                risk = unsafe(before, result)
            scores[name] = evidence(before, result)
            if balance:
                residual_gain = balance.improvement(samples(candidate)[0])
                scores[name] = round(scores[name] + 0.15 * residual_gain, 3)
                if residual_gain <= 0:
                    reasons.append("check colour cast")
            if forced or (not risk and scores[name] > 0):
                method, target, after = name, candidate, result
                if result.grain > before.grain + 0.4:
                    reasons.append("residual grain")
                if result.detail > max(8, 1.7 * before.detail):
                    reasons.append("strong local contrast")
                if screen or result.grain > 4:
                    reasons.append("check texture")
            else:
                mix = 0.0
                reasons.append(risk or "weak regional gain")
    review = None
    if reasons and not forced:
        review = sheet({"original": parts[0], name: samples(candidate)[0]}, scores)
    report = dict(
        method=method,
        features=vars(legacy),
        after=vars(legacy if method == "original" else features(samples(target))),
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
        prior=None,
        individual_skip=not trial and not forced,
        grouping=dict(evidence=None, confirmations=0, shortcut=False, saved_trials=0),
        quality=dict(
            correction=correction,
            dehaze=dehaze,
            faces=len(regions.faces),
            model="scunet" if pred is not None else None,
            model_size=list(pred.shape[1::-1]) if pred is not None else None,
            plan=asdict(plan),
            screen_frequencies=screen,
            balance_shifts=balance.shifts.astype(float).round(2).tolist() if balance else None,
            mix=mix,
            before=before.report(),
            after=after.report(),
        ),
    )
    return target, report, review
