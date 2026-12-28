"""Rank Fast candidates against the original and validate the full-size winner."""

import time
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from ..color import balance as color_balance
from ..faces import face_mask
from ..image.sheets import sheet
from ..methods import Denoiser, render_fast, render_samples
from ..metrics import stage
from . import shoots
from .features import Features, features, samples


def gain(before: Features, after: Features, reference: Image.Image, result: Image.Image) -> float:
    """Reward correction of deficits only. Penalise clipping, lost edges and drift."""

    def exposure(v: float) -> float:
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


def candidate_methods(
    before: Features, portrait: bool, allow_model: bool, balance: color_balance.Balance | None
) -> list[str]:
    """Choose plausible Fast edits, preserving their tie-breaking order."""
    noisy = before.noise >= 5
    methods = ["natural"]
    if 35 < before.spread < 155 and 90 <= before.light <= 165 and not noisy:
        methods.append("levels")
    if portrait:
        methods.append("portrait")
    if before.light < 100:
        methods.append("low-light")
    if before.spread < 170 or before.cast > 2:
        methods.append("restore")
    if allow_model and noisy:
        methods.append("scunet")
    if balance:
        methods.append("balance")
        if before.light < 85:
            methods.append("balance-light")
    return methods


@dataclass
class Ranking:
    """Results of preview trials for one input, including the unchanged original."""

    scores: dict[str, float]
    previews: dict[str, Image.Image]
    errors: dict[str, str]
    winner: str
    runner: str

    @property
    def margin(self) -> float:
        return self.scores[self.winner] - self.scores[self.runner]


def review_signals(
    before: Features,
    after: Features,
    measured: float,
    choice: str,
    ranking: Ranking,
    balance: color_balance.Balance | None,
) -> tuple[list[str], float, int]:
    """Identify risky changes and near ties that are visible in the previews."""
    margin = ranking.margin
    drift = abs(measured - ranking.scores[choice])
    reasons = []
    if drift > 3:
        reasons.append("preview mismatch")
    if ranking.errors:
        reasons.append("model unavailable")
    if choice != "original" and measured < 0.5:
        reasons.append("weak full-size gain")
    if after.clip > before.clip + 0.015:
        reasons.append("increased clipping")
    # Near ties matter only when users would see a meaningful difference.
    winner = np.asarray(ranking.previews[ranking.winner])
    runner = np.asarray(ranking.previews[ranking.runner])
    delta = cv2.absdiff(winner, runner)
    difference = cv2.norm(delta, cv2.NORM_L1) / delta.size
    visible = difference >= 4 or np.mean(delta.max(axis=2) >= 14) >= 0.08
    if margin < 0.6 and visible:
        reasons.append("close alternatives")
    if (
        balance
        and choice not in ("balance", "balance-light")
        and np.max(np.abs(balance.shifts)) >= 10
    ):
        reasons.append("unresolved colour cast")
    # A decision-strength index, not a probability. The weaker of the
    # agreement and separation signals limits the reported confidence.
    separation = min(1, margin / 1.2) if visible else 1
    agreement = max(0, 1 - drift / 6)
    confidence = min(separation, agreement)
    if ranking.errors or "increased clipping" in reasons or "weak full-size gain" in reasons:
        confidence = 0
    if "unresolved colour cast" in reasons:
        confidence = min(confidence, 0.4)
    return reasons, round(difference, 2), round(100 * confidence)


def assess(
    before: Features,
    original: Image.Image,
    trial: list[Image.Image],
    balance: color_balance.Balance | None,
) -> tuple[Features, float]:
    """Score a candidate preview or a full-size result against the same reference."""
    after = features(trial)
    value = gain(before, after, original, trial[0])
    if balance:
        value += 0.7 * balance.improvement(trial[0])
    return after, round(value, 3)


def rank_candidates(
    parts: list[Image.Image],
    before: Features,
    methods: list[str],
    worker: Denoiser | None,
    levels: list[int],
    balance: color_balance.Balance | None,
    *,
    forced: str | None,
    prediction: shoots.Group | None,
) -> tuple[Ranking, bool]:
    """Test the shoot prediction first and reopen the ranking if its gain drifts."""
    previews = {"original": parts[0]}
    scores = {"original": 0.0}
    errors = {}

    def evaluate(method: str) -> None:
        try:
            with stage("candidate." + method):
                trial = render_samples(parts, method, worker, levels, balance)
                scores[method] = assess(before, parts[0], trial, balance)[1]
            previews[method] = trial[0]
        except (RuntimeError, OSError, cv2.error) as exc:
            if method == forced or method != "scunet":
                raise
            errors[method] = str(exc)

    shortcut = False
    if prediction:
        prior = prediction.method
        evaluate(prior)
        predicted = scores.get(prior, 0)
        # A weak, unexpectedly different or failed edit restores every candidate.
        shortcut = predicted >= 1 and abs(predicted - prediction.gain) <= max(
            1, prediction.gain * 0.35
        )
    if not shortcut:
        for method in methods:
            if method not in scores and method not in errors:
                evaluate(method)
    ranked = sorted(scores, key=scores.__getitem__, reverse=True)
    winner, runner = (ranked + ["original"])[:2]
    return Ranking(scores, previews, errors, winner, runner), shortcut


def select(
    image: Image.Image,
    worker: Denoiser | None,
    cohort: dict[int, shoots.Group] | None,
    forced: str | None = None,
    kind: str | None = None,
) -> tuple[Image.Image, dict[str, object], Image.Image | None]:
    """Return the chosen image, decision report and optional review sheet.

    Pass a per-run cohort dictionary to reuse shoot decisions or None for independent trials.
    """
    start = time.perf_counter()
    with stage("features"):
        parts = samples(image)
        before = features(parts)
    with stage("faces"):
        portrait = bool(face_mask(parts[0]).getbbox()) if min(parts[0].size) >= 64 else False
    # Use the same bounded luminance range for all crops and the final render.
    # A shared RGB curve avoids neutralising intentionally warm or cool scenes.
    factor = min(1.5, 180 / max(1, before.spread))
    levels = [
        round(min(255, max(0, before.light + (v - before.light) * factor))) for v in range(256)
    ]
    with stage("colour"):
        balance = color_balance.estimate(parts[0])
    methods = candidate_methods(
        before, portrait, worker is not None and min(image.size) >= 64, balance
    )
    sample = group = None
    if cohort is not None and not forced:
        with stage("grouping"):
            sample = shoots.profile(image, parts[0], before, methods, kind or image.format)
            if sample is not None:
                group = shoots.match(cohort, sample)
    # Recheck the complete ranking after eight successful shortcuts.
    prediction = (
        group if group and group.confirmations >= 2 and group.reused < shoots.RECHECK else None
    )
    if forced in ("balance", "balance-light") and not balance:
        raise ValueError("Colour evidence has changed")
    if forced:
        methods = [] if forced == "original" else [forced]
    ranking, shortcut = rank_candidates(
        parts,
        before,
        methods,
        worker,
        levels,
        balance,
        forced=forced,
        prediction=prediction,
    )
    scores, previews, errors = ranking.scores, ranking.previews, ranking.errors
    winner, margin = ranking.winner, ranking.margin
    choice = forced or (winner if scores[winner] >= 0.5 else "original")
    report = dict(
        features=vars(before),
        scores=scores,
        margin=round(margin, 3),
        preview_s=round(time.perf_counter() - start, 4),
        errors=errors,
        prior=group.method if group else None,
        balance_shifts=balance.shifts.astype(float).round(2).tolist() if balance else None,
        grouping=dict(
            evidence="capture+visual" if group else None,
            confirmations=group.confirmations if group else 0,
            shortcut=shortcut,
            saved_trials=len(methods) - (len(scores) - 1) - len(errors),
        ),
        proposed=choice,
    )
    with stage("render"):
        try:
            # For small inputs the proxy already contains every original pixel.
            if len(parts) == 1:
                target = previews[choice]
            else:
                target = render_fast(image, choice, worker, levels, balance)
        except (RuntimeError, OSError) as exc:
            if forced or choice != "scunet":
                raise
            errors[choice] = str(exc)
            choice = "original"
            target = render_fast(image, choice, worker, levels, balance)
    with stage("validation"):
        if choice == "original":
            after, measured = before, 0.0
        else:
            after, measured = assess(before, parts[0], samples(target), balance)
    report["full_gain"] = measured
    report["after"] = vars(after)
    reasons, difference, confidence = review_signals(
        before, after, measured, choice, ranking, balance
    )
    report["alternative_difference"] = difference
    report["confidence_score"] = None if forced else confidence
    report["reasons"] = reasons
    review = not forced and bool(reasons)
    if not forced and (measured < 0.5 or "increased clipping" in reasons) and choice != "original":
        choice = "original"
        report["after"] = vars(before)
        target = render_fast(image, choice, worker, levels, balance)
    if cohort is not None and sample is not None:
        reliable = not review and choice != "original" and measured >= 1 and margin >= 1
        shoots.learn(cohort, sample, group, choice, measured, reliable, shortcut)
    report.update(
        method=choice,
        confidence="manual" if forced else "low" if review else "high",
        score=measured if choice != "original" else 0.0,
    )
    return target, report, sheet(previews, scores) if review else None
