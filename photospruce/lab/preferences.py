"""Collect explicit edit preferences and fit a portable profile outside the app."""

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from ..image.photos import load_photo
from ..orchestration.automatic import inspect_photo
from ..orchestration.preferences import (
    FEATURES,
    OUTPUTS,
    SCHEMA,
    PreferenceModel,
    features,
    numeric,
)


@dataclass
class Example:
    inputs: np.ndarray
    offsets: np.ndarray

    def __post_init__(self):
        self.inputs = numeric(self.inputs, (len(FEATURES),), 1)
        if (self.inputs < 0).any():
            raise ValueError("Negative normalized feature")
        self.offsets = numeric(self.offsets, (len(OUTPUTS),), 100)

    @classmethod
    def capture(cls, image: Image.Image, **adjustments: float) -> "Example":
        """Supply preferred changes from the unpersonalized Adaptive settings."""
        unknown = adjustments.keys() - set(OUTPUTS)
        if unknown:
            raise ValueError("Unknown adjustments: " + ", ".join(sorted(unknown)))
        a = inspect_photo(image, "adaptive")
        return cls(
            features(a.small, a.regions, a.before),
            np.array([adjustments.get(k, 0) for k in OUTPUTS]),
        )

    def to_json(self) -> str:
        return json.dumps(
            dict(
                schema=SCHEMA,
                inputs=dict(zip(FEATURES, self.inputs.tolist(), strict=True)),
                offsets=dict(zip(OUTPUTS, self.offsets.tolist(), strict=True)),
            ),
            allow_nan=False,
        )

    @classmethod
    def from_json(cls, text: str) -> "Example":
        data = json.loads(text)
        try:
            if (
                data["schema"] != SCHEMA
                or set(data["inputs"]) != set(FEATURES)
                or set(data["offsets"]) != set(OUTPUTS)
            ):
                raise ValueError("Incompatible training example")
            return cls([data["inputs"][k] for k in FEATURES], [data["offsets"][k] for k in OUTPUTS])
        except (KeyError, TypeError) as exc:
            raise ValueError("Malformed training example") from exc


def fit(examples: Sequence[Example], kind: str = "ridge", penalty: float = 0.25) -> PreferenceModel:
    """Learn all eight offsets jointly. Regularize slopes but leave the intercept free."""
    if not examples:
        raise ValueError("Provide at least one training example")
    x = np.stack([row.inputs for row in examples])
    y = np.stack([row.offsets for row in examples])
    if kind == "knn":
        return PreferenceModel(kind, x, y)
    if kind != "ridge" or not np.isfinite(penalty) or penalty <= 0:
        raise ValueError("Choose ridge with a positive penalty or knn")
    centre = x.mean(axis=0)
    design = x - centre
    slopes = np.linalg.solve(
        design.T @ design + penalty * np.eye(x.shape[1]), design.T @ (y - y.mean(axis=0))
    )
    intercept = y.mean(axis=0) - centre @ slopes
    return PreferenceModel(
        kind, np.stack([x.min(axis=0), x.max(axis=0)]), np.vstack([slopes, intercept])
    )


def evaluate(model: PreferenceModel, examples: Sequence[Example]) -> dict:
    """Compare held-out mean absolute errors against leaving Adaptive unchanged."""
    if not examples:
        raise ValueError("Provide at least one test example")
    predicted = np.array([list(model.predict(row.inputs).values()) for row in examples])
    actual = np.stack([row.offsets for row in examples])
    return {
        key: {"adaptive": float(base), "personalized": float(fitted)}
        for key, base, fitted in zip(
            OUTPUTS,
            np.abs(actual).mean(axis=0),
            np.abs(actual - predicted).mean(axis=0),
            strict=True,
        )
    }


def read_examples(path: Path) -> list[Example]:
    with path.open(encoding="utf-8") as file:
        return [Example.from_json(line) for line in file if line.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="Print one JSON example to standard output")
    record.add_argument("photo", type=Path)
    for name in OUTPUTS:
        record.add_argument("--" + name, type=int, default=0)
    train = commands.add_parser("train")
    train.add_argument("examples", type=Path)
    train.add_argument("profile", type=Path)
    train.add_argument("--kind", choices=("ridge", "knn"), default="ridge")
    train.add_argument("--test", type=Path, help="Independent test examples from other shoots")
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            row = Example.capture(load_photo(args.photo), **{k: getattr(args, k) for k in OUTPUTS})
            print(row.to_json())
        else:
            model = fit(read_examples(args.examples), args.kind)
            if args.test:
                if args.test.samefile(args.examples):
                    raise ValueError("Choose a separate test set")
                print(json.dumps(evaluate(model, read_examples(args.test)), indent=2))
            model.save(args.profile)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
