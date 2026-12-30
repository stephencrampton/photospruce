# PhotoSpruce validation

| Report | What it covers |
| --- | --- |
| [Controlled benchmarks](benchmarks/README.md) | Synthetic reference images, denoising, processing cost and shoot reuse |
| [Park bench](benchmarks/README.md#park-bench) | How Conservative and Aggressive affect grain, contrast and facial detail in the example photo |
| [Collection validation](collection-validation.md) | Aggregate results from 42 real photographs, review rates and limitations |
| [Updated comparison](collection-v2.md) | Colour, grouping and review changes against the original 42 files |

## Local photo reports

The 23 December 2026 run is in `docs/runs/2026-12-23/README.md` on the machine that ran the tests. It links to both processing runs and the full comparison gallery. Run folders contain private images and are excluded from Git. They can still sync through iCloud.

The private three-way comparison and per-file results are in `docs/runs/2026-12-23-v2/README.md`.

The 100-scan holdout comparison in `docs/runs/2026-12-23-unseen-100/README.md` covers five consecutive blocks, repeated timings, visual examples and the per-photo decisions for both modes.

The follow-up in `docs/runs/2026-12-23-original-groups/README.md` compares original-photo reuse against the same 100 scans.

The individual photo check in `docs/runs/2026-12-23-individual-check/README.md` compares preview savings and quality on the same sample.

The performance profile in `docs/runs/2026-12-23-profile/README.md` includes stage timings and a face detector reuse experiment on the same 100 scans.

The recorder overhead study in `docs/runs/2026-12-23-telemetry/README.md` compares four configurations and links to a generated history report.

The 24 December 2026 Quality comparison in `docs/runs/2026-12-24-quality/README.md` covers all 60 examples, with earlier, conservative and aggressive results, detail crops of 17 flagged photos and a local preference gallery.

For future reports use a dated directory under `docs/runs/` with a separate Markdown file for each mode. Keep the sample set fixed when comparing modes, use fresh output folders and record the sampling seed, hardware, timings, decisions, errors and any visible regressions.
