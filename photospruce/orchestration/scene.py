"""Portable scene analysis and preset selection for previews and full edits."""

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .. import faces
from ..eval.diagnostics import Box, overview
from ..image.restoration import Lighting


@dataclass(frozen=True)
class Scene:
    subject: str
    light: str
    detailed: bool

    @property
    def summary(self) -> str:
        return f"{self.subject} · {self.light}" + (" · Fine texture" if self.detailed else "")


def has_person(gray: np.ndarray) -> bool:
    """Look for standing people when YuNet found no face. Bound work on large images."""
    h, w = gray.shape
    scale = min(1.0, 480 / max(h, w))
    size = round(w * scale), round(h * scale)
    # OpenCV requires the entire detector window to fit.
    if size[0] < 64 or size[1] < 128:
        return False
    if scale < 1:
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    detector = cv2.HOGDescriptor()
    detector.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    boxes, _ = detector.detectMultiScale(gray, hitThreshold=0.65, winStride=(8, 8), scale=1.1)
    return len(boxes) > 0


def classify(gray: np.ndarray, boxes: list[Box]) -> Scene:
    """Use face boxes in overview coordinates, without retaining any identities."""
    area = max((w * h for _, _, w, h in boxes), default=0)
    if area >= 0.06 * gray.size:
        subject = "Portrait"
    elif boxes or has_person(gray):
        subject = "People in scene"
    else:
        subject = "Scene"

    # Work at a fixed scale to suppress isolated sensor noise and compare textures.
    small = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA).astype(np.int16)
    low, median, high = np.percentile(small, [5, 50, 95])
    if low < 55 and median < 115 and high > 215:
        light = "Backlit"
    elif median < 82:
        light = "Low light"
    elif median > 180:
        light = "Bright"
    elif high - low < 85:
        light = "Low contrast"
    else:
        light = "Balanced"
    x = np.abs(small[1:, 1:] - small[1:, :-1])
    y = np.abs(small[1:, 1:] - small[:-1, 1:])
    return Scene(subject, light, bool(np.mean((x > 24) | (y > 24)) > 0.28))


def describe(image: Image.Image) -> Scene:
    """Classify an oriented image without rendering an edit."""
    rgb = overview(image)
    return classify(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), faces.detect(rgb))


def resolve(preset: str, scene: Scene | None, adjustments: Lighting) -> tuple[str, Lighting]:
    """Combine preset lighting and user offsets, then clamp once to the slider range."""
    correction = preset
    bias = Lighting()
    if preset == "adaptive":
        if scene is None:
            raise ValueError("Adaptive correction needs a scene profile")
        if scene.subject == "Portrait":
            correction = "conservative"
        elif scene.subject == "Scene" and scene.detailed and scene.light != "Low light":
            correction = "detail"
        else:
            correction = "aggressive"
        bias = {
            "Low light": Lighting(14, 12),
            "Backlit": Lighting(0, 38, -25),
            "Bright": Lighting(-10, 0, -25),
        }.get(scene.light, Lighting())
        if scene.subject == "People in scene":
            bias = Lighting(bias.brightness, bias.shadows + 10, bias.highlights)
    elif preset == "backlit":
        correction, bias = "conservative", Lighting(0, 60, -35)
    elif preset == "low-light":
        correction, bias = "conservative", Lighting(35, 30)

    def bound(value: int) -> int:
        return max(-100, min(100, value))

    return correction, Lighting(
        bound(bias.brightness + adjustments.brightness),
        bound(bias.shadows + adjustments.shadows),
        bound(bias.highlights + adjustments.highlights),
    )
