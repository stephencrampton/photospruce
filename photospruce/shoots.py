"""Bounded, run-local matching against fixed visual anchors. No EXIF is logged."""

from dataclasses import dataclass
from datetime import datetime

import cv2
import numpy as np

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


def capture(image):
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
    camera: tuple | None
    stamp: datetime | None
    visual: np.ndarray
    colors: np.ndarray
    tint: np.ndarray

    def distance(self, other):
        (w, h), kind, methods = self.shape
        (x, y), other_kind, alternatives = other.shape
        if kind != other_kind or self.camera != other.camera:
            return None
        timed = self.camera is not None
        if timed:
            if self.shape != other.shape or abs((self.stamp - other.stamp).total_seconds()) > 1800:
                return None
        elif max(w / x, x / w, h / y, y / h) > 1.18 or abs(np.log((w / h) / (x / y))) > 0.08:
            return None
        # Keep faces and model availability separate even for similarly cropped scans.
        if any((m in methods) != (m in alternatives) for m in ("portrait", "scunet", "balance")):
            return None
        difference = np.abs(self.visual - other.visual)
        color = np.abs(self.colors - other.colors).sum() / 6
        if timed:
            distance = max(difference.max(), color / 0.18)
            return (float(distance), "capture+visual") if distance <= 1 else None
        # Allow crop and illumination variation, but require similar grain,
        # channel distributions and colour direction against a fixed anchor.
        distance = max(
            (difference / [1.5, 1.5, 1.2, 4, 1.4, 1.6]).max(),
            color / 0.30,
            np.max(np.abs(self.tint - other.tint)) / 24,
        )
        return (float(distance), "visual") if distance <= 1 else None


def profile(image, preview, before, methods, kind):
    camera, stamp = capture(image)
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
    tint = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[:, :, 1:].mean(axis=(0, 1)) - 128
    return Profile(
        (tuple(sorted(image.size)), kind, tuple(methods)), camera, stamp, visual, colors, tint
    )


@dataclass
class Group:
    anchor: Profile
    method: str
    gain: float
    confirmations: int = 1
    reused: int = 0


def match(groups, sample):
    best = None
    for group in reversed(groups.values()):
        if group.method == "original" and group.anchor.shape[2] != sample.shape[2]:
            continue
        result = group.anchor.distance(sample)
        if result is not None and (best is None or result[0] < best[0]):
            best = (*result, group)
    return (best[2], best[1]) if best else (None, None)


def learn(groups, sample, group, method, score, reliable, shortcut):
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
