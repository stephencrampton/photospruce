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

## Birthday scan

The [birthday photo](fixtures/birthday-cast.jpg) was supplied for public regression
testing. The fixture omits EXIF and Photoshop metadata and decodes to the same
RGB pixels as the supplied JPEG. There is no clean reference for this scan.

Blue is nearly absent in much of the scan, including areas with visible red
and green detail. The bright paper also looks yellow. Quality estimates the
missing blue at different brightness levels and tapers the adjustment around
faces. The original colours of clipped areas remain uncertain.

The median CIELAB b* value went from +37 in the input to +25 in the early
Aggressive export, +9 after the blue correction and +8 with shadow recovery.
Positive b* indicates yellow. These numbers describe JPEGs from one scan.
A neutral median would be a poor goal for intentionally warm scenes.

The table compares native measurements before JPEG encoding on a Mac with
Metal. Both edits used Aggressive and the local filters. The middle column
uses commit `04bd084`. Both edits passed at full strength.

| Measurement | Input | Colour fix | Colour fix and shadow recovery |
| --- | ---: | ---: | ---: |
| Median brightness out of 255 | 70 | 45 | 63 |
| Median facial brightness out of 255 | 117 | 105 | 117 |
| Fine grain | 1.52 | 0.90 | 0.71 |
| Medium grain | 2.01 | 1.41 | 1.01 |
| Coarse grain | 1.93 | 1.83 | 1.56 |
| Facial edge strength | 15.13 | 25.53 | 22.35 |
| Face compatibility | 1.00 | 0.957 | 0.979 |

The new edit preserves the original facial brightness. Facial edges are less
pronounced than in the earlier, darker edit and still stronger than in the
input. Grain estimates use the same low-detail regions in all three versions.

Run `uv run python -m unittest tests.color.test_blue_loss` to check both
correction levels, the colour of the paper, grain, brightness and facial detail.
The synthetic cases check that the strong treatment skips uniform sepia,
neutral whites and conflicting colour evidence. `make test-mobile` compares
the same scan on iPhone and iPad simulators with the Mac. Both settings matched
the Mac pixel for pixel on the iPhone 17 and iPad (A16) simulators.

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
