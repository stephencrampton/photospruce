"""Local face detection for Quality mode and portrait protection."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from threading import local

import cv2
import cv2.data
import numpy as np

# The detector stores its input size, so each thread needs its own instance.
_classifiers = local()


def frontal_faces(gray: np.ndarray) -> Sequence[cv2.typing.Rect]:
    """Use the lightweight Haar detector on an 8-bit grayscale portrait preview."""
    if not hasattr(_classifiers, "cascade"):
        path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        detector = cv2.CascadeClassifier(path)
        if detector.empty():
            raise RuntimeError("OpenCV frontal face detector is unavailable")
        _classifiers.cascade = detector
    return _classifiers.cascade.detectMultiScale(gray, 1.1, 5, minSize=(24, 24))


def detect(rgb: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Return YuNet face boxes on the RGB overview. Discard the facial landmarks."""
    h, w = rgb.shape[:2]
    if min(h, w) < 32:
        return []
    if not hasattr(_classifiers, "yunet"):
        model = Path(__file__).with_name("yunet.onnx")
        _classifiers.yunet = cv2.FaceDetectorYN.create(str(model), "", (w, h), 0.72, 0.3, 200)
    detector = _classifiers.yunet
    detector.setInputSize((w, h))
    _, found = detector.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    boxes = []
    if found is not None:
        for x, y, a, b, *_ in found:
            x0, y0 = max(0, round(x)), max(0, round(y))
            dx, dy = min(w, round(x + a)) - x0, min(h, round(y + b)) - y0
            if min(dx, dy) >= 16:
                boxes.append((x0, y0, dx, dy))
    return sorted(boxes, key=lambda b: -b[2])[:24]
