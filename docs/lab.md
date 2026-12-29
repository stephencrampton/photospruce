# PhotoSpruce Lab

Lab is the MIT-licensed Python workspace for comparing enhancement methods.
It asks two questions. Did an edit improve the measured defects? Did it
introduce a problem elsewhere? Neither question establishes human preference.

## Run an experiment

From the repository root with [uv](https://docs.astral.sh/uv/) installed, run

```sh
uv sync --locked
uv run spruce lab docs/benchmarks/fixtures/faded-before.png --preset restore
uv run spruce lab docs/benchmarks/fixtures/dark-before.png --correction aggressive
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
  clipping, detail, grain, compression artifacts, colour and facial exposure.
- **Enhancement** lives in [image](../photospruce/image/) and
  [lab/enhancement.py](../photospruce/lab/enhancement.py). Every comparison
  includes the unchanged original. The regional renderer is the Mac app's
  automatic treatment. The conventional presets are optional challengers.
- **Orchestration** lives in [automatic.py](../photospruce/orchestration/automatic.py)
  and [lab/orchestration.py](../photospruce/lab/orchestration.py). Diagnostics
  determine when to run a method. An unsafe result gets a half-strength retry.
  Unsafe or nonpositive results cannot win. The highest eligible gain wins,
  with ties going to the earlier method. Review flags can remain on the winner.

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
uv run --no-sync --with 'pyiqa==0.1.17' --with 'opencv-python-headless<5' python -m photospruce lab docs/benchmarks/fixtures/noisy-before.png --metric niqe --metric brisque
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

image = load_photo(Path("docs/benchmarks/fixtures/faded-before.png"))
contrast = Method(
    "mild-contrast",
    apply=lambda rgb, analysis: ImageEnhance.Contrast(rgb).enhance(1.12),
    when=lambda analysis: analysis.before.white - analysis.before.black < 160,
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
Lab plugins, history, the web server, PyIQA and training weights stay out of the app.
