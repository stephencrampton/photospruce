# PhotoSpruce

**Enhance photos on your own device.** PhotoSpruce corrects colour casts, opens up
shadows and reduces grain. It checks each edit before saving a copy.
It never uploads your photos or overwrites the originals.

The Mac, iPhone, iPad and Python apps share one enhancement engine.
[PhotoSpruce Lab](docs/lab.md) lets you try new treatments and measure what changed.

| Park bench · original | PhotoSpruce · default settings |
| :---: | :---: |
| ![Two smiling men in suits on a green park bench, one waving](docs/benchmarks/fixtures/ParkBench.jpeg) | ![The same photo with deeper greens, darker suits and clearer facial detail](docs/benchmarks/fixtures/ParkBench-after.jpeg) |

Compare the grain in the jackets and the frames of the glasses.
[See how Conservative and Aggressive compare](docs/benchmarks/README.md#park-bench).

## Try it from the command line

On GitHub, choose **Code → Download ZIP** and unzip it, or clone the repo.
Open a terminal in the folder containing `Makefile`.
The first run downloads Python and dependencies. After setup, automatic enhancement works offline.

**macOS or Linux** · With Make and curl installed, one command handles setup and runs the sample.

```sh
make demo
```

**Windows PowerShell** · Install [uv](https://docs.astral.sh/uv/getting-started/installation/#winget)
with `winget install --id=astral-sh.uv -e`, reopen PowerShell in this folder, then run

```powershell
uv run spruce auto docs/benchmarks/fixtures/ParkBench.jpeg
```

Open `docs/benchmarks/fixtures/ParkBench_enhanced.jpeg` to see the full result.
PhotoSpruce saves the copy and flags `strong local contrast` for review.
Zoom in on the faces and the raised hand to decide if you like the contrast.

**Try your own JPEG, PNG, HEIC or HEIF files.** Replace the example paths below.

| Task | macOS or Linux | Any platform with uv |
| --- | --- | --- |
| One photo | `make auto INPUT="scan.jpg"` | `uv run spruce auto "scan.jpg"` |
| Batch, including subfolders | `make auto INPUT="Family Photos"` | `uv run spruce auto "Family Photos"` |

Look beside the input for `scan_enhanced.jpg` or `Family Photos - Enhanced`.
Repeating a run adds a number. For gentler edits or double-size copies,
see [command-line options](docs/cli/README.md).

## Run on your iPhone or iPad

On a Mac with Xcode signing set up, connect and unlock your device (iOS or iPadOS 17+).

```sh
make ios-run
```

This builds, signs, installs and opens PhotoSpruce. Tap **Choose Photo → Enhance Photo → Save a Copy**.
For a batch, tap **Choose Album** and use **Adaptive**. Turn on **Guide with samples**
to adjust lighting on a few examples before processing the selection.
[Presets and lighting](docs/apple/README.md#choose-a-preset-and-adjust-lighting-on-iphone-or-ipad)

For an unsigned build only, run `make ios`. [First time using Xcode?](docs/apple/README.md)

## Build the Mac app

On Apple Silicon with macOS 14+ and [Xcode Command Line Tools](docs/apple/README.md#mac-app), run

```sh
make mac
open dist/PhotoSpruce.dmg
```

Drag **PhotoSpruce** to **Applications**, open it and choose **Open Photo** or **Open Folder**.
Click **Enhance Photo** or **Enhance Folder** and drag the divider to compare.
The DMG includes Python and is signed for local use.

[Apple setup and albums](docs/apple/README.md) · [CLI reference](docs/cli/README.md) ·
[Development and tests](docs/development/README.md) · [Lab](docs/lab.md) ·
[Benchmarks](docs/README.md) · [License](LICENSE)
