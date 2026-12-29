"""Candidate treatments. Plugins receive private RGB pixels and read-only analysis."""

from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image

from ..image.faithful import PRESETS, faithful
from ..image.regional import original, render_quality
from ..orchestration.automatic import Analysis


@dataclass(frozen=True)
class Method:
    name: str
    apply: Callable[[Image.Image, Analysis], Image.Image]
    when: Callable[[Analysis], bool] = lambda analysis: True


def _regional(image: Image.Image, a: Analysis) -> Image.Image:
    return render_quality(image, a.small, a.regions, a.before, a.plan, a.screen, a.balance, None)[0]


ORIGINAL = Method("original", lambda image, _: original(image))
REGIONAL = Method("regional", _regional, lambda a: a.try_regional)


def preset(name: str) -> Method:
    if name not in PRESETS:
        raise ValueError(f"Unknown preset: {name}")
    return Method(name, lambda image, _: faithful(image, name))
