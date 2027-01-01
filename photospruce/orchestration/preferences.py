"""Small, optional predictors of offsets to the Adaptive edit. No training dependencies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..eval.diagnostics import Diagnostics, Regions
from ..image.restoration import Lighting, Plan

SCHEMA = "photospruce-preferences-v1"
FEATURES = (
    "brightness",
    "tonal_range",
    "shadows",
    "highlights",
    "contrast",
    "texture",
    "grain",
    "softness",
    "saturation",
    "cast",
    "face_scale",
    "face_light",
)
# Lighting uses slider units. Filter adjustments are percentages of the planned amount.
FILTERS = {"denoise": 0.82, "sharpen": 1.68, "vibrance": 0.76, "haze": 1.0, "deblock": 1.0}
OUTPUTS = ("brightness", "shadows", "highlights", *FILTERS)


def features(rgb: np.ndarray, regions: Regions, d: Diagnostics) -> np.ndarray:
    """Continuous, fixed-scale inputs. Reuse the overview and native noise/face checks."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    small = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA).astype(np.float32)
    dx = np.abs(np.diff(small, axis=1)[1:])
    dy = np.abs(np.diff(small, axis=0)[:, 1:])
    area = max((w * h for _, _, w, h in regions.faces), default=0)
    relative = 0 if d.face_light is None else d.face_light - d.median
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    # Channel imbalance is a proxy for a cast, not a command to neutralize it.
    channels = rgb.mean(axis=(0, 1))
    return np.clip(
        np.array(
            [
                d.median / 255,
                (d.white - d.black) / 255,
                np.mean(gray < 64),
                np.mean(gray > 191),
                np.mean(np.abs(small - cv2.GaussianBlur(small, (0, 0), 4))) / 40,
                np.mean(np.maximum(dx, dy) > 24),
                d.grain / 12,
                d.softness,
                hsv[..., 1].mean() / 255,
                np.ptp(channels) / 100,
                np.sqrt(area / gray.size),
                0.5 + relative / 255,
            ]
        ),
        0,
        1,
    )


def numeric(data, shape: tuple[int, ...], limit: float) -> np.ndarray:
    """Reject malformed files, including nonfinite numbers and wrong feature counts."""
    values = np.asarray(data)
    if (
        values.shape != shape
        or values.dtype.kind not in "iuf"
        or not np.isfinite(values).all()
        or (values < -limit).any()
        or (values > limit).any()
    ):
        raise ValueError("Invalid preference data")
    return values.astype(float)


@dataclass
class PreferenceModel:
    kind: str
    inputs: np.ndarray
    outputs: np.ndarray

    def __post_init__(self):
        if self.kind == "ridge":
            # Only the training range and the fitted affine map are needed at runtime.
            self.inputs = numeric(self.inputs, (2, len(FEATURES)), 1)
            self.outputs = numeric(self.outputs, (len(FEATURES) + 1, len(OUTPUTS)), 1e6)
            if np.any(self.inputs[0] > self.inputs[1]):
                raise ValueError("Invalid feature range")
        elif self.kind == "knn":
            count = len(self.inputs)
            if count < 1:
                raise ValueError("Empty neighbour profile")
            self.inputs = numeric(self.inputs, (count, len(FEATURES)), 1)
            self.outputs = numeric(self.outputs, (count, len(OUTPUTS)), 100)
        else:
            raise ValueError("Unknown preference model")
        if (self.inputs < 0).any():
            raise ValueError("Negative normalized feature")

    def save(self, path: Path) -> None:
        data = dict(
            schema=SCHEMA,
            kind=self.kind,
            features=FEATURES,
            adjustments=OUTPUTS,
            inputs=self.inputs.tolist(),
            outputs=self.outputs.tolist(),
        )
        with path.open("x", encoding="utf-8") as file:
            json.dump(data, file, allow_nan=False)

    @classmethod
    def load(cls, path: Path) -> PreferenceModel:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("schema") != SCHEMA
            or data.get("features") != list(FEATURES)
            or data.get("adjustments") != list(OUTPUTS)
        ):
            raise ValueError("Incompatible preference profile")
        try:
            return cls(data["kind"], data["inputs"], data["outputs"])
        except (KeyError, TypeError, OverflowError) as exc:
            raise ValueError("Invalid preference profile") from exc

    def predict(self, values: np.ndarray) -> dict[str, int]:
        x = numeric(values, (len(FEATURES),), 1)
        if (x < 0).any():
            raise ValueError("Negative normalized feature")
        if self.kind == "ridge":
            low, high = self.inputs
            bounded = np.clip(x, low, high)
            distance = np.linalg.norm(x - bounded)
            delta = np.append(bounded, 1) @ self.outputs
        else:
            distances = np.linalg.norm(self.inputs - x, axis=1)
            nearest = np.argsort(distances)[:5]
            distance = distances[nearest[0]]
            weights = 1 / (0.001 + distances[nearest] ** 2)
            delta = np.average(self.outputs[nearest], axis=0, weights=weights)
        # Fade toward the stock edit outside familiar inputs. This is a heuristic,
        # not a calibrated probability of a good edit.
        delta *= max(0.0, 1 - distance / 0.5)
        result = np.rint(np.clip(delta, -100, 100)).astype(int)
        return dict(zip(OUTPUTS, result.tolist(), strict=True))


def apply_offsets(plan: Plan, offsets: dict[str, int]) -> None:
    """Leave absent filters off. Never bypass the subsequent image quality checks."""
    light = plan.lighting
    plan.lighting = Lighting(
        *(max(-100, min(100, getattr(light, key) + offsets[key])) for key in OUTPUTS[:3])
    )
    for key, maximum in FILTERS.items():
        value = getattr(plan, key)
        if offsets[key]:
            setattr(plan, key, min(maximum, value * (1 + offsets[key] / 100)))
