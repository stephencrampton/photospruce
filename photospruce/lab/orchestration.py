"""Compare treatments on one photograph using the app's regional safeguards."""

from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image

from ..eval.quality import review_signals, validate_candidate
from ..orchestration.automatic import inspect_photo
from .enhancement import ORIGINAL, REGIONAL, Method
from .evaluation import Metric


@dataclass
class Trial:
    gain: float
    eligible: bool
    mix: float
    reasons: list[str]
    measurements: dict[str, float]
    diagnostics: dict[str, float | None]


@dataclass
class Result:
    image: Image.Image
    winner: str
    trials: dict[str, Trial]
    skipped: list[str]


def compare(
    image: Image.Image,
    *,
    correction: str = "conservative",
    methods: Sequence[Method] = (REGIONAL,),
    metrics: Sequence[Metric] = (),
    reference: Image.Image | None = None,
    veto_regressions: bool = False,
) -> Result:
    """Always include original. An independent metric may veto but never rescue an unsafe edit."""
    for items in ((ORIGINAL, *methods), metrics):
        names = [item.name for item in items]
        if any(not name.strip() for name in names) or len(set(names)) != len(names):
            raise ValueError("Use unique non-empty names. The original is included automatically.")

    def scores(photo):
        return {m.name: m(photo, reference) for m in metrics}

    a = inspect_photo(image, correction)
    best = ORIGINAL.apply(image, a)
    baseline = scores(best)
    winner = ORIGINAL.name
    trials = {winner: Trial(0.0, True, 0.0, [], baseline, a.before.report())}
    skipped = []
    for method in methods:
        if not method.when(a):
            skipped.append(method.name)
            continue
        # Use exactly the same native image for the app's own renderer, including
        # non-RGB modes. Independent plugins get their own mutable RGB pixels.
        source = image if method is REGIONAL else image.convert("RGB")
        candidate = method.apply(source, a)
        if (
            not isinstance(candidate, Image.Image)
            or candidate.size != image.size
            or candidate.mode != "RGB"
        ):
            raise ValueError(f"{method.name} must return same-size RGB pixels")
        candidate, after, mix, gain, reasons = validate_candidate(
            image,
            candidate,
            a.before,
            a.regions,
            a.balance,
            None,
            offer_weak=correction == "aggressive" and method is REGIONAL,
        )
        values = scores(candidate)
        eligible = bool(mix)
        if eligible:
            reasons.extend(review_signals(a.before, after, a.screen is not None))
        if veto_regressions:
            for metric in metrics:
                old, new = baseline[metric.name], values[metric.name]
                worse = new > old if metric.lower_better else new < old
                if worse:
                    eligible = False
                    reasons.append(f"{metric.name} regressed")
        trials[method.name] = Trial(
            gain, eligible, mix, list(dict.fromkeys(reasons)), values, after.report()
        )
        if eligible and (
            gain > trials[winner].gain
            or (method is REGIONAL and winner == ORIGINAL.name and correction == "aggressive")
        ):
            winner, best = method.name, candidate
    return Result(best, winner, trials, skipped)
