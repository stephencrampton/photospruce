# Develop PhotoSpruce

[Quick start](../../README.md) · [Apple setup](../apple/README.md) · [Lab examples](../lab.md#add-a-method-and-an-evaluator)

## Run the checks

From the repository root on macOS or Linux, run

```sh
make install
make check
uv run spruce lab docs/benchmarks/fixtures/ParkBench.jpeg --preset restore
```

On Windows with [uv](https://docs.astral.sh/uv/getting-started/installation/),
run these in PowerShell. The last command above also works on Windows.

```powershell
uv sync --locked
uv run python -m unittest tests.presentation.test_auto tests.presentation.test_desktop tests.presentation.test_mobile
uv run ruff check .
uv run ruff format --check .
```

The [portable CLI workflow](../../.github/workflows/portable.yml) runs the sample
and processing tests on Linux and Windows. On any platform, use
`PHOTOSPRUCE_CPU=1` to exercise the CPU implementation.

## Add a treatment or a quality check

1. Start with the [runnable Lab example](../lab.md#add-a-method-and-an-evaluator).
   Wrap an image transformation in `Method` or a scoring function in `Metric`.
   Compare it against the original and the automatic correction with `compare()`.
2. Add tests in [tests/lab](../../tests/lab/) covering the defect, a clean input
   and an edit that should be rejected. Run `uv run python -m unittest tests.lab.test_orchestration`
   and `make check`. Use public fixtures or synthetic photos.
3. To ship a change in the apps, update the shared policy in
   [automatic.py](../../photospruce/orchestration/automatic.py) or the acceptance
   checks in [quality.py](../../photospruce/eval/quality.py). Add new engine files
   to [apple/engine.txt](../../apple/engine.txt). Lab experiments stay separate
   until you explicitly integrate them.
4. Verify both apps with the checks below. Inspect representative scans and
   portraits alongside the [benchmarks](../README.md).

## Apple checks

| Command | What it checks |
| --- | --- |
| `make ios` | Unsigned Release build for iPhone and iPad |
| `make test-mobile` | Swift and embedded Python on iPhone and iPad simulators against the Mac file processing code |
| `make test-album` | Import and selective save in a disposable simulator |
| `make mac` | Mac build, signature, bundled engine and DMG |
| `make ios-archive` | Signed archive for the [release process](../release.md) |

Install an iOS simulator runtime with iPhone and iPad simulators in Xcode.
The tests use a dedicated bundle ID and public fixtures. Album tests create
and delete their own simulator. The parity test compares Conservative, Aggressive,
Adaptive, scene labels, keep decisions, review reasons, saved pixels, metadata, transparency and 2×
output. HEIF decoding allows a small pixel tolerance. These tests measure
the results of processing, independent of device speed.

## How the mobile build works

The [shared file list](../../apple/engine.txt) selects the same engine and YuNet face
detector for both Apple apps. The [iOS build phase](../../ios/embed.py) packages
[embedded CPython](https://docs.python.org/3.13/using/ios.html) from
[BeeWare](https://github.com/beeware/Python-Apple-support) and
[iOS wheels](https://flet.dev/docs/reference/binary-packages-android-ios/)
for Pillow, NumPy and OpenCV. It checks each download against
[pinned SHA-256 hashes](../../ios/dependencies.json) and caches archives under
`build/mobile-deps/`. Only the build Mac downloads code. Xcode's user script
sandbox is disabled for this target because packaging creates nested framework
files. The installed app runs in the standard iOS sandbox.

## Shared photo analysis

[Scene analysis](../../photospruce/orchestration/scene.py) uses YuNet face boxes
from the normal quality analysis and OpenCV’s built-in person detector when
there are no faces. It measures brightness, tonal range and fine texture.
The shared Python engine resolves the chosen preset and user offsets before
rendering and validating an edit. Swift supplies the selected preset, lighting
offsets, file paths and enlargement option. It handles Photos permissions,
thumbnail presentation and ImageIO decoding for formats such as HEIC.

Use `describe(image)` for a scene label without rendering. For an oriented
Pillow image, `app_edit(image, "adaptive")` returns the pixels and a report.
Inspect `report["scene"]`, `report["quality"]["correction"]` and
`report["quality"]["plan"]["lighting"]` to see which settings the engine chose.

## Python entry points

`python -m photospruce`, `spruce` and `enhance` all call `photospruce.main`.
From Python, pass a list of arguments without the command name, for example
`photospruce.main(["collection", "./photos", "--dry-run"])`. The return value
is the command's exit code.

`photospruce.enhancement.enhance_image` accepts an oriented Pillow image and
returns RGB pixels. `enhance_file` handles orientation, alpha, metadata and
file creation. Both use the same model and strength defaults as the CLI.

## Building the DMG

`make mac` compiles the SwiftUI window and embeds uv's relocatable Python
3.12 runtime with the image dependencies pinned in `uv.lock`. It signs the app
locally, checks the faded ramp and park bench photo with AI 2× through the bundled
interpreter, then creates and verifies `dist/PhotoSpruce.dmg`. The test photos
stay outside the app. The build uses temporary staging and leaves
the Python development environment alone. `make clean` deletes the DMG.

## Finding the code

| Task | Start here |
| --- | --- |
| Add a Lab method, evaluator or comparison | `photospruce/lab/`, [Lab guide](../lab.md) |
| Change shared viewer controls and zoom | `apple/Shared/` |
| Run or change the iPhone and iPad app | `ios/PhotoSpruce.xcodeproj`, `ios/Sources/`, `photospruce/presentation/mobile.py` |
| Change automatic decisions shared by the apps and Lab | `photospruce/orchestration/automatic.py`, `photospruce/eval/quality.py` |
| Build the Mac app or change its interface | `macos/build.py`, `macos/Sources/` |
| Connect the Mac app to the Python engine | `presentation/desktop.py` |
| Route commands and parse options | `main.py`, `presentation/auto.py`, `cli.py` |
| Choose a preset, combine filters with AI, or render a collection candidate | `methods.py` |
| Read, restore, compare and save images | `image/` |
| Detect and correct colour casts | `color/` |
| Load restoration models and run inference | `ai/` |
| Build offline review galleries | `presentation/` |
| Edit the review template or logo | `static/` |
| Detect faces, restore facial detail, score compatibility and build masks | `faces/` |
| Measure changes, rank candidates and flag edits for review | `eval/` |
| Process batches and resume collections | `orchestration/` |
| Configure defaults, paths, formats and model names | `config.py`, `constants.py` |
| Trace events, measurements and local run history | `logging.py`, `metrics.py`, `db.py`, `history.py` |

The collection queue in `orchestration/queue.py` belongs to one destination.
The optional run history in `db.py` spans collections.

Tests mirror the package tree. For example, run
`uv run python -m unittest tests.eval.test_quality` to check Quality mode.
Shared synthetic inputs and model substitutes live in `tests/support.py`.

`make check` runs offline unit tests, Ruff linting and formatting checks.
`make format` applies fixes. `make clean` deletes build outputs, archives, the DMG and test caches.
The suite includes synthetic inputs, the colour regression scan and mocked inference. For a real model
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
[MIT License](../../LICENSE). The PhotoSpruce name and logo are reserved and
excluded from this grant. Third-party packages and separately downloaded
model weights remain subject to their respective licenses.
