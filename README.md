<img src="photospruce/static/logo.svg" width="72" alt="">

# PhotoSpruce

Enhance a photo, an iPhone or iPad album, or a whole folder locally. Compare the results side by side
or with a draggable divider. Originals stay untouched. Works with JPEG, PNG,
HEIC and HEIF.

The Mac app is a thin SwiftUI wrapper. It handles file selection, progress
and visual comparison. Python scans folders, enhances photos, checks quality
and saves copies. Our goal is to run that same Python engine on **macOS,
Windows and Linux**. Windows and Linux runs still need validation.

**PhotoSpruce** is the app for [Mac](#build-install-and-run-the-mac-app),
[iPhone and iPad](#install-on-iphone-or-ipad). **[PhotoSpruce Lab](docs/lab.md)**
is the open-source Python workspace for trying new treatments and testing
whether they improve a photo.

## Install on iPhone or iPad

You need a Mac with the full [Xcode app](https://developer.apple.com/xcode/),
an Apple Account, and an iPhone or iPad running iOS or iPadOS 17 or later.
The app processes photos on your device. Xcode bundles Python automatically.
You don't need to install Python or the Mac app separately.

1. **Open the project.** Download or clone this repository on your Mac.
   Keep the folders together and double-click `ios/PhotoSpruce.xcodeproj`.
   Let Xcode install iOS support if prompted.
2. **Sign in.** In **Xcode → Settings → Accounts** (or **Apple Accounts**),
   add your Apple Account. Click the blue **PhotoSpruce** project in the
   sidebar, then the **PhotoSpruce** target. Under **Signing & Capabilities**,
   leave automatic signing on and choose your **Team**. A free **Personal Team**
   works. If Xcode says the bundle identifier is taken, change it to a unique
   name such as `com.yourname.photospruce`.
3. **Connect the device.** Plug it into your Mac, unlock it and tap **Trust**
   if asked. Choose your device next to the **PhotoSpruce** scheme in the
   Xcode toolbar. If prompted, turn on **Settings → Privacy & Security →
   [Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device/)**
   on the device, restart and confirm.
4. **Run.** Click **▶** in Xcode or press **⌘R** to install PhotoSpruce.
   Keep your Mac online for the first build while it downloads the verified
   Python runtime and image libraries. You can then open PhotoSpruce from
   the Home Screen. To update an existing installation, run this step again.
5. **If you see “Untrusted Developer,”** dismiss the alert and keep your
   iPhone or iPad connected to the internet. On the device, open
   **Settings → General → VPN & Device Management**. Under **Developer App**,
   tap **Apple Development** for the account you used in Xcode. Only tap
   **Trust** if you recognize the account. Confirm, restart if prompted,
   then open **PhotoSpruce** again.
6. **Try a photo.** Tap **Choose Photo**. Leave **Aggressive** selected for
   richer colour, clearer shadows and [facial detail recovery](#facial-detail-and-compatibility), or choose **Conservative**
   for a gentler edit. Optionally enable **AI 2×**, then tap **Enhance Photo**. Drag the split divider or pinch
   to zoom. Tap **Save a Copy** and allow adding to Photos when asked.
   **Original kept** means the checks found no safe improvement. No duplicate
   is saved.

With a [free Personal Team](https://developer.apple.com/help/account/basics/about-your-developer-account),
reconnect and run again after seven days to renew signing.

### Enhance an album on iPhone or iPad

1. Tap **Choose Album** or the stack icon. Choose the correction and optionally
   enable **AI 2×**. Tap **Show My Albums** and allow full Photos access to list
   albums and Favorites. You can also use **Select Multiple Photos** with the
   system picker without giving PhotoSpruce full library access.
2. Tap an album to start. Keep PhotoSpruce open. It processes one still image at
   a time and holds the originals and previews in temporary storage for review.
   Large albums need free space for these files. **Stop** finishes the current
   photo and keeps completed edits available for review.
3. Use the arrows and comparison menu to inspect the edits. All edits start
   selected. Tap **Include** to exclude or reselect an image, or **Deselect All**
   to pick just a few. Tap **Save** to write the selected copies. With album
   access these go into a new album ending in `– Enhanced`. Picker-only saves go
   to Photos. Closing without saving discards the temporary edits.

The mobile app accepts still images up to 26 megapixels, or 13 MP for AI 2×.
Both settings use the Mac app's [Python enhancement and evaluation code](photospruce/orchestration/automatic.py).
The engine checks regional tone, colour, noise, detail and faces. It can retry
at half strength, flag a result for review or keep the original. Processing
works offline once the photo is on the device. PhotoSpruce never needs an
image server. Photos may first need to fetch an iCloud original.

Edits to PNGs preserve transparency. JPEG and HEIC inputs produce JPEG copies.
The mobile app omits EXIF metadata and Live Photo motion. Apple ImageIO decodes
HEIC on iOS, so pixels may differ from Mac decoding even with identical settings.

### How the mobile build works

The [shared file list](apple/engine.txt) selects the same engine and YuNet face
detector for both Apple apps. The [iOS build phase](ios/embed.py) packages
[embedded CPython](https://docs.python.org/3.13/using/ios.html) from
[BeeWare](https://github.com/beeware/Python-Apple-support) and
[iOS wheels](https://flet.dev/docs/reference/binary-packages-android-ios/)
for Pillow, NumPy and OpenCV. It checks each download against
[pinned SHA-256 hashes](ios/dependencies.json) and caches archives under
`build/mobile-deps/`. Only the build Mac downloads code. Xcode's user script
sandbox is disabled for this target because packaging creates nested framework
files. The installed app runs in the standard iOS sandbox.

Run `make ios` for an unsigned device build. With uv and an iOS simulator
runtime installed, `make test-mobile` runs the production bridge on simulated
iPhone and iPad devices using a separate test bundle. It compares both
correction levels against Mac decisions, review reasons and output pixels.
The tests use synthetic images and one [birthday scan](docs/benchmarks/fixtures/birthday-cast.jpg)
approved for public testing. They do not access your photo library.
`make test-album` creates a disposable iPhone simulator, grants the test app
Photos access there, processes three fixtures and checks that two selected
copies are saved separately. It deletes only that simulator on exit.

## Build, install and run the Mac app

**Already have PhotoSpruce.dmg?** Double-click it and skip to step 2.
The app runs offline on Apple Silicon with macOS 14 or later. It includes
its own Python runtime.

1. **Build.** From the repository root, run the following commands. You need
   Xcode Command Line Tools and [uv](https://docs.astral.sh/uv/). If missing,
   install them with `xcode-select --install` and `brew install uv` respectively.

   ```sh
   make mac
   open dist/PhotoSpruce.dmg
   ```

2. **Install.** Drag **PhotoSpruce** onto **Applications** in the disk image.
   Eject the disk image and open **PhotoSpruce** from Applications.
3. **Enhance.** Click **Open Folder** or **Open Photo**, or drop one onto the
   window. **Aggressive** is the default. Choose **Conservative** for gentler
   corrections. **AI 2×** is optional. **Include subfolders** is on by default. Turn it off to process
   only photos directly in the selected folder. You can adjust both options in
   **Open Folder** or below the preview before clicking **Enhance Folder**.
   For a single photo, click **Enhance Photo**. For Apple Photos, export the
   photos to a regular folder first.
4. **Compare.** Select a thumbnail or use the arrow keys as results arrive.
   Choose **Side by Side** to see the original on the left and the result on
   the right. Double-click a detail in either photo, pinch, or use the zoom
   slider. Drag either zoomed photo to pan both together. Click **Fit** to see
   both photos in full. In **Split**, drag the divider to compare the same
   area. **Show in Finder** reveals the saved file.

A folder named `Holiday` gets a sibling named `Holiday - Enhanced` with the
same subfolders. A single `beach.jpg` gets a copy named `beach_enhanced.jpg`.
Change **Save in** to pick another parent folder. Repeated runs add a number
to avoid overwriting earlier results. Edited HEIC and HEIF photos become JPEGs.
**Original kept** means the quality checks preferred an unchanged copy.
**Stop** keeps finished files. Use the [collection CLI](#automatic-collections)
for resumable jobs.

The app uses [Quality processing](#quality-processing) with automatic dehazing,
the bundled YuNet face detector and local filters. The optional neural restoration
models are available through Python. The DMG build is ad-hoc signed for local use.
Before distributing the app publicly, follow Apple's [Developer ID signing and notarization
workflow](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution).

## PhotoSpruce Lab

Compare the unchanged original, automatic correction and optional alternatives.
[The contributor guide](docs/lab.md) covers custom methods, evaluation metrics,
the synthetic benchmark and optional PyIQA models.

```sh
uv run spruce lab docs/benchmarks/fixtures/faded-before.png --preset restore
```

## Run PhotoSpruce with Python

The Python CLI and local browser viewer run independently of SwiftUI.
With [uv](https://docs.astral.sh/uv/) installed, run these commands from
the repository root in a terminal or PowerShell. Replace `image.jpg` with
a photo of your own.

```sh
uv sync --locked
uv run spruce image.jpg --preset natural --preview 1280 --compare
uv run spruce image.jpg --preset restore --output restored.png
```

The first photo command writes `image_preview.jpg` and a comparison sheet named
`image_preview_comparison.jpg`. The second saves a full-resolution PNG. Use a
fresh output name for another run. Run `uv run python -m photospruce --help`
to see the same CLI through Python.

- [Presets](#presets) and [command-line options](#command-line-options) for one photo
- [Batch processing](#batch-processing) for a single directory
- [Automatic collections](#automatic-collections) for nested folders, recovery and review
- [Optional SeedVR2 support](#optional-seedvr2-support) and [model comparison](#compare-four-models)
- [Local browser viewer and API](#local-viewer-and-api) and [development](#development)

On macOS, `make install` automates Python setup. It installs uv if missing, syncs
`uv.lock`, and checks the console command. On iCloud Drive, macOS can hide the
editable installation's Python path file. The installer links the package into
the project's virtual environment there. Re-run `make install` if you recreate
the environment. OpenCV 4 is shared with MLX-Gen.

The base install includes the conventional presets and SCUNet. Without
MLX-Gen, the default is Pop at full strength. Other presets start at 35%. The optional SeedVR2 and
Hybrid paths use MLX-Gen and require Apple Silicon. For the same local
filters as the Mac app, use `uv run spruce collection ./photos --neural off`.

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

Choose **Aggressive** on iPhone, iPad or Mac, or use **Pop** in the viewer or
CLI. PhotoSpruce automatically looks for small and overexposed faces. It
increases local contrast around faint edges and uses detail from colour
channels that still have highlight information. Corrections taper at the face
boundary. Fully white pixels have no texture to recover. PhotoSpruce does not
generate replacement eyes, mouths or other features.

```sh
uv run spruce portrait.jpg --preset pop
uv run spruce portrait.jpg --preset pop --upscale -o portrait-2x.png
uv run spruce lab portrait.jpg --correction aggressive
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
with the same destination and options as the run. See the [Lab guide](docs/lab.md#checking-facial-detail)
for the score calculation and JSON fields.

## AI 2× and acceleration

Enable **AI 2×** before enhancing in either Apple app or the local web viewer.
For individual files, batches and resumable collections use `--upscale`.

```sh
uv run spruce scan.jpg --preset pop --upscale
uv run spruce ./photos --batch --upscale --output-dir ./larger
uv run spruce collection "./Family Photos" --upscale
```

After corrections, a [small neural network](photospruce/ai/train_upscale.py)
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
  this user's local CLI and viewer sharing the same temporary directory.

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
[MIT licence](photospruce/faces/yunet-LICENSE.txt) accompanies the March 2023
ONNX checkpoint. No face identification or replacement is performed.

Quality uses a local filter to soften JPEG block boundaries. When measured
grain reaches 2.2 grey levels at any of the three scales, the worker can also
denoise a guide up to 1280 px on its long side. This requires sufficient memory
and cached SCUNet weights on Metal or CUDA. It blends a limited
correction into the original at native resolution, strongest away from edges.
Without a compatible device, or with `--neural off`, the pipeline uses local
filtering. Collections do not fetch weights. Input-dependent processing also
includes chroma smoothing, stain correction, selective vibrance and sharpening
at two scales. Muted monochrome and sepia images skip colour expansion.
Quality checks for severe blue loss when shadows have almost no blue and
even bright areas look yellow. It estimates a separate correction across
brightness levels and reduces large colour shifts around detected faces.
Uniform sepia and scenes with neutral whites skip this stronger treatment.
See the [birthday scan regression test](docs/benchmarks/README.md#birthday-scan).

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
`uv run spruce image.jpg --model scunet --preview 640` first.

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

The 0–100 `confidence_score` is a decision heuristic, not a probability of
quality. It combines preview agreement with the full render and separation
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
spruce metrics history
spruce metrics summary --run 2
spruce metrics bottlenecks --run 2
spruce metrics compare 1 2
spruce metrics export --run 2 --format csv > metrics.csv
spruce report --run 2 --compare 1 -o comparison.md
spruce collection ./photos --no-metrics --log-level off
```

Use `PHOTOSPRUCE_METRICS=0` and `PHOTOSPRUCE_LOG_LEVEL=off` to disable both
across runs. Logging levels are off, error, warning, info and debug. Info logs
run boundaries, warnings and failures. Debug adds decisions. Each file rotates
at 1 MiB with three backups. To erase history, the local image key and event
logs, stop workers and run `spruce metrics clear --yes`. The separate destination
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
RSS in MiB in that order. Stage RSS is a snapshot, not incremental memory use.
Run CPU totals cover per-photo processing and can exclude database and startup
work. A failed storage operation disables the affected recorder for that run.
Interrupted or force-quit runs may be incomplete. Use fresh destinations for
benchmarks since resumed jobs skip previously completed files.

## Optional SeedVR2 support

On Apple Silicon, installing MLX-Gen enables Hybrid, all four comparison
models and the SeedVR2 3B 4-bit default at 35% strength with seed 42.
Allow several GB for the model download. To return to the base install,
run `uv sync --locked` and restart the viewer.

```sh
uv sync --locked --extra seedvr2
uv run mlxgen download --model AbstractFramework/seedvr2-3b-4bit
```

For an offline first run without weights, use `--preset natural`. The five
conventional presets use NumPy, Pillow and OpenCV and work without MLX.

To compare three strengths with one Hybrid model pass, run the following command.

```sh
uv run spruce image.jpg --preset hybrid --strength 0.35 --strengths 0.15 0.35 0.6 --low-ram
```

## Compare four models

After enabling SeedVR2, download the additional SeedVR2 weights once. These two
downloads together take about 10 GB. SCUNet retrieves its 69 MiB checkpoint
on first use and verifies its SHA-256 digest before loading.

```sh
uv run mlxgen download --model AbstractFramework/seedvr2-3b-8bit
uv run mlxgen download --model AbstractFramework/seedvr2-7b-4bit
uv run spruce image.jpg --compare-models --preview 960 --strength 1 --low-ram --stats
```

| `--model` | What to inspect |
| --- | --- |
| `seedvr2-3b-4bit` | Current default, also called `seedvr2`. Use as the baseline. |
| `seedvr2-3b-8bit` | Same model with higher weight precision. Check fine textures. |
| `seedvr2-7b-4bit` | Larger restoration network. Check edges, lettering and facial details. |
| `scunet` | Real-photo PSNR denoiser. Check grain and whether subtle textures survive. |

All four models receive the same oriented pixels, resolution and final blend.
Strength 1 makes the differences easiest to spot. Omit it for the standard
35% blend. The command writes `image_preview_models_comparison.png` with the
original, four results, elapsed times and aligned 1:1 centre crops. It also
saves four individual PNGs such as `image_preview_scunet_enhanced.png`.
Use `--output-dir` to compare another setting without filename conflicts.
`--output` names the sheet and its stem determines the individual names.
For full resolution omit `--preview`. Start small on a 16 GB Mac.

Models run sequentially in separate processes. Times include startup, model
loading and processing. If one fails, its column is marked unavailable, other
results are kept, and the CLI returns a nonzero exit code. Use `--compare`
or `--strengths` separately for single-model blend comparisons.

To apply your choice to a single image or directory, use commands like these.

```sh
uv run spruce image.jpg --model seedvr2-3b-8bit --strength 0.5 --output restored.png
uv run spruce ./photos --batch --model scunet --strength 1 --output-dir ./denoised
```

[SCUNet](https://github.com/cszn/SCUNet) uses the authors' real-colour PSNR
weights in `~/.cache/photospruce/` with Spandrel and PyTorch. It uses Metal
when available or CPU otherwise. PhotoSpruce also reuses weights from the
previous `~/.cache/photo-enhancer/` directory. Large images are processed in overlapping
tiles with 64 pixels of context. SeedVR2 uses the [MLX-Gen packages](https://github.com/lpalbou/mlx-gen/blob/main/docs/upscaling.md).

## Local viewer and API

```sh
uv run spruce web
```

You can also use `make api`. The original `enhance` and `enhance-web` commands remain available.

Open [the local viewer](http://127.0.0.1:8000) on the same computer. Choose a photo,
preset and strength, select **Enhance photo**, then drag the divider to compare.
With the optional models installed, choose **Compare all 4**, then **Compare models**. Pick any two results
with the left and right menus, or select Original on the left. Switch pairs
without rerunning inference. Download the right-hand image or the full sheet.
The viewer starts at a 1280 px preview. Select full resolution and run again
for a full-size PNG. Use Control-C in the terminal to stop the service.

The service binds to loopback and processes one job at a time. It accepts
up to 32 MiB and 24 million pixels per input, with four waiting jobs and 16
total jobs. Temporary uploads and results are removed about ten minutes after
completion or on normal shutdown. Keep this unauthenticated service local.

```sh
curl -H 'Content-Type: application/octet-stream' --data-binary @image.jpg \
  'http://127.0.0.1:8000/jobs?extension=jpg&preset=natural&strength=0.35&preview=1280'
```

Poll `GET /jobs/{id}` using the returned ID. Once the status is `done`, read
`GET /jobs/{id}/before` and `GET /jobs/{id}/after` for the oriented PNGs. The
other states are `queued`, `processing` and `failed`. A failed job has an
`error` field.

Add `compare_models=true` to the upload query for a model comparison.
Progress includes the active model. Completed jobs return `models`, `seconds`
and per-model `errors`. Request `/jobs/{id}/sheet` or `/jobs/{id}/{model}`
using a returned model key. The original is still available at `/before`.

## Files and privacy

The CLI defaults to the source format for JPEG and PNG, and JPEG for HEIC
and HEIF. Choose PNG to retain transparency. The pipeline processes 8-bit
RGB, normalises EXIF orientation and copies readable EXIF and eligible RGB
ICC profiles. It does not preserve all XMP, IPTC, HDR or multi-image data.
EXIF can include GPS coordinates. Check metadata before sharing.

Processing is local. Model downloads need the internet. Files saved in iCloud
Drive may sync through macOS. Git ignores the `photos/` directory and supported
photo formats except for the app artwork and approved benchmark fixtures.
Review `git status` before committing.

## Development

`python -m photospruce`, `spruce` and `enhance` all call `photospruce.main`.
From Python, pass a list of arguments without the command name, for example
`photospruce.main(["collection", "./photos", "--dry-run"])`. The return value
is the command's exit code.

`photospruce.enhancement.enhance_image` accepts an oriented Pillow image and
returns RGB pixels. `enhance_file` handles orientation, alpha, metadata and
file creation. Both use the same model and strength defaults as the CLI.

### Building the DMG

`make mac` compiles the SwiftUI window and embeds uv's relocatable Python
3.12 runtime with the image dependencies pinned in `uv.lock`. It signs the app
locally, checks the faded ramp and birthday scan with AI 2× through the bundled
interpreter, then creates and verifies `dist/PhotoSpruce.dmg`. The test photos
stay outside the app. The build uses temporary staging and leaves
the Python development environment alone. `make clean` deletes the DMG.

### Finding the code

| Task | Start here |
| --- | --- |
| Add a Lab method, evaluator or comparison | `photospruce/lab/`, [Lab guide](docs/lab.md) |
| Change shared viewer controls and zoom | `apple/Shared/` |
| Run or change the iPhone and iPad app | `ios/PhotoSpruce.xcodeproj`, `ios/Sources/`, `photospruce/presentation/mobile.py` |
| Change automatic decisions shared by Mac and Lab | `photospruce/orchestration/automatic.py`, `photospruce/eval/quality.py` |
| Build the Mac app or change its interface | `macos/build.py`, `macos/Sources/` |
| Connect the Mac app to the Python engine | `presentation/desktop.py` |
| Route commands and parse photo or collection options | `main.py`, `cli.py` |
| Choose a preset, combine filters with AI, or render a collection candidate | `methods.py` |
| Read, restore, compare and save images | `image/` |
| Detect and correct colour casts | `color/` |
| Load restoration models and run inference | `ai/` |
| Serve the local viewer and build offline review galleries | `presentation/` |
| Edit the viewer, review template or logo | `static/` |
| Detect faces, restore facial detail, score compatibility and build masks | `faces/` |
| Measure changes, rank candidates and flag edits for review | `eval/` |
| Process batches, resume collections and run viewer jobs | `orchestration/` |
| Configure defaults, paths, formats and model names | `config.py`, `constants.py` |
| Trace events, measurements and local run history | `logging.py`, `metrics.py`, `db.py`, `history.py` |

The collection queue in `orchestration/queue.py` belongs to one destination.
The optional run history in `db.py` spans collections.

Tests mirror the package tree. For example, run
`uv run python -m unittest tests.eval.test_quality` to check Quality mode.
Shared synthetic inputs and model substitutes live in `tests/support.py`.

`make check` runs offline unit tests, Ruff linting and formatting checks.
`make format` applies fixes. `make clean` removes build and test caches.
The suite includes synthetic inputs, a public scan and mocked inference. For a real model
check, use a small preview with `--stats --compare`. Review real scans,
portraits and well-exposed originals separately before changing defaults.

## Dependency security

- The optional SeedVR2 extra requires MLX-Gen 0.41.1, whose Hugging Face Hub
  constraint prevents upgrading Transformers to 5.25.0. Avoid running
  [Transformers serve](https://github.com/advisories/GHSA-p9cj-vqc4-6qf6)
  in this environment. PhotoSpruce runs only the MLX-Gen upscale command.
- [Pillow ImageMath](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
  has an outstanding advisory affecting 13.0.0. PhotoSpruce avoids ImageMath
  and restricts user uploads to JPEG, PNG and HEIF decoders.

## License

PhotoSpruce's source code and documentation are available under the
[MIT License](LICENSE). The PhotoSpruce name and logo are reserved and
excluded from this grant. Third-party packages and separately downloaded
model weights remain subject to their respective licenses.
