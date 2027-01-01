# Learn a personal adjustment profile

PhotoSpruce can learn how you change an **Adaptive** edit. It uses the original
photo to measure 12 characteristics, then predicts eight adjustments to the
existing edit. The engine still checks the rendered pixels and can reduce the
strength or keep the original. You can train and use a profile locally on Linux
or macOS with the existing project dependencies.

The apps include the prediction code. They ship without personal profiles,
training tools or automatic feedback collection. For now, select a trained
profile in Python or on the command line. The apps' lighting sliders apply to
the current edit or batch and do not train a model.

## Try it with public examples

From the repository root, create a new working directory. These sample preferences
are invented to illustrate the commands. Use your own judgments for training.

```sh
mkdir -p build/preferences
uv run python -m photospruce.lab.preferences record docs/benchmarks/fixtures/ParkBench.jpeg --shadows 8 --denoise -30 > build/preferences/train.jsonl
uv run python -m photospruce.lab.preferences record docs/benchmarks/fixtures/dark-before.png --brightness 10 --shadows 5 >> build/preferences/train.jsonl
uv run python -m photospruce.lab.preferences record docs/benchmarks/fixtures/faded-before.png --shadows 3 > build/preferences/test.jsonl

uv run python -m photospruce.lab.preferences train build/preferences/train.jsonl build/preferences/ridge.json --test build/preferences/test.jsonl
uv run python -m photospruce.lab.preferences train build/preferences/train.jsonl build/preferences/knn.json --kind knn --test build/preferences/test.jsonl

uv run spruce auto docs/benchmarks/fixtures/ParkBench.jpeg --correction adaptive --profile build/preferences/ridge.json --output-parent build/preferences
```

Use a new filename for each trained profile. Training refuses to overwrite a file.
For ongoing collection, append with `>>` and keep private records outside the repository.
Each line contains only a schema version, numerical features and adjustment targets.
A nearest-neighbour profile retains the numerical examples, so treat it as personal data.
Ridge stores coefficients and feature bounds. Neither format embeds photos or EXIF.

## How to label an example

Start with Adaptive and no profile. Compare the result with an edit you prefer.
Record the **change from Adaptive** on the original photo. Unspecified values mean
you prefer to keep that setting. Include examples with all zero offsets when
Adaptive already looks right. Avoid treating a batch-wide save as evidence that
every frame was individually reviewed.

| Record options | Meaning |
| --- | --- |
| `--brightness`, `--shadows`, `--highlights` | Signed slider steps from −100 to 100 |
| `--denoise`, `--sharpen`, `--vibrance`, `--haze`, `--deblock` | Percentage change from −100 to 100 in the corresponding filter strength |

For example, `--denoise -30` requests 70% of the planned denoise strength.
Filters that were off stay off. Filter strengths and lighting values have bounds.
The profile adjusts the chosen method. The choice of base method stays with
Adaptive. The CLI prints proposed offsets before the final quality checks.

## Python API

```python
from pathlib import Path
from photospruce.image.photos import load_photo
from photospruce.lab.preferences import Example, fit
from photospruce.orchestration.automatic import app_edit
from photospruce.orchestration.preferences import PreferenceModel

photo = load_photo(Path("docs/benchmarks/fixtures/ParkBench.jpeg"))
example = Example.capture(photo, shadows=8, denoise=-30)
model = fit([example], kind="ridge")
path = Path("local.preferences.json")
model.save(path)
edited, report = app_edit(photo, "adaptive", preferences=PreferenceModel.load(path))
print(report["preference_offsets"], report["quality"]["mix"], report["reasons"])
```

A single example tests the plumbing. For evaluation, put all images from each
shoot into either training or testing. Compare both models with unmodified
Adaptive using the same test set. The optional `--test` output shows mean
absolute error for each adjustment in its own units. Lower means closer to
the supplied preferences. Also inspect new images side by side. Prediction
error alone cannot establish whether edits look better.

## Inputs and prediction

The [runtime](../photospruce/orchestration/preferences.py) uses brightness,
tonal range, dark and bright pixel fractions, local contrast, fine texture,
grain, softness, saturation, channel imbalance, the square root of the largest
face's area fraction and facial brightness relative to the frame. Inputs use
fixed scales between 0 and 1. Absent faces have zero scale and neutral relative
brightness. No person identifiers or literal scene labels enter the model.

[Training](../photospruce/lab/preferences.py) uses NumPy. Ridge fits 104
coefficients including intercepts, with a default penalty of 0.25 on slopes.
The alternative averages up to five nearby examples, weighting closer examples
more heavily. Both reduce the influence of the profile for unfamiliar inputs.
Ridge measures distance outside the training feature ranges. Nearest neighbours
uses distance to the closest example. The weight falls linearly to zero at
distance 0.5 in normalized feature space. This heuristic should be checked
against real preferences as the training set grows.
