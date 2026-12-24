# Photo collection validation · 23 December 2026

**Both runs produced 42 identical output files.** Grouping saved no trials. There were 41 different image sizes after accounting for rotation, and only four images provided usable camera and capture time information.

| Source | Sample | Edited | Kept original | Review | Trials |
| --- | ---: | ---: | ---: | ---: | ---: |
| Examples | 30 of 60 | 13 | 17 | 21 | 93 |
| Sample scans | 12 of 600 | 5 | 7 | 7 | 36 |
| Total | 42 | 18 | 24 | 28 | 129 |

Review flags overlap both outcomes. Each run used a fresh destination and the same full-resolution inputs. We sampled sorted JPEG paths without replacement, starting Python's random generator with seed 20261223 separately for each folder.

| Metric | Shoot-aware | Independent |
| --- | ---: | ---: |
| Wall time | 15.671 s | 15.474 s |
| CPU time | 15.24 s | 15.50 s |
| Peak sampled RSS | 1,410 MiB | 1,440.9 MiB |
| Failures | 0 | 0 |

The Mac had 12 logical CPUs, four OpenCV threads, 16 GiB of shared memory and Apple Metal. The two timings are single observations. Summed process RSS may double-count shared pages and miss short peaks.

## What the photos revealed

- **Colour casts.** A strongly magenta example received a cast estimate of zero. Two green-tinted scans also stayed unchanged. Test colour detection on faded film and images with few neutral areas.
- **Grouping.** Two visually related scans had different dimensions and candidate lists. Test approximate aspect ratios with visual checks before relaxing the grouping rules.
- **Review burden.** All 28 flags involved close alternatives, including 21 unchanged results. One suggested edit fell from a preview gain of 0.908 to 0.100 at full size, below the 0.5 acceptance threshold. Keep that safeguard while testing a more selective review rule.
- **JPEG encoding.** The SCUNet result reduced measured noise from 8.90 to 5.68. The gain estimate fell from 7.39 before encoding to 4.79 after decoding. All 18 edits retained positive scores. The scores use the application's own heuristic and cannot establish visual quality independently.

## Verification

All original SHA-256 hashes matched the input copies. Both runs preserved oriented dimensions, and all 24 unchanged outputs matched their sources byte-for-byte. The restart check skipped all 42 completed files. The software suite passed 51 tests.

[Validation index](README.md)
