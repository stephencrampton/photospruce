"""Run the real Swift -> CPython pipeline in iOS Simulator and compare Mac outputs."""

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from photospruce.image.photos import load_photo
from photospruce.presentation.desktop import add_arguments, events
from tests.support import bright_face, gradient, ramp

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "build/sim/Build/Products/Debug-iphonesimulator/PhotoSpruce.app"
BUNDLE = "com.stephencrampton.PhotoSpruce.parity"


def simctl(*args):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True).strip()


def fixtures(folder):
    metadata = Image.Exif()
    metadata[271] = "PhotoSpruce Test"
    metadata[272] = "Test Camera"
    metadata[34665] = {
        36867: "2004:05:06 07:08:09",
        36881: "+00:00",
        33434: IFDRational(1, 60),
        34855: 200,
        42036: "Test Lens",
    }
    metadata[34853] = {
        1: "N",
        2: tuple(map(IFDRational, (50, 12, 30))),
        3: "W",
        4: tuple(map(IFDRational, (2, 10, 5))),
    }
    for name in ("dark", "noisy", "faded"):
        shutil.copyfile(
            ROOT / f"docs/benchmarks/fixtures/{name}-before.png", folder / f"{name}.png"
        )
    ramp().save(folder / "clean.png")
    bright_face().save(folder / "face.png", exif=metadata)
    cast = gradient(offsets=(28, -12, 34))
    cast.save(folder / "cast.png")
    cast.putalpha(155)
    cast.save(folder / "alpha.png")
    ramp(0.45, 72).save(folder / "scan.heic", format="HEIF", exif=metadata)
    metadata[274] = 6
    ramp(0.45, 72).save(folder / "rotated.jpg", exif=metadata)


def verify_metadata(image):
    exif = image.getexif()
    camera = exif.get_ifd(34665)
    gps = exif.get_ifd(34853)
    if (
        exif.get(271) != "PhotoSpruce Test"
        or exif.get(272) != "Test Camera"
        or exif.get(274) != 1
        or camera.get(36867) != "2004:05:06 07:08:09"
        or camera.get(36881) != "+00:00"
        or camera.get(34855) != 200
        or camera.get(42036) != "Test Lens"
        or abs(float(camera.get(33434, 0)) - 1 / 60) > 0.00001
        or (camera.get(40962), camera.get(40963)) != image.size
        or gps.get(1) != "N"
        or gps.get(3) != "W"
        or gps.get(2) != (50, 12, 30)
        or gps.get(4) != (2, 10, 5)
    ):
        raise AssertionError((getattr(image, "filename", "Mac export"), exif, camera, gps))


def mac_export(source, folder, *options):
    """Run the Mac app bridge, including its decoder, settings and file publisher."""
    parser = argparse.ArgumentParser()
    add_arguments(parser)
    args = parser.parse_args([str(source), "--output-parent", str(folder), *options])
    _, event = events(args)
    if "error" in event:
        raise AssertionError(event)
    return event, load_photo(Path(event["result"]))


def pixel_difference(actual, target, name):
    if actual.size != target.size:
        raise AssertionError((actual.size, target.size))
    if name == "alpha.png":
        for image in (actual, target):
            if image.getchannel("A").getextrema() != (155, 155):
                raise AssertionError("Lost alpha")
    return np.abs(np.asarray(actual.convert("RGB"), dtype=int) - np.asarray(target.convert("RGB")))


def verify(source, folder):
    if (folder / "original").read_bytes() != source.read_bytes():
        raise AssertionError("Source was modified")
    if source.name in ("alpha.png", "face.png"):
        print("AI 2× simulator backend", (folder / "backend").read_text())
        report, target = mac_export(source, folder, "--upscale")
        if source.name == "face.png":
            score = float((folder / "compatibility").read_text())
            if score < 0.85 or abs(score - report["face_compatibility"]) > 0.002:
                raise AssertionError("Face check mismatch")
            print("AI 2× face compatibility", score)
        with Image.open(folder / "2x.png") as result:
            if source.name == "face.png":
                verify_metadata(result)
                verify_metadata(target)
            delta = pixel_difference(result, target, source.name)
            if delta.mean() > 0.1:
                raise AssertionError("AI 2× pixel mismatch")
    for level in ("conservative", "aggressive", "adaptive"):
        result = json.loads((folder / f"{level}.json").read_text())
        report, target = mac_export(source, folder, "--correction", level)
        if result["scene"] != [report["scene"] or ""]:
            raise AssertionError((source.name, level, result["scene"], report["scene"]))
        unchanged = report["unchanged"]
        if result["review"] != report["review"] or unchanged != (
            result["decision"] == ["original"]
        ):
            raise AssertionError((source.name, level, result, report))
        output = folder / f"{level}.output"
        if unchanged:
            if output.exists():
                raise AssertionError("Unchanged image was saved")
            if Path(report["result"]).read_bytes() != source.read_bytes():
                raise AssertionError("Mac changed a retained original")
            print(source.name, level, "original kept")
            continue
        with Image.open(output) as actual:
            if source.name in ("face.png", "rotated.jpg", "scan.heic"):
                verify_metadata(actual)
                verify_metadata(target)
            if source.suffix in (".jpg", ".jpeg", ".heic"):
                if actual.format != "JPEG":
                    raise AssertionError("Expected a JPEG export")
            delta = pixel_difference(actual, target, source.name)
            print(source.name, level, f"max {delta.max()}, mean {delta.mean():.5f}")
            # Apple's HEIF decoder can differ from libheif. Do not let a codec
            # tolerance conceal different decisions or wrong dimensions.
            if delta.mean() > (2 if source.suffix == ".heic" else 0.1):
                raise AssertionError("Pixel mismatch")


def exercise(device):
    udid = device["udid"]
    print("Testing", device["name"], flush=True)
    boot = device["state"] == "Shutdown"
    if boot:
        simctl("boot", udid)
    try:
        simctl("bootstatus", udid, "-b")
        simctl("install", udid, APP)
        root = Path(simctl("get_app_container", udid, BUNDLE, "data")) / "Documents/Smoke"
        root.mkdir(parents=True, exist_ok=True)
        # Only remove the last fixture run in this dedicated test app.
        cases = root / "cases"
        if cases.exists():
            shutil.rmtree(cases)
        cases.mkdir()
        status = cases / "status"
        fixtures(cases)
        portrait = ROOT / "docs/benchmarks/fixtures/ParkBench.jpeg"
        shutil.copyfile(portrait, cases / portrait.name)
        sources = sorted(cases.iterdir())
        for source in sources:
            folder = cases / source.stem
            folder.mkdir()
            shutil.copyfile(source, folder / "original")
        simctl("launch", "--terminate-running-process", udid, BUNDLE)
        deadline = time.monotonic() + 150
        while not status.exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        if not status.exists():
            raise TimeoutError("Simulator did not finish processing the fixtures")
        if status.read_text() != "passed":
            raise RuntimeError(status.read_text())
        for source in sources:
            verify(source, cases / source.stem)
    finally:
        if boot:
            simctl("shutdown", udid)


if __name__ == "__main__":
    devices = json.loads(simctl("list", "devices", "available", "-j"))["devices"]
    for family in ("iPhone", "iPad"):
        matches = [
            d
            for runtime, entries in devices.items()
            if ".iOS-" in runtime
            for d in entries
            if d["name"].startswith(family)
        ]
        if not matches:
            raise SystemExit(
                f"Install an iOS Simulator runtime with a simulated {family} in Xcode."
            )
        exercise(next((d for d in matches if d["state"] == "Booted"), matches[-1]))
