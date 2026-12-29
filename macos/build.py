"""Build an offline, ad-hoc signed Apple Silicon app and drag-to-install DMG."""

import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
UV = os.environ.get("UV_BIN", "uv")
LIB = Path("lib/python3.12")
PYTHON = Path("bin/python3.12")


def run(*args: str | Path) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def runtime(target: Path, work: Path) -> None:
    """Embed relocatable uv CPython with just the dependencies of local Quality mode."""
    base = Path(sys.base_prefix)
    for file in (PYTHON, Path("lib/libpython3.12.dylib")):
        (target / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(base / file, target / file)
    shutil.copytree(
        base / LIB,
        target / LIB,
        copy_function=shutil.copy,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "site-packages",
            "ensurepip",
            "idlelib",
            "tkinter",
            "_tkinter*",
            "turtledemo",
            "test",
            "tests",
        ),
    )
    site = target / LIB / "site-packages"
    requirements = work / "requirements.txt"
    run(
        UV,
        "export",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--prune",
        "torch",
        "--prune",
        "spandrel",
        "--prune",
        "fastapi",
        "--prune",
        "uvicorn",
        "--prune",
        "filelock",
        "--no-header",
        "--no-annotate",
        "--quiet",
        "-o",
        requirements,
    )
    run(
        UV,
        "pip",
        "install",
        "--target",
        site,
        "--python",
        sys.executable,
        "--link-mode",
        "copy",
        "--only-binary",
        ":all:",
        "--require-hashes",
        "-r",
        requirements,
    )
    shutil.rmtree(site / "bin", ignore_errors=True)
    for tests in (site / "numpy").rglob("tests"):
        if tests.is_dir():
            shutil.rmtree(tests)
    for path in (site / "cv2/data").glob("*.xml"):
        if path.name != "haarcascade_frontalface_default.xml":
            path.unlink()
    bundle_engine(site)
    run(
        "xcrun",
        "clang",
        "-O2",
        "-fobjc-arc",
        "-dynamiclib",
        "-framework",
        "Foundation",
        "-framework",
        "Metal",
        ROOT / "photospruce/image/metal.m",
        "-o",
        site / "photospruce/image/spruce.dylib",
    )


# Explicit runtime boundary. New experiments, history, servers and CLI commands
# must not silently become part of the distributed application.
ENGINE_FILES = (
    *(ROOT / "apple/engine.txt").read_text().splitlines(),
    "orchestration/files.py",
    "orchestration/output.py",
    "presentation/desktop.py",
)


def bundle_engine(site: Path) -> None:
    package = site / "photospruce"
    package.mkdir()
    # The source package initializer imports the CLI.
    (package / "__init__.py").touch()
    for file in ENGINE_FILES:
        dest = package / file
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "photospruce" / file, dest)


def icon(resources: Path, work: Path) -> None:
    images = work / "PhotoSpruce.iconset"
    images.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            dim = str(size * scale)
            suffix = "@2x" if scale == 2 else ""
            name = images / f"icon_{size}x{size}{suffix}.png"
            run(
                "sips",
                "-s",
                "format",
                "png",
                "-z",
                dim,
                dim,
                "branding/photospruce.png",
                "--out",
                name,
            )
    run("iconutil", "-c", "icns", images, "-o", resources / "PhotoSpruce.icns")


def smoke_test(resources: Path, work: Path) -> None:
    """Exercise the packaged engine away from the checkout before building the disk image."""
    sample = work / "Sample Photos"
    sample.mkdir()
    shutil.copyfile(ROOT / "docs/benchmarks/fixtures/faded-before.png", sample / "Test.png")
    shutil.copyfile(ROOT / "docs/benchmarks/fixtures/birthday-cast.jpg", sample / "Birthday.jpg")
    events = subprocess.check_output(
        [
            resources / "runtime" / PYTHON,
            "-I",
            "-B",
            "-u",
            "-m",
            "photospruce.presentation.desktop",
            sample,
            "--output-parent",
            work,
            "--upscale",
        ],
        cwd=work,
        text=True,
    )
    listing, *results = map(json.loads, events.splitlines())
    if len(results) != 2 or len(listing["photos"]) != 2:
        raise RuntimeError("Bundled engine did not process both test photos")
    for result in results:
        if (
            result.get("upscale_backend") in (None, "bicubic")
            or not result.get("result")
            or not Path(result["result"]).is_file()
            or result["unchanged"]
        ):
            raise RuntimeError(f"Bundled photo enhancement failed: {result}")
        if Path(listing["photos"][result["index"]]).name == "Birthday.jpg":
            if (result.get("face_compatibility") or 0) < 0.92:
                raise RuntimeError(f"Failed birthday scan face check: {result}")


def build(work: Path) -> None:
    stage = work / "installer"
    app = stage / "PhotoSpruce.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    resources.mkdir(parents=True)
    (contents / "MacOS").mkdir()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    info = dict(
        CFBundleIdentifier="com.stephencrampton.PhotoSpruce",
        CFBundleName="PhotoSpruce",
        CFBundleExecutable="PhotoSpruce",
        CFBundleIconFile="PhotoSpruce.icns",
        CFBundlePackageType="APPL",
        CFBundleShortVersionString=version,
        CFBundleVersion=version,
        LSMinimumSystemVersion="14.0",
        NSHighResolutionCapable=True,
    )
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    shutil.copyfile(ROOT / "LICENSE", resources / "LICENSE")
    run(
        "xcrun",
        "swiftc",
        "-O",
        "-parse-as-library",
        "-target",
        "arm64-apple-macosx14.0",
        "-o",
        contents / "MacOS/PhotoSpruce",
        *sorted((ROOT / "apple/Shared").glob("*.swift")),
        *sorted((ROOT / "macos/Sources").glob("*.swift")),
    )
    runtime(resources / "runtime", work)
    icon(resources, work)
    run("xattr", "-cr", app)
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    run("codesign", "--verify", "--strict", "--deep", app)
    smoke_test(resources, work)
    (stage / "Applications").symlink_to("/Applications")
    dmg = work / "PhotoSpruce.dmg"
    run(
        "hdiutil",
        "create",
        "-volname",
        "PhotoSpruce",
        "-srcfolder",
        stage,
        "-format",
        "UDZO",
        "-fs",
        "HFS+",
        dmg,
    )
    run("hdiutil", "verify", dmg)
    DIST.mkdir(exist_ok=True)
    shutil.copyfile(dmg, DIST / dmg.name)
    print(f"Open {DIST / dmg.name} and drag PhotoSpruce to Applications.")


if __name__ == "__main__":
    if sys.platform != "darwin" or platform.machine() != "arm64" or sys.version_info[:2] != (3, 12):
        sys.exit("Use make mac on an Apple Silicon Mac with uv and Xcode command line tools.")
    with tempfile.TemporaryDirectory(prefix="photospruce-") as directory:
        build(Path(directory))
