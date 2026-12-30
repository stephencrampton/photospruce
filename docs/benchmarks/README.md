# Controlled benchmarks

[Validation index](../README.md)

## How much did enhancement recover?

The controlled ramp tests ran on 23 December 2026.

The test uses a clean 1024 × 768 grayscale ramp and three controlled degradations. Higher PSNR means less pixel error against that known reference. It does not measure aesthetic preference. The clean image stayed pixel-exact.

| Fixture and selected method | Input | Output | PSNR before → after |
| --- | --- | --- | --- |
| Dark · Low light | ![Dark input](fixtures/dark-before.png) | ![Lifted shadows](fixtures/dark-after.png) | 8.92 → 9.99 dB |
| Faded · Levels | ![Faded input](fixtures/faded-before.png) | ![Expanded contrast](fixtures/faded-after.png) | 15.51 → 19.40 dB |
| Noisy · SCUNet | ![Noisy input](fixtures/noisy-before.png) | ![Denoised result](fixtures/noisy-after.png) | 24.88 → 33.86 dB |

The figures and images above come from the five-file worker benchmark, including one repeated noisy case. The worker processed the first noisy frame in 5.30 seconds and the second in 3.53 seconds. The collection took 9.93 seconds with 5.04 CPU seconds and 823.6 MiB peak sampled RSS. The later end-to-end benchmark measured 33.87 dB on the noisy case and took 9.93 seconds including interpreter startup and exit. Small timing differences between runs are expected.

## Park bench

The [original photo](fixtures/ParkBench.jpeg) keeps the full 1,975 × 1,975
crop with EXIF, GPS and editing metadata removed. Run `make demo` to
reproduce the [default edit](fixtures/ParkBench-after.jpeg).

Both settings reduced fine grain in the dark suits. Aggressive made the
frames of the glasses stand out more, but it also deepened the shadows and
brightened the raised hand. PhotoSpruce saved the edit and flagged
**strong local contrast** for review. Conservative kept more of the
original brightness range and raised no review flags.

| Measurement | Original | Conservative | Aggressive (default) |
| --- | ---: | ---: | ---: |
| Median brightness out of 255 | 109 | 94 | 78 |
| Facial brightness out of 255 | 200.5 | 188 | 191.5 |
| Fine grain | 2.72 | 1.63 | 1.05 |
| Medium grain | 2.31 | 1.68 | 1.32 |
| Coarse grain | 2.09 | 2.10 | 2.03 |
| Facial edge strength | 17.15 | 23.04 | 31.06 |
| Face compatibility | 1.000 | 0.989 | 0.975 |

[PhotoSpruce Lab](../lab.md#checking-facial-detail) measured both edits on
CPU at native resolution before JPEG encoding. Both passed the facial
structure check at full strength. There is no clean reference for this
photo, so stronger edges alone cannot establish which edit is more faithful.

Run these commands from the repository root to compare the measurements.

```sh
uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --correction conservative
uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --correction aggressive
```

## Does reusing a method save work?

A separate 24-frame test simulates a shoot with one exposure change. All 24 files matched byte-for-byte between modes. The shortcut reduced the number of candidate trials by 54%.

| Metric | Independent | Shoot-aware |
| --- | ---: | ---: |
| Candidate trials | 71 | 33 |
| Preview time | 1.251 s | 0.905 s |
| Collection wall time | 3.121 s | 2.514 s |
| CPU time | 2.31 s | 1.90 s |
| Peak sampled RSS | 135.6 MiB | 126.2 MiB |

The [real collection](../collection-validation.md) did not reproduce this speedup. The synthetic frames share dimensions, plausible capture times and similar visual content.

## Follow-up checks after simplifying selection

The timings above describe the earlier selector. The current camera shoot
comparison needed 32 trials with reuse and 70 independently. All 24 outputs
matched byte for byte. Elapsed times were 2.31 and 2.96 seconds respectively
on one run. These are directional comparisons on a synthetic shoot.

The visual-only matching and original-image shortcuts saved little on real
scans. On a 100-scan sample, grouping saved eight of 312 trials. The separate
check for an unchanged photo saved another 15. The combined time difference
was under 2% and the outputs matched, so scans now get independent comparisons.

On 60 example photos the earlier selector chose Landscape once, with a
preview lead of 0.014 over Restore. It never won on the separate 100 scans.
Fast now leaves Landscape to explicit requests. On the same 60 photos with
neural inference disabled, the revised selector and per-thread detector cache
reduced trial count from 186 to 169 and elapsed time from 12.51 to 10.44
seconds. This timed a single pass per version, including decode and selection
but excluding file writes. One result changed from Landscape to Restore.
Both versions suggested eight reviews. The other 59 rendered images matched
pixel for pixel. Selector scores do not measure human preference.

### When the neural guide helps

A separate CPU check used cached SCUNet weights with Conservative correction.
It compared the previous neural guide against the local filters on three
192 × 192 grayscale patterns, a ramp and two smooth sinusoidal surfaces.
The guide improved PSNR by 2.68–2.90 dB over local filters on all three
inputs with additive Gaussian noise (standard deviation 15, seed 5).
It reduced PSNR by 0.05–0.63 dB on the ten JPEG cases that previously
triggered it, across JPEG qualities 10 to 70. The reference was the clean
pattern. Tone changes can also affect this score. This small check supports
using grain to trigger SCUNet and keeping the local deblocking filter for
JPEG artifacts. It does not establish a universal threshold for real scans.

## Reproduce from the repository root

```sh
uv run python tests/orchestration/benchmark_collection.py
uv run python tests/eval/benchmark_shoots.py
```

The test Mac had 12 logical CPUs, 16 GiB of shared memory, Apple Metal and cached SCUNet weights. Model availability and memory headroom can change the selected methods.
