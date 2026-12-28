"""Reuse proven edits within camera shoots. Never persist capture metadata."""

from dataclasses import dataclass
from datetime import datetime

import cv2
import numpy as np
from PIL import Image

from .features import Features

MAX_GROUPS = 64
RECHECK = 8
EDITORS = (
    "scan",
    "silverfast",
    "epson",
    "photoshop",
    "lightroom",
    "gimp",
    "snapseed",
    "affinity",
    "pixelmator",
    "darktable",
    "capture one",
    "vuescan",
)


def capture(image: Image.Image) -> tuple[tuple[str, ...] | None, datetime | None]:
    """Only DateTimeOriginal is evidence. A scan date or export date isn't capture time."""
    try:
        tags = image.getexif()
        camera = tuple(str(tags.get(tag, "")).strip(" \x00").casefold() for tag in (271, 272))
        software = str(tags.get(305, "")).casefold()
        if any(s in " ".join((*camera, software)) for s in EDITORS):
            return None, None
        if not camera[1] or camera[1] in ("unknown", "none", "n/a"):
            return None, None
        nested = tags.get_ifd(34665) if 34665 in tags else {}
        date = str(nested.get(36867, tags.get(36867, ""))).strip(" \x00")
        stamp = datetime.strptime(date, "%Y:%m:%d %H:%M:%S")
        if 1990 <= stamp.year <= datetime.now().year:
            return camera, stamp
    except (ValueError, TypeError, AttributeError, IndexError, KeyError, OSError, OverflowError):
        pass
    return None, None


@dataclass
class Profile:
    shape: tuple
    camera: tuple
    stamp: datetime
    visual: np.ndarray
    colors: np.ndarray


def profile(
    image: Image.Image, preview: Image.Image, before: Features, methods: list[str], kind: str | None
) -> Profile | None:
    """Only build a visual profile when the camera and capture time are reliable."""
    camera, stamp = capture(image)
    if camera is None or stamp is None:
        return None
    # Normalise each feature by its maximum allowed difference.
    visual = np.array(
        [
            before.light / 12,
            before.spread / 20,
            before.noise / 1.5,
            before.cast / 2,
            np.log1p(before.edge) / 0.3,
            before.clip / 0.015,
        ]
    )
    rgb = np.asarray(preview)
    colors = np.array(
        [cv2.calcHist([rgb], [i], None, [16], [0, 256]).ravel() for i in range(3)]
    ) / (preview.width * preview.height)
    shape = (tuple(sorted(image.size)), kind, tuple(methods))
    return Profile(shape, camera, stamp, visual, colors)


@dataclass
class Group:
    anchor: Profile
    method: str
    gain: float
    confirmations: int = 1
    reused: int = 0


def match(groups: dict[int, Group], sample: Profile) -> Group | None:
    """Find the closest visually similar frame from the same half-hour shoot."""
    best = None
    best_distance = float("inf")
    for group in reversed(groups.values()):
        anchor = group.anchor
        if anchor.camera != sample.camera or anchor.shape != sample.shape:
            continue
        if abs((anchor.stamp - sample.stamp).total_seconds()) > 1800:
            continue
        differences = np.abs(anchor.visual - sample.visual)
        color = np.abs(anchor.colors - sample.colors).sum() / 6
        distance = max(differences.max(), color / 0.18)
        if distance <= 1 and distance < best_distance:
            best = group
            best_distance = distance
    return best


def learn(
    groups: dict[int, Group],
    sample: Profile,
    group: Group | None,
    method: str,
    score: float,
    reliable: bool,
    shortcut: bool,
) -> None:
    """Update this run’s groups after validation, dropping unreliable matches."""
    if group and (not reliable or method != group.method):
        del groups[id(group)]
        group = None
    if not reliable:
        return
    if group is None:
        if len(groups) >= MAX_GROUPS:
            del groups[next(iter(groups))]
        group = Group(sample, method, score)
        groups[id(group)] = group
    elif shortcut:
        group.reused += 1
    else:
        group.confirmations += 1
        group.reused = 0
