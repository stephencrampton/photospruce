# PhotoSpruce command line

[Quick start](../../README.md) · [Presets](#presets) · [Batch](#batch-processing) ·
[Resumable collections](#automatic-collections) · [Models](#optional-scunet-support) · [Privacy](#files-and-privacy)

## Use the app settings

Run from the repository root in a terminal or PowerShell with
[uv](https://docs.astral.sh/uv/getting-started/installation/). On macOS or Linux,
`make install` sets up uv and the Python environment. If uv was just installed,
reopen your terminal before using it directly. On Windows, use
`winget install --id=astral-sh.uv -e`, then reopen PowerShell.
The first `uv run` prepares Python 3.12 and the locked dependencies automatically.

```sh
uv run spruce auto docs/benchmarks/fixtures/ParkBench.jpeg
uv run spruce auto "Family Photos"
uv run spruce auto "Family Photos" --correction adaptive --shadows 10 --highlights -5
uv run spruce auto "Family Photos" --no-subfolders --correction conservative
uv run spruce auto docs/benchmarks/fixtures/ParkBench.jpeg --upscale --output-parent "Finished Photos"
uv run spruce auto --help
```

- **Default** uses Aggressive correction, automatic dehazing and native resolution.
  The app checks each edit, retries weaker corrections where appropriate and
  reports anything worth reviewing. It uses bundled models and local filters
  even if you have installed other models.
- **Adaptive** matches the iPhone and iPad default. Use `--correction adaptive` to
  choose settings for each photo and print the scene label. Choose `conservative`,
  `aggressive`, `detail`, `backlit` or `low-light` for a fixed preset.
  `--brightness`, `--shadows` and `--highlights` take integer offsets from −100
  to 100. Zero leaves the preset unchanged.
- **Personal profiles** can adjust Adaptive edits with `--profile PROFILE.json`.
  [Train a profile](../preferences.md) using examples of your preferred edits.
- **Output** goes beside the source. `--output-parent` selects an existing parent
  folder. Keep it outside the input folder. Edits use JPEG for JPEG and HEIF
  inputs, and PNG for PNG. A changed `scan.heic` becomes `scan_enhanced.heic.jpg`.
- **Folders** keep their structure in a new sibling ending in ` - Enhanced`.
  The scan skips hidden files, links, managed libraries and previous outputs.
  Unchanged photos are copied byte for byte. Repeat runs use fresh names.
- **Errors** identify the file. Other photos continue. A nonzero exit code
  signals a failure. For pause, resume and review, use [collections](#automatic-collections).

For the [park bench photo](../benchmarks/fixtures/ParkBench.jpeg), the default
edit flags strong local contrast. To see a gentler edit, repeat the first
command with `--correction conservative` and compare the shadows in the suits.
[See measurements for both settings](../benchmarks/README.md#park-bench).

The following sections describe separate commands. Use `spruce auto` for app
behaviour, `spruce FILE` to choose an individual treatment and `spruce collection`
for large jobs with saved progress.

## Choose a treatment

```sh
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --preset natural --preview 1280 --compare
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --preset restore --output restored.png
uv run spruce --help
```

The first command writes `ParkBench_preview.jpeg` and `ParkBench_preview_comparison.jpg`.
The second saves a full-resolution PNG. Choose fresh output names for another run.
Without an explicit treatment, this command uses Pop at full strength, or SeedVR2
at 35% when MLX-Gen is available.

## Presets

| Preset | Processing |
| --- | --- |
| `pop` | Apply the same Aggressive regional correction and quality checks as the Apple apps. |
| `natural` | Estimate noise and brightness, then adjust shadows, local contrast and edge detail. |
| `restore` | Increase contrast and correct mild colour casts using near-neutral midtones. |
| `portrait` | Use gentler sharpening and reduce adjustment around detected faces. |
| `landscape` | Emphasise edge detail and local contrast. |
| `low-light` | Prioritise luminance noise reduction and shadow lift. |
| `ai` | Blend the original with SeedVR2 restoration. |
| `hybrid` | Run restore first, then blend AI detail near edges while masking detected faces. |

`--model faithful` is an alias for `--preset natural`. The `ai` and `hybrid`
presets use SeedVR2 3B 4-bit. Choose a model, a preset or `--compare-models`.

**AI can invent details and change faces.** Frontal face detection can miss
people, especially in profiles, group shots or damaged scans. Check important
details at full resolution before processing a collection. For archival work,
start with a conventional preset.

## Facial detail and compatibility

Choose **Aggressive** on iPhone, iPad or Mac, or use **Pop** in the CLI.
PhotoSpruce automatically looks for small and overexposed faces. It
increases local contrast around faint edges and uses detail from colour
channels that still have highlight information. Corrections taper at the face
boundary. Fully white pixels have no texture to recover. PhotoSpruce does not
generate replacement eyes, mouths or other features.

```sh
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --preset pop -o ParkBench-pop.jpeg
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --preset pop --upscale -o ParkBench-2x.png
uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --correction aggressive
```

**Conservative** keeps the usual face exposure adjustments and skips this extra
detail pass. Both correction levels check facial structure. **AI 2×** checks
the enlarged image against the original again. Standalone model runs and
Fast mode without AI 2× do not use this new safeguard.

When there is enough evidence, the Apple apps show **Facial structure** on a
scale of 0 to 1. Higher means that local edges and colour are more consistent
with the original. The weakest measured region across all detected faces
determines the score. Use Split view to check eyes, mouth and skin texture.

| Score | What PhotoSpruce does |
| --- | --- |
| 0.92 to 1 | Passes the facial structure check. Other quality checks still apply. |
| 0.85 to below 0.92 | Flags the result for close inspection. |
| Below 0.85 | Retries the correction at half strength, then keeps the original if it still fails. If AI 2× fails, the entire output is a bicubic enlargement of the original. |
| No score | No face was detected or there was too little structure to measure. |

This is an appearance heuristic. It cannot verify identity or prove that lost
details are correct. Detection can miss small, obscured or severely washed-out
faces. Checks run locally before file encoding. Metrics contain numeric
summaries, without face crops, coordinates or identity data.

To inspect a collection, use `uv run spruce collection ./photos --action report`
with the same destination and options as the run. See the [Lab guide](../lab.md#checking-facial-detail)
for the score calculation and JSON fields.

## AI 2× and acceleration

Enable **AI 2×** before enhancing in either Apple app.
For individual files, batches and resumable collections use `--upscale`.

```sh
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --preset pop --upscale -o ParkBench-large.jpeg
uv run spruce ./photos --batch --upscale --output-dir ./larger
uv run spruce collection "./Family Photos" --upscale
```

After corrections, a [small neural network](../../photospruce/ai/train_upscale.py)
predicts four luminance adjustments from each 5×5 neighbourhood. It was trained
on synthetic textures and edges. The weights ship with PhotoSpruce and require
no download. Colour and transparency use bicubic interpolation. Doubling width
and height makes four times as many pixels. This can improve small photos and
scans. Inspect edges, faces and text since the model estimates missing detail
and can amplify noise. Native resolution remains the default.

The input limit is 13 MP on mobile and 20 MP elsewhere, with a maximum side
of 32,750 pixels. Oversized inputs are reported as failures. Turn off AI 2× for
those photos. Files that need no correction can still be enlarged. An explicit
collection choice of `original` always keeps the source bytes. Scaled collection
folders end in `-2x`. Repeat `--upscale` for job actions. Comparison sheets show
corrections at input resolution. Use a single model for upscaling.

Quality and Pop use Metal on Apple hardware for colour, contrast and detail
finishing and the 2× model. The Mac CLI builds the Metal bridge in a temporary
folder using Command Line Tools. The Apple apps ship it prebuilt. Elsewhere,
a compatible PyTorch build can use CUDA, ROCm or Intel XPU. The same stages
fall back to CPU when unavailable. Analysis, decoding and other filters still
use CPU. Desktop rendering overlaps tiles according to CPU and memory capacity.
Mobile processes tiles serially to limit peak memory. Collection reports record
`quality.render_backend`, `quality.tile_workers` and, for scaled jobs,
`upscale_backend`. Set `PHOTOSPRUCE_CPU=1` to disable these accelerator paths.
The optional SCUNet and SeedVR2 workers have separate device controls.

## Command-line options

- `--strength` controls the final blend for every preset from 0 to 1. At zero,
  the correction is skipped unless a comparison needs it. Explicit AI 2× still runs. JPEG is still re-encoded.
- `--preview 1280` limits the longest edge before processing. Without it the
  output keeps the oriented input dimensions unless you use `--upscale`.
- `--compare` adds a side-by-side JPEG with matching centre crops at 1:1.
  `--strengths` accepts up to six values for the sheet. The main output uses
  `--strength`. Put the input path before the list of strengths.
- `--output` selects a JPEG or PNG path for one photo. `--output-dir` creates
  a destination folder and preserves the generated names.
- `--dry-run` reports dimensions, estimated brightness and noise, preset,
  strength and planned destination without writing files or starting MLX.
- `--stats` reports elapsed time and peak resident memory for the CLI and
  largest child process on macOS and Linux. These peaks exclude some GPU
  allocations and may occur at different times.
- `--low-ram` reduces the SCUNet tile width from 768 to 384 pixels or
  activates MLX low-memory mode with a 2 GB cache limit. Total
  memory use can be much higher. VAE tiling is always enabled. Start with a
  small preview on a 16 GB machine.
- `--timeout 600` sets the maximum seconds per model invocation, including a
  whole group in batch mode. A lock prevents concurrent model runs across
  this user's CLI processes sharing the same temporary directory.

## Batch processing

```sh
uv run spruce ./photos --batch --preset restore --dry-run
uv run spruce ./photos --batch --preset restore --output-dir ./restored --stats
```

Batch mode scans the top level only and skips names ending in `_enhanced`,
`_preview` or `_comparison`. Single-model batches load the model once per group
of up to four photos. Comparison batches process one photo at a time.
Intermediates use a temporary folder. Errors are reported per file
and processing continues. A nonzero exit status means at least one failure,
including existing destinations. If MLX stops partway through a group,
completed images are kept. Retry missing results individually.

## Automatic collections

Start with a small folder of ordinary image files. For Apple Photos, export
the originals to a folder first. No photo is sent to a server. A dry run
counts inputs without creating files, decoding images or starting a model.

```sh
uv run spruce collection "./Family Photos" --dry-run
uv run spruce collection "./Family Photos" --background
uv run spruce collection "./Family Photos" --action status
```

The collection default is **Quality** with aggressive corrections. The output
is a sibling named `Family Photos-enhanced-aggressive`. Use `--correction conservative`
for a gentler edit. The updated colour and shadow corrections use Quality
recipe v5. To reprocess a collection started with an older Quality recipe,
choose a fresh destination with `-o`. This also applies to Quality with AI 2×.
Existing results remain intact.

```sh
uv run spruce collection "./Family Photos" --correction both
uv run spruce review "./Family Photos"
```

The paired run also creates `Family Photos-enhanced-conservative`. The two passes run
sequentially and have separate queues. Use `--correction aggressive` to run,
resume or inspect just that folder. Use one correction at a time for `-o`,
`--background` or job actions. A custom destination cannot be reused with a
different correction, mode, neural setting or dehaze setting. Use a fresh path
when comparing settings. Both variants read the unmodified source.

### Quality processing

Quality measures flat regions and detailed edges at native resolution, checks
grain at three scales and looks for discontinuities across JPEG block edges.
A 960 px overview guides tonal correction. The bundled [YuNet model](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
locates faces for feathered exposure and contrast adjustments. Its
[MIT licence](../../photospruce/faces/yunet-LICENSE.txt) accompanies the March 2023
ONNX checkpoint. No face identification or replacement is performed.

Quality uses a local filter to soften JPEG block boundaries. When measured
grain reaches 2.2 grey levels at any of the three scales, the worker can also
denoise a guide up to 1280 px on its long side. This requires sufficient memory
and the [SCUNet extra](#optional-scunet-support) with cached weights on Metal or CUDA. It blends a limited
correction into the original at native resolution, strongest away from edges.
Without a compatible device, or with `--neural off`, the pipeline uses local
filtering. Collections do not fetch weights. Input-dependent processing also
includes chroma smoothing, stain correction, selective vibrance and sharpening
at two scales. Muted monochrome and sepia images skip colour expansion.
Quality checks for severe blue loss when shadows have almost no blue and
even bright areas look yellow. It estimates a separate correction across
brightness levels and reduces large colour shifts around detected faces.
Uniform sepia and scenes with neutral whites skip this stronger treatment.
See the [blue loss regression tests](../../tests/color/test_blue_loss.py).

Bright candles or reflections can occur in a mostly dark photo. Quality now
lifts the shadows in these scenes when the darker tones show enough variation
above the grain. The extra lift fades to zero at black and in the highlights.
Without a neural guide, the engine also smooths grain in flat shadow areas
while protecting edges. Both corrections run automatically in Quality mode.
Conservative uses a smaller lift. Neither setting can recover detail from solid black.

Where the cast agrees across several brightness bands, the pipeline also uses
a partial CIELAB correction. On heavily textured prints, repeated horizontal
and vertical peaks in multiple flat samples can trigger a narrow frequency
filter. It suppresses regular print patterns and flags the result for review.

`--dehaze auto` combines raised black levels with a smoothed local dark-channel
estimate. Use `--dehaze off` for intentional fog, white paper or a hazy look,
or `--dehaze on` to try a stronger black point and local correction. Other
exposure and contrast adjustments remain enabled. Dehazing cannot recover
detail lost to clipping and can exaggerate dust, noise and colour casts.

Each photo is assessed independently, including a check on the same regions
after rendering. Elevated clipping, detail loss, grain or face exposure risk
triggers a half-strength retry. Remaining risks keep the original.
When the edit passes these checks but has a weak score, Aggressive offers it
for review and Conservative retains the original. Inspect images marked for review. The scores are heuristics
and have a different scale from Fast mode. Quality leaves numerical confidence
unset. The per-file `quality` report includes the plan, measurements and
applied blend. A manual choice can override most automatic checks. The facial
structure safeguard remains active. For example,
after checking the images from `--action review`, use a listed method to save
a chosen version as a separate file.

```sh
uv run spruce collection "./Family Photos" --choose "1998/scan.png" quality-aggressive
```

### Comparing and rating results

`spruce review` creates a local HTML gallery for every matching photo.
Use `--previous PATH` for an optional earlier output, and `--conservative PATH`
or `--aggressive PATH` for custom destinations. Keep the gallery alongside the
folders it links to. Open it in a browser, choose any two versions, then zoom
and drag to pan both together. Browser support for HEIF varies. Open the
linked file separately if necessary. Export your picks before closing the
page. The JSON contains filenames, preferences and notes, and can be imported
in the same gallery. It does not replace photos or train a model.

If the browser shows a blank image or `ERR_ACCESS_DENIED`, create a
self-contained gallery. For example, on macOS run these commands from
the repository root.

```sh
uv run spruce review examples --embed
open PhotoSpruce-review-examples-embedded.html
```

The embedded gallery includes full copies of the photos and their metadata.
Keep it private and allow extra disk space. The original linked gallery stays
in place. To carry over ratings, use **Export picks** in the original gallery
and **Import picks** in the embedded one. Use `-o` to choose a new filename
when rebuilding.

Use `--mode fast` for faster preset selection and camera shoot reuse. This retains
the old sibling destination `Family Photos - Enhanced`. Repeat the same options
when resuming jobs or inspecting their queues. The single-image command has
its own model and strength controls.

### Storage and originals

Use `-o PATH` to choose another destination and repeat that option on every
command for the job. Use separate, trusted, local source and destination
trees. Keep the destination off synced drives if the photos must stay local.
Relative paths are mirrored. Unchanged originals are copied byte-for-byte.
Edited HEIC/HEIF images gain a `.jpg` suffix. Edited JPEG and PNG files use
the existing metadata and alpha handling described below.

The scanner skips links, hidden names, common app and photo library bundles,
PhotoSpruce output trees and generated filename suffixes. The worker checks
disk space, estimated available RAM and an 80 MP ceiling before expensive
processing. Unreadable or oversized images are reported as failures. Other
files continue. Existing outputs are never replaced. If a source or result
changes, select a fresh destination for the new version.

### Control and recovery

Without `--background`, progress appears in the terminal as JSON Lines.
Interactive runs use normal priority and all available OpenCV threads.
Detached `--background` jobs run at reduced priority with at most four OpenCV
threads. The existing `--foreground` option remains available.
Detached runs print a PID and log path. Commands take effect at photo boundaries.

```sh
uv run spruce collection "./Family Photos" --action pause
uv run spruce collection "./Family Photos" --action resume
uv run spruce collection "./Family Photos" --action cancel
uv run spruce collection "./Family Photos" --action report > report.jsonl
uv run spruce collection "./Family Photos" --action review
```

Resume wakes a paused worker. After cancellation, a crash or reboot, repeat the
original run command. SQLite stores pending work and the latest per-file state
in the destination's private `.photospruce` directory. Each run rescans for new
files, retries failures and skips completed files by relative path, size,
modification time and pipeline revision. These checks are not content hashes.
A file published just before an interruption may require manual inspection
if its completion record was never committed. Keep the queue, logs and review
images private. They contain paths and may contain photo content.

### Fast mode selection and review

A 384 px overview measures exposure, contrast, colour and clipping. On larger
images two native-resolution crops also measure texture and noise. The
selector compares the original and Natural with eligible Portrait, Low light,
Restore, contrast and colour balance edits. Landscape remains available for
explicit single-photo and batch requests and for choices from older reviews. With cached SCUNet weights, sufficient RAM and a compatible
Metal or CUDA GPU, noisy photos can also use a reusable isolated SCUNet worker.
The collection command downloads no weights and excludes generative SeedVR2.
To populate the SCUNet cache intentionally, run a single photo with
`uv run --extra scunet spruce docs/benchmarks/fixtures/ParkBench.jpeg --model scunet --preview 640 -o ParkBench-scunet.jpeg` first.

The original scores zero. Positive gain rewards correction of exposure,
contrast, noise and colour deficits, penalising clipping, detail loss and
large pixel shifts. Each photo is scored individually. The selected full-size render is
sampled again before encoding. Gains below 0.5 or more than 1.5 percentage
points of additional channel clipping cause an automatic fallback to the
original. For strong consistent tints, `balance` estimates separate CIELAB
offsets in shadows, midtones and highlights. The correction tapers toward
black and white. The detector avoids correcting warm paper as a yellow cast
and rejects conflicting colour directions. In dark images `balance-light`
also tests lifting shadows after colour correction.

The 0–100 `confidence_score` estimates how firmly the checks support an edit.
It combines preview agreement with the full render and separation
between visually distinct candidates. Near ties (less than 0.6 apart) flag
review only if mean absolute RGB difference reaches 4 levels, or 8% of pixels
differ by at least 14 levels in one channel. Model errors, weak full-size
gain, increased clipping, strong unresolved tints and preview disagreement
can independently trigger review. Manual decisions have no numerical score.
Use a fresh destination when switching pipeline revisions to preserve earlier
results.

Open the HTML path printed by `--action review` to see labelled preview sheets.
Use a relative path and one of the displayed methods to save a separate
chosen version and resolve that item. The automatic output is retained.

```sh
uv run spruce collection "./Family Photos" --mode fast --choose "1998/scan.png" natural
```

### Fast mode shoot grouping

Fast mode keeps up to 64 representative photos in memory as compact profiles
for one run. Two photos must independently favour the same edit before a
later photo can try just that edit against the original. A match requires
the same camera, EXIF `DateTimeOriginal` within 30 minutes, matching dimensions
(allowing rotation), file type and eligible methods. Exposure, contrast,
noise, cast, edges, clipping and RGB histograms must remain close to the first
photo in the group.

Scans, recognised exports and photos without reliable capture data get an
independent comparison. PhotoSpruce never reuses a decision to keep an original.
A weak or unexpected preview score restores the remaining comparisons.
After eight shortcuts the group gets another full comparison. A failed
quality check retires the recommendation. Each frame gets its own settings
and full-size validation. Manual choices never train a group. Camera names
and dates stay out of grouping reports, although output photos can retain EXIF.

The per-image `grouping` report records the evidence, prior confirmations,
shortcut and saved trials. With an edit shortcut the score margin compares the
edit with the original only. Use `--independent` with a **fresh destination**
to compare every eligible option. Existing completed files are still skipped.
Run `uv run python tests/eval/benchmark_shoots.py` to compare timings, trial counts
and output bytes on 24 synthetic images including a lighting change.

### Measurements

The report includes scores, the selected method, review reasons, timings,
hardware and available memory. Quality records regional measurements in
`quality.before` and `quality.after`. Fast records preview features in
`features` and `after`, plus full-render gain and shoot grouping. Existing
queues keep their completed results. Use a new destination to rerun all
photos with the current selection rules.
`wall_s` is elapsed seconds. `cpu_s` estimates process-tree CPU seconds and
`cpu_cores` is the average number of busy cores. `peak_rss_mb` samples summed
resident memory every 150 ms and at boundaries. It can miss brief peaks or
count shared pages twice. GPU calls record elapsed time and either CUDA peak
allocated memory or Metal driver allocation after inference. Memory uses MiB.
GPU time includes transfer and worker startup. Do not add Metal and RSS figures
as they can overlap. Run totals sum per-photo CPU and include scanning and
pauses in wall time.

Run `uv run python tests/orchestration/benchmark_collection.py` for a reproducible synthetic
Fast mode benchmark. It compares rendered outputs against a known clean gradient using
PSNR in dB, checks exact preservation and verifies the second run skips outputs.
Higher PSNR indicates lower pixel error on this fixture. Real collections need
visual review, particularly portraits, artistic lighting and fine textures.

### Local collection metrics

Collection runs record local SQLite history and rotating JSON event logs by default.
The final JSON line includes the run ID. Reports use the most recent finished run
unless you supply an ID. Replace the example numbers with IDs from your history.

```sh
uv run spruce metrics history
uv run spruce metrics summary --run 2
uv run spruce metrics bottlenecks --run 2
uv run spruce metrics compare 1 2
uv run spruce metrics export --run 2 --format csv > metrics.csv
uv run spruce report --run 2 --compare 1 -o comparison.md
uv run spruce collection ./photos --no-metrics --log-level off
```

Use `PHOTOSPRUCE_METRICS=0` and `PHOTOSPRUCE_LOG_LEVEL=off` to disable both
across runs. Logging levels are off, error, warning, info and debug. Info logs
run boundaries, warnings and failures. Debug adds decisions. Each file rotates
at 1 MiB with three backups. To erase history, the local image key and event
logs, stop workers and run `uv run spruce metrics clear --yes`. The separate destination
queue, review sheets and background progress logs still contain job-specific
paths. Clearing application history leaves these files and exports in place.

The default directory is `~/Library/Application Support/PhotoSpruce` on macOS,
`%LOCALAPPDATA%/PhotoSpruce` on Windows and `$XDG_STATE_HOME/photospruce`
(falling back to `~/.local/state/photospruce`) on Linux. Use
`PHOTOSPRUCE_DATA_DIR` to choose a private local directory. Keep it outside
source folders, cloud storage and repositories. The database is unencrypted.
It uses a per-database secret and a file content digest to match exact inputs
across runs. Re-encoding or changing metadata changes the ID. The extra file
read is included in collection wall time. Metrics and event logs omit paths,
raw errors, EXIF and image bytes. Treat exported data as private.

Observations are batched every 25 photos and on completion. They include
dimensions, input and result measurements, scores, review reasons and
manual choices. Fast mode also includes confidence and grouping. Candidate stages include rendering and assessment.
The CSV stages field stores elapsed seconds, process CPU seconds and end-of-stage
RSS in MiB in that order. Stage RSS shows total resident memory at that instant.
Run CPU totals cover per-photo processing and can exclude database and startup
work. A failed storage operation disables the affected recorder for that run.
Interrupted or force-quit runs may be incomplete. Use fresh destinations for
benchmarks since resumed jobs skip previously completed files.

## Optional SCUNet support

The basic install includes local correction, face detection and AI 2×.
For SCUNet or PyTorch acceleration, install the optional packages first.

```sh
uv sync --locked --extra scunet
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --model scunet --preview 640 -o ParkBench-scunet.jpeg
```

The first explicit SCUNet run downloads the weights. Collections only use
cached weights when resources allow. Use `--neural off` on a Quality
collection to stick to the app's filters.

## Optional SeedVR2 support

On Apple Silicon, installing MLX-Gen enables Hybrid, all four comparison
models and the SeedVR2 3B 4-bit default at 35% strength with seed 42.
Allow several GB for the model download. To return to the base install,
run `uv sync --locked`.

```sh
uv sync --locked --extra seedvr2 --extra scunet
uv run mlxgen download --model AbstractFramework/seedvr2-3b-4bit
```

For an offline first run without weights, use `--preset natural`. The five
conventional presets use NumPy, Pillow and OpenCV and work without MLX.

To compare three strengths with one Hybrid model pass, run the following command.

```sh
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --preset hybrid --strength 0.35 --strengths 0.15 0.35 0.6 --low-ram -o ParkBench-hybrid.jpeg
```

## Compare four models

After enabling SeedVR2, download the additional SeedVR2 weights once. These two
downloads together take about 10 GB. SCUNet retrieves its 69 MiB checkpoint
on first use and verifies its SHA-256 digest before loading.

```sh
uv run mlxgen download --model AbstractFramework/seedvr2-3b-8bit
uv run mlxgen download --model AbstractFramework/seedvr2-7b-4bit
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --compare-models --preview 960 --strength 1 --low-ram --stats
```

| `--model` | What to inspect |
| --- | --- |
| `seedvr2-3b-4bit` | Current default, also called `seedvr2`. Use as the baseline. |
| `seedvr2-3b-8bit` | Same model with higher weight precision. Check fine textures. |
| `seedvr2-7b-4bit` | Larger restoration network. Check edges, lettering and facial details. |
| `scunet` | Real-photo PSNR denoiser. Check grain and whether subtle textures survive. |

All four models receive the same oriented pixels, resolution and final blend.
Strength 1 makes the differences easiest to spot. Omit it for the standard
35% blend. The command writes `ParkBench_preview_models_comparison.png` with the
original, four results, elapsed times and aligned 1:1 centre crops. It also
saves four individual PNGs such as `ParkBench_preview_scunet_enhanced.png`.
Use `--output-dir` to compare another setting without filename conflicts.
`--output` names the sheet and its stem determines the individual names.
For full resolution omit `--preview`. Start small on a 16 GB Mac.

Models run sequentially in separate processes. Times include startup, model
loading and processing. If one fails, its column is marked unavailable, other
results are kept, and the CLI returns a nonzero exit code. Use `--compare`
or `--strengths` separately for single-model blend comparisons.

To apply your choice to a single image or directory, use commands like these.

```sh
uv run spruce docs/benchmarks/fixtures/ParkBench.jpeg --model seedvr2-3b-8bit --strength 0.5 --output ParkBench-restored.png
uv run spruce ./photos --batch --model scunet --strength 1 --output-dir ./denoised
```

[SCUNet](https://github.com/cszn/SCUNet) uses the authors' real-colour PSNR
weights in `~/.cache/photospruce/` with Spandrel and PyTorch. It uses CUDA or Metal
when available or CPU otherwise. PhotoSpruce also reuses weights from the
previous `~/.cache/photo-enhancer/` directory. Large images are processed in overlapping
tiles with 64 pixels of context. SeedVR2 uses the [MLX-Gen packages](https://github.com/lpalbou/mlx-gen/blob/main/docs/upscaling.md).

## Files and privacy

The preset CLI defaults to the source format for JPEG and PNG, and JPEG for HEIC
and HEIF. Choose PNG to retain transparency. The pipeline processes 8-bit
RGB, normalises EXIF orientation and copies readable EXIF and eligible RGB
ICC profiles. It does not preserve all XMP, IPTC, HDR or multi-image data.
EXIF can include GPS coordinates. Check metadata before sharing.

Processing is local. Model downloads need the internet. Files saved in iCloud
Drive may sync through macOS. Git ignores the `photos/` directory and supported
photo formats except for the app artwork and approved benchmark fixtures.
Review `git status` before committing.
