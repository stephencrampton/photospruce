"""Compare automatic shoot reuse and independent ranking on identical input files."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image


def generate(folder):
    folder.mkdir()
    x = np.tile(np.linspace(0, 255, 768), (512, 1))
    for i in range(24):
        # Small shifts within one exposure, then a lighting change under identical EXIF.
        pixels = np.roll(x, i * 2, axis=1) * (0.35 if i != 12 else 1)
        photo = Image.fromarray(pixels.astype("uint8")).convert("RGB")
        exif = photo.getexif()
        exif[271], exif[272] = "Example", "Test camera"
        exif[34665] = {36867: f"2023:06:01 12:15:{i:02d}"}
        photo.save(folder / f"{i:02d}.png", exif=exif)


def run(source, out, options):
    cmd = [
        sys.executable,
        "-m",
        "photospruce.cli",
        "collection",
        str(source),
        "--mode",
        "fast",
        "-o",
        str(out),
        *options,
    ]
    data = subprocess.check_output(cmd, text=True)
    rows = [json.loads(line) for line in data.splitlines()]
    photos = [row for row in rows if "path" in row]
    summary = rows[-1]
    summary["trials"] = sum(len(p["scores"]) - 1 for p in photos)
    summary["preview_s"] = round(sum(p["preview_s"] for p in photos), 3)
    print(out.name, json.dumps(summary), flush=True)
    return {p["path"]: p["method"] for p in photos}


def benchmark(root):
    source = root / "source"
    generate(source)
    independent = run(source, root / "independent", ["--independent"])
    grouped = run(source, root / "grouped", [])
    if len(grouped) != 24 or grouped != independent or grouped["12.png"] != "original":
        raise RuntimeError("Shoot grouping changed a decision or missed the lighting change")
    for name in grouped:
        if (root / "independent" / name).read_bytes() != (root / "grouped" / name).read_bytes():
            raise RuntimeError(f"Output differs for {name}")
    print("All 24 decisions and output files match.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        benchmark(Path(folder))
