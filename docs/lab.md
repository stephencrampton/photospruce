# PhotoSpruce Lab

Lab is the MIT-licensed Python workspace for comparing enhancement methods.
It asks two questions. Did an edit improve the measured defects? Did it
introduce a problem elsewhere? Neither question establishes human preference.

[Train a personal adjustment profile](preferences.md) using preferred edits and compare ridge regression with nearest neighbours.

## Run an experiment

From the repository root with [uv](https://docs.astral.sh/uv/) installed, run

```sh
uv sync --locked
uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --preset restore
uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --correction aggressive
```

The command prints JSON and leaves the photos untouched. Each trial includes
measurements, the regional gain, the accepted blend fraction (`mix`), eligibility
and review reasons. Zero mix means the original would be kept for that trial.
Measurements of a rejected edit describe its last attempted pixels. The
`winner` names the returned image. Methods with insufficient evidence appear
under `skipped`.

- **Evaluation** lives in [eval](../photospruce/eval/) and
  [lab/evaluation.py](../photospruce/lab/evaluation.py). The default checks
  compare the same regions before and after editing. They measure tonal range,
  clipping, detail, grain, compression artifacts, colour, facial exposure and
  facial structure.
- **Enhancement** lives in [image](../photospruce/image/) and
  [lab/enhancement.py](../photospruce/lab/enhancement.py). Every comparison
  includes the unchanged original. The regional renderer is the Mac app's
  automatic treatment. The conventional presets are optional challengers.
- **Orchestration** lives in [automatic.py](../photospruce/orchestration/automatic.py)
  and [lab/orchestration.py](../photospruce/lab/orchestration.py). Diagnostics
  determine when to run a method. An unsafe result gets a half-strength retry.
  Unsafe results cannot win. Aggressive may offer a safe regional result
  with a weak score for review. Other treatments need positive gain.
  Review flags can remain on the winner.

## Checking shadows and grain

Run `uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --correction aggressive`.
Compare `trials.original.diagnostics` with `trials.regional.diagnostics`. Check
`median` and `face_light` for brightness, `clip` for lost headroom and `fine`,
`medium`, `coarse` and `color_noise` for grain. Inspect the photo alongside
these values because smoothing can reduce both grain and fine detail.
See the [measured results](benchmarks/README.md#park-bench).

Quality collection reports include `quality.plan.shadow_lift`, the maximum
additional lift in 8-bit levels before validation and blending. This curve
peaks at level 64 and leaves black and values of 192 or higher unchanged.
It responds to a dark median with bright highlights and enough separation
between the median and black level. A value of zero leaves the existing
low-light and exposure adjustments available.

## Checking facial detail

Use `uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --correction aggressive` and compare
`trials.original.diagnostics` with `trials.regional.diagnostics`. No clean
reference image is needed for these two measurements.

- `face_detail` measures edge strength. It averages the 97th percentile of the
  smoothed luminance gradient magnitude inside the central part of each face
  on the overview. Higher values can reflect sharper features or noise.
- `face_compatibility` compares the candidate to the damaged input. A score of
  1 indicates close agreement in measured structure. A null score indicates
  insufficient evidence. This is a safety check, so extra sharpness or a high
  independent metric cannot outweigh a failed check.

[YuNet](../photospruce/faces/detection.py) locates faces on the source
overview. If it finds none on a small or bright image, a second detection
pass uses an enlarged preview with highlight contrast stretched on bright
images. The renderer always works from the original pixels. Aggressive targets
faces with a shorter native side under 160 pixels or an upper quartile of
central luminance above 195 out of 255. It suppresses weak texture near the
noise floor, borrows local contrast from unclipped channels and feathers a
luminance change bounded to −14 through +11 levels for this extra pass.

The [compatibility check](../photospruce/faces/detail.py) maps each original
box onto the candidate, including 2× results. It compares corresponding crops
up to 192 pixels on the long edge. Four overlapping windows per face are
checked at two Gaussian scales (0.85 and 1.8 pixels). Each window compares
signed luminance gradients using cosine similarity and limits large changes
in their root-mean-square magnitude. It also checks for invented edges in
featureless areas and excessive median colour drift. The minimum score across
measurable windows and faces controls the decision. The thresholds are
heuristics, not calibrated probabilities. Review starts below 0.92 and
rejection below 0.85. A weak score on one face cannot be averaged away by
a group of good matches.

Collection JSON records the retained native measurements in `quality.before`
and `quality.after`. The last attempted score is
`quality.candidate_face_compatibility`, even when a rejected edit leaves the
original in place. `quality.face_detail_attempts` counts faces receiving a
nontrivial correction before validation. When AI 2× runs on detected faces,
`quality.upscale_face_compatibility` describes the attempted enlarged result.
An `upscale_backend` of `bicubic` signals a fallback to the enlarged original.
`spruce report` summarizes native scores for measurable edits and skips
missing values from older runs.

Run `uv run python -m unittest tests.faces.test_detail` for controlled cases
covering shifted features, strong colour changes, clipped channels, fully
white areas, multiple faces, and 2× fallback. `make test-mobile` also checks
a synthetic overexposed face with the bundled detector on both simulators.

## Choose evidence for the question

| Measurement | Target required | Preferred direction | Use |
| --- | --- | --- | --- |
| Regional gain and safety checks | No | Positive gain, no safety failure | Default decision for archives |
| PSNR | Yes | Higher, dB | Pixel recovery on controlled degradations |
| SSIM | Yes | Higher | Local luminance, contrast and structure |
| LPIPS | Yes | Lower | Learned perceptual distance |
| NIQE, BRISQUE | No | Lower | Natural image statistics and distortions |
| MUSIQ, MANIQA, CLIP-IQA | No | Higher | Independent learned quality estimates |

For a controlled test, provide a clean, aligned reference of the same dimensions.
Passing `--reference` with no metric list selects PSNR and SSIM. A perfect PSNR
is positive infinity, written as the string `"Infinity"` in JSON. Using the
damaged input as the reference would reward reproducing the damage.

```sh
uv run spruce lab damaged.png --reference clean.png --preset natural
```

PSNR and SSIM are local NumPy/OpenCV implementations. They follow the
[BasicSR array conventions](https://github.com/XPixelGroup/BasicSR/blob/master/basicsr/metrics/psnr_ssim.py)
and [MMagic SSIM](https://github.com/open-mmlab/mmagic/blob/main/mmagic/evaluation/metrics/ssim.py)
with 8-bit RGB, zero border crop and valid 11×11 Gaussian windows (σ 1.5).
SSIM averages channels and processes overlapping strips to bound memory.
For comparisons with [PIQ](https://github.com/photosynthesis-team/piq/blob/master/piq/ssim.py),
disable its optional downsampling. [SCUNet's Gaussian test](https://github.com/cszn/SCUNet/blob/main/main_test_scunet_color_gaussian.py)
also uses paired PSNR/SSIM. [Real-ESRGAN's example](https://github.com/xinntao/Real-ESRGAN/blob/master/options/train_realesrgan_x4plus.yml)
references BasicSR PSNR. Neither restoration model is needed to score an image.

### Optional PyIQA models

Lab loads the other six metrics from [PyIQA](https://github.com/chaofengc/IQA-PyTorch)
only when selected. This command runs with temporary extra dependencies after
the locked sync above. It keeps the project's OpenCV major version.

```sh
uv run --no-sync --with 'pyiqa==0.1.17' --with 'opencv-python-headless<5' python -m photospruce lab docs/benchmarks/fixtures/ParkBench.jpeg --metric niqe --metric brisque
```

Repeat `--metric` with `musiq`, `maniqa`, `clipiqa` or `lpips` as needed.
LPIPS also needs `--reference`. The first run may download weights. Check the
chosen model's licence before redistributing it. Photos are evaluated locally.
Models receive full-size RGB tensors on CPU by default. Some require substantial
memory or a minimum image size. Use matching, representative crops for large
images and record the crop and model version when comparing runs.

By default these independent scores are observations. `--veto-regressions`
disqualifies a candidate if any requested metric worsens vs the original,
using the direction in [PyIQA's configuration](https://github.com/chaofengc/IQA-PyTorch/blob/main/pyiqa/default_model_configs.py).
This strict experimental rule never overrides a safety rejection. Scores on
different scales are never added together. Validate preferences on real photos
before changing which checks the app uses.

### Reproduce a synthetic check

This reconstructs the clean ramp from the [collection benchmark](../tests/orchestration/benchmark_collection.py).
The tracked `*-after.png` files are past outputs, not clean references.

```sh
uv run python -c 'import numpy as np; from PIL import Image; Image.fromarray(np.tile(np.linspace(0,255,1024,dtype=np.uint8),(768,1))).save("lab-ramp.png")'
uv run spruce lab docs/benchmarks/fixtures/noisy-before.png --reference lab-ramp.png
```

On this fixture, conservative correction with local filters increased PSNR
from 24.88 to 27.60 dB and SSIM from 0.235 to 0.457. This is a check of the
measurement path on one artificial image. It does not predict how a person will
rate a family photograph.

## Add a method and an evaluator

Pass named callables to one experiment. No global registration is needed.

```python
from pathlib import Path
from PIL import ImageEnhance
from photospruce.image.photos import load_photo
from photospruce.lab import REGIONAL, Method, Metric, compare

image = load_photo(Path("docs/benchmarks/fixtures/ParkBench.jpeg"))
contrast = Method(
    "mild-contrast",
    apply=lambda rgb, analysis: ImageEnhance.Contrast(rgb).enhance(1.12),
    when=lambda analysis: analysis.before.white - analysis.before.black < 180,
)


def clipped(photo, reference):
    counts = photo.convert("L").histogram()
    return (counts[0] + counts[-1]) / sum(counts)


result = compare(
    image,
    methods=[REGIONAL, contrast],
    metrics=[Metric("clipped", clipped, lower_better=True)],
    veto_regressions=True,
)
print(result.winner, result.trials[result.winner])
```

A custom method gets its own RGB copy and must return same-size RGB pixels.
Treat the shared analysis and all evaluator inputs as read-only. An evaluator
returns a finite scalar. Set `needs_reference=True` for a paired metric.
Use `pyiqa_metric("niqe")` to construct a reusable model-backed metric.
The original is always included and wins when no edit qualifies.

Add synthetic tests under [tests/lab](../tests/lab/) and run `make check`.
Cover clean photos, the defect you intend to correct and at least one harmful edit.
The [Mac builder](../macos/build.py) lists shipped engine files explicitly.
Lab plugins, history, PyIQA and training weights stay out of the app.
