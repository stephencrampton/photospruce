"""Collection Quality mode. Measure the defects first, then validate the same regions."""

import numpy as np
from PIL import Image

from ..color import balance as color_balance
from ..faces.detail import FACE_RISK, MIN_COMPATIBILITY, REVIEW_COMPATIBILITY
from ..image.regional import Denoiser
from .diagnostics import Diagnostics, Regions, measure, overview, preview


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
    if b.face_compatibility is not None and b.face_compatibility < MIN_COMPATIBILITY:
        return FACE_RISK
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


def review_signals(before: Diagnostics, result: Diagnostics, screen: bool) -> list[str]:
    """Flag residual defects even in an improvement that passed the hard safeguards."""
    reasons = []
    if result.face_compatibility is not None and result.face_compatibility < REVIEW_COMPATIBILITY:
        reasons.append("check facial detail")
    if result.grain > before.grain + 0.4:
        reasons.append("residual grain")
    if result.detail > max(8, 1.7 * before.detail):
        reasons.append("strong local contrast")
    if screen or result.grain > 4:
        reasons.append("check texture")
    return reasons


def validate_candidate(
    image: Image.Image,
    candidate: Image.Image,
    before: Diagnostics,
    regions: Regions,
    balance: color_balance.Balance | None,
    forced: str | None,
    *,
    offer_weak: bool = False,
) -> tuple[Image.Image, Diagnostics, float, float, list[str]]:
    """Retry a risky edit at half strength, then score the version shown for review."""
    reasons = []
    mix = 1.0
    result = measure(candidate, overview(candidate), regions, original=image)
    risk = unsafe(before, result)
    if risk and (not forced or risk == FACE_RISK):
        reasons.append(risk)
        mix = 0.5
        candidate = Image.blend(image.convert("RGB"), candidate, mix)
        result = measure(candidate, overview(candidate), regions, original=image)
        risk = unsafe(before, result)
    score = evidence(before, result)
    if balance:
        residual_gain = balance.improvement(preview(candidate))
        score = round(score + 0.15 * residual_gain, 3)
        if residual_gain <= 0:
            reasons.append("check colour cast")
    if risk == FACE_RISK or (not forced and (risk or score <= 0)):
        if risk or not offer_weak:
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
    """Compatibility entry point for the original Quality API."""
    from ..orchestration.automatic import enhance as automatic

    return automatic(image, worker, correction, dehaze, forced)
