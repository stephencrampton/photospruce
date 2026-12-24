# Controlled benchmarks · 23 December 2026

[Validation index](../README.md)

## How much did enhancement recover?

The test uses a clean 1024 × 768 grayscale ramp and three controlled degradations. Higher PSNR means less pixel error against that known reference. It does not measure aesthetic preference. The clean image stayed pixel-exact.

| Fixture and selected method | Input | Output | PSNR before → after |
| --- | --- | --- | --- |
| Dark · Low light | ![Dark input](fixtures/dark-before.png) | ![Lifted shadows](fixtures/dark-after.png) | 8.92 → 9.99 dB |
| Faded · Levels | ![Faded input](fixtures/faded-before.png) | ![Expanded contrast](fixtures/faded-after.png) | 15.51 → 19.40 dB |
| Noisy · SCUNet | ![Noisy input](fixtures/noisy-before.png) | ![Denoised result](fixtures/noisy-after.png) | 24.88 → 33.86 dB |

The figures and images above come from the five-file worker benchmark, including one repeated noisy case. The worker processed the first noisy frame in 5.30 seconds and the second in 3.53 seconds. The collection took 9.93 seconds with 5.04 CPU seconds and 823.6 MiB peak sampled RSS. The later end-to-end benchmark measured 33.87 dB on the noisy case and took 9.93 seconds including interpreter startup and exit. Small timing differences between runs are expected.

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

## Reproduce from the repository root

```sh
uv run python tests/benchmark_collection.py
uv run python tests/benchmark_shoots.py
```

The test Mac had 12 logical CPUs, 16 GiB of shared memory, Apple Metal and cached SCUNet weights. Model availability and memory headroom can change the selected methods.
