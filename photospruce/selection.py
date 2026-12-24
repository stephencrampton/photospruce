"""Cheap, reference-relative ranking. Scores are heuristics, never probabilities."""

import time
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import colour, shoots
from .enhancement import enhance_image
from .faithful import analyze, face_mask
from .telemetry import stage

STRENGTH = 0.65


def samples(image):
    # Measure tone globally and textures at capture resolution. Use identical
    # locations on the processed image to catch losses hidden by resampling.
    preview = (
        image.copy()
        if max(image.size) <= 384
        else image.resize(
            tuple(max(1, round(n * 384 / max(image.size))) for n in image.size),
            Image.Resampling.LANCZOS,
            reducing_gap=2,
        )
    )
    parts = [preview.convert("RGB")]
    if max(image.size) > 384:
        w, h = image.size
        for fraction in (0.25, 0.65):
            x, y = (int(max(0, n - 160) * fraction) for n in (w, h))
            parts.append(image.crop((x, y, min(w, x + 160), min(h, y + 160))).convert("RGB"))
    return parts


@dataclass
class Features:
    light: float
    spread: float
    cast: float
    noise: float
    edge: float
    clip: float


def features(parts):
    overall = analyze(parts[0])
    noise, edges = [], []
    for patch in parts[1:] or parts:
        noise.append(analyze(patch).noise if patch is not parts[0] else overall.noise)
        gray = cv2.GaussianBlur(np.asarray(patch.convert("L")), (5, 5), 1)
        dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
        dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
        edges.append(np.percentile(cv2.magnitude(dx, dy), 95))
    pixels = np.asarray(parts[0])
    return Features(
        overall.brightness,
        overall.high - overall.low,
        sum(map(abs, overall.cast)),
        float(np.mean(noise)),
        float(np.mean(edges)),
        float(np.mean((pixels <= 1) | (pixels >= 254))),
    )


def gain(before, after, reference, result):
    """Reward correction of deficits only. Penalise clipping, lost edges and drift."""

    def exposure(v):
        return max(0, 85 - v, v - 180)

    tone = exposure(before.light) - exposure(after.light)
    contrast = min(after.spread, 180) - min(before.spread, 180)
    noise = max(0, before.noise - 2) - max(0, after.noise - 2)
    edge_loss = max(0, before.edge * 0.85 - after.edge)
    drift = cv2.norm(np.asarray(reference), np.asarray(result), cv2.NORM_L1) / (
        reference.width * reference.height * 3
    )
    return round(
        float(
            0.65 * tone
            + 0.12 * contrast
            + 1.5 * noise
            + 0.4 * (before.cast - after.cast)
            - 160 * max(0, after.clip - before.clip)
            - 0.3 * edge_loss
            - 0.12 * drift
            - 0.6 * max(0, drift - 12)
        ),
        3,
    )


def gain_ceiling(before):
    """Upper bound on gain even if every deficit disappears without penalties."""
    # Keep in sync with gain(). Colour correction has an extra reward outside gain.
    ceiling = (
        0.65 * max(0, 85 - before.light, before.light - 180)
        + 0.12 * max(0, 180 - before.spread)
        + 1.5 * max(0, before.noise - 2)
        + 0.4 * before.cast
    )
    return round(ceiling, 3)


def original_safe(before, balance):
    return balance is None and gain_ceiling(before) < 0.5


def render(image, method, worker, levels):
    if method == "original":
        return image.convert("RGB")
    if method == "scunet":
        rgb = image.convert("RGB")
        return Image.blend(rgb, worker(rgb), STRENGTH)
    if method == "levels":
        return image.convert("RGB").point(levels * 3)
    return enhance_image(image, model=method, strength=STRENGTH, low_ram=True)


def sheet(previews, scores):
    canvas = Image.new("RGB", (400 * len(previews), 430), "#152c25")
    draw = ImageDraw.Draw(canvas)
    for index, (label, image) in enumerate(previews.items()):
        x = index * 400
        draw.text((x + 10, 10), f"{label}  {scores[label]:+.2f}", fill="white", font_size=17)
        canvas.paste(image, (x + (400 - image.width) // 2, 40 + (384 - image.height) // 2))
    return canvas


def select(image, worker, cohort, forced=None, kind=None):
    allow_model = worker is not None
    start = time.perf_counter()
    with stage("features"):
        parts = samples(image)
        before = features(parts)
    noisy = before.noise >= 5
    with stage("faces"):
        portrait = bool(face_mask(parts[0]).getbbox()) if min(parts[0].size) >= 64 else False
    # Use the same bounded luminance range for all crops and the final render.
    # A shared RGB curve avoids neutralising intentionally warm or cool scenes.
    factor = min(1.5, 180 / max(1, before.spread))
    levels = [
        round(min(255, max(0, before.light + (v - before.light) * factor))) for v in range(256)
    ]
    methods = ["natural"]
    if 35 < before.spread < 155 and 90 <= before.light <= 165 and not noisy:
        methods.append("levels")
    if portrait:
        methods.append("portrait")
    if before.light < 100:
        methods.append("low-light")
    if before.spread < 170 or before.cast > 2:
        methods.append("restore")
    if not portrait and before.light >= 100:
        methods.append("landscape")
    if allow_model and noisy and min(image.size) >= 64:
        methods.append("scunet")
    with stage("colour"):
        balance = colour.estimate(parts[0])
    if balance:
        methods.append("balance")
        if before.light < 85:
            methods.append("balance-light")
    sample = group = evidence = None
    # A zero ceiling rules out even a positive preview. Keep independent
    # and manual runs exhaustive, and never train groups on an inference.
    individual = cohort is not None and not forced and balance is None and gain_ceiling(before) == 0
    with stage("grouping"):
        if cohort is not None and not forced and not individual:
            sample = shoots.profile(image, parts[0], before, methods, kind or image.format)
            group, evidence = shoots.match(cohort, sample)
    prior = group.method if group else None
    confirmations = group.confirmations if group else 0
    needed = 2 if evidence == "capture+visual" else 3
    shortcut = bool(
        group and prior in methods and confirmations >= needed and group.reused < shoots.RECHECK
    )
    safe = original_safe(before, balance)
    # Two full comparisons suffice when the current frame also passes the bound.
    keep = bool(
        prior == "original" and safe and confirmations >= 2 and group.reused < shoots.RECHECK
    )
    if forced in ("balance", "balance-light") and not balance:
        raise ValueError("Colour evidence has changed")
    if forced:
        methods = [] if forced == "original" else [forced]
    previews = {"original": parts[0]}
    scores = {"original": 0.0}
    errors = {}

    def assess(after, preview):
        value = gain(before, after, parts[0], preview)
        if balance:
            value += 0.7 * balance.improvement(preview)
        return round(value, 3)

    def corrected(part, method):
        balanced = balance.apply(part)
        if method == "balance-light":
            return render(balanced, "low-light", worker, levels)
        return balanced

    def evaluate(method):
        with stage("candidate." + method):
            trial_method(method)

    def trial_method(method):
        try:
            if method in ("balance", "balance-light"):
                trial = [corrected(p, method) for p in parts]
            elif method == "scunet":
                # One model startup for the global proxy and native crops.
                width = max(p.width for p in parts)
                strip = Image.new("RGB", (width, sum(p.height for p in parts)))
                boxes = []
                y = 0
                for part in parts:
                    strip.paste(part, (0, y))
                    boxes.append((0, y, part.width, y + part.height))
                    y += part.height
                enhanced = render(strip, method, worker, levels)
                trial = [enhanced.crop(box) for box in boxes]
            else:
                trial = [render(p, method, worker, levels) for p in parts]
            scores[method] = assess(features(trial), trial[0])
            previews[method] = trial[0]
        except (RuntimeError, OSError, cv2.error) as exc:
            if method == forced or method != "scunet":
                raise
            errors[method] = str(exc)

    if shortcut:
        evaluate(prior)
        predicted = scores.get(prior, 0)
        # A weak, unexpectedly different or failed edit restores every candidate.
        shortcut = predicted >= 1 and abs(predicted - group.gain) <= max(1, group.gain * 0.35)
    shortcut = shortcut or keep
    if not shortcut and not individual:
        for method in methods:
            if method not in scores and method not in errors:
                evaluate(method)
    ranked = sorted(scores, key=scores.get, reverse=True)
    winner, runner = (ranked + ["original"])[:2]
    margin = scores[winner] - scores[runner]
    choice = forced or (winner if scores[winner] >= 0.5 else "original")
    report = dict(
        features=vars(before),
        scores=scores,
        margin=round(margin, 3),
        preview_s=round(time.perf_counter() - start, 4),
        errors=errors,
        prior=prior,
        balance_shifts=balance.shifts.astype(float).round(2).tolist() if balance else None,
        grouping=dict(
            evidence=evidence,
            confirmations=confirmations,
            shortcut=shortcut,
            saved_trials=len(methods) - (len(scores) - 1) - len(errors),
        ),
        individual_skip=individual,
        proposed=choice,
    )
    with stage("render"):
        try:
            # For small inputs the proxy already contains every original pixel.
            if len(parts) == 1:
                target = previews[choice]
            elif choice in ("balance", "balance-light"):
                target = corrected(image, choice)
            else:
                target = render(image, choice, worker, levels)
        except (RuntimeError, OSError) as exc:
            if forced or choice != "scunet":
                raise
            errors[choice] = str(exc)
            choice = "original"
            target = render(image, choice, worker, levels)
    with stage("validation"):
        if choice == "original":
            after, measured = before, 0.0
        else:
            final = samples(target)
            after = features(final)
            measured = assess(after, final[0])
    report["full_gain"] = measured
    report["after"] = vars(after)
    reasons = []
    if abs(measured - scores[choice]) > 3:
        reasons.append("preview mismatch")
    if errors:
        reasons.append("model unavailable")
    if choice != "original" and measured < 0.5:
        reasons.append("weak full-size gain")
    if after.clip > before.clip + 0.015:
        reasons.append("increased clipping")
    difference = cv2.norm(
        np.asarray(previews[winner]), np.asarray(previews[runner]), cv2.NORM_L1
    ) / (parts[0].width * parts[0].height * 3)
    # Near ties matter only when users would see a meaningful difference.
    delta = cv2.absdiff(np.asarray(previews[winner]), np.asarray(previews[runner]))
    visible = difference >= 4 or np.mean(delta.max(axis=2) >= 14) >= 0.08
    if margin < 0.6 and visible:
        reasons.append("close alternatives")
    if (
        balance
        and choice not in ("balance", "balance-light")
        and np.max(np.abs(balance.shifts)) >= 10
    ):
        reasons.append("unresolved colour cast")
    report["alternative_difference"] = round(difference, 2)
    # A decision-strength index, not a probability. The weaker of the
    # agreement and separation signals limits the reported confidence.
    separation = min(1, margin / 1.2) if visible else 1
    agreement = max(0, 1 - abs(measured - scores[choice]) / 6)
    confidence = min(separation, agreement)
    if errors or "increased clipping" in reasons or "weak full-size gain" in reasons:
        confidence = 0
    if "unresolved colour cast" in reasons:
        confidence = min(confidence, 0.4)
    report["confidence_score"] = None if forced else round(100 * confidence)

    report["reasons"] = reasons
    review = not forced and bool(reasons)
    if not forced and (measured < 0.5 or "increased clipping" in reasons) and choice != "original":
        choice = "original"
        report["after"] = vars(before)
        target = render(image, choice, worker, levels)
    if sample is not None:
        reliable = not review and choice != "original" and measured >= 1 and margin >= 1
        if choice == "original":
            reliable = safe and not review and winner == "original" and (keep or margin > 0)
        shoots.learn(cohort, sample, group, choice, measured, reliable, shortcut)
    if keep or individual:
        # No runner-up was rendered, so there is no measured separation.
        report.update(margin=None, alternative_difference=None, confidence_score=None)
    report.update(
        method=choice,
        confidence="manual" if forced else "low" if review else "high",
        score=measured if choice != "original" else 0.0,
    )
    return target, report, sheet(previews, scores) if review else None
