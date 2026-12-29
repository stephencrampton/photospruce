"""Xcode build phase. Use the system Python on the build Mac, never on the phone."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

IOS = Path(__file__).resolve().parent
ROOT = IOS.parent
VERSION = "python3.13"

# These native modules ship in the upstream development distributions. hashlib
# can still use CPython's built-in hash implementations without OpenSSL.
EXCLUDE = (
    "_test*",
    "_ctypes_test",
    "_xxtestfuzz",
    "xxlimited*",
    "xxsubtype",
    "_ssl",
    "_hashlib",
    "_sqlite3",
    "_dbm",
    "PIL._imagingtk",
)


def write_privacy(framework: Path) -> None:
    """Keep declarations with the native code that imports each API."""
    files = ("FileTimestamp", "C617.1")  # app-private resources and temporary photos
    time = ("SystemBootTime", "35F9.1")  # elapsed processing time
    disk = ("DiskSpace", "E174.1")  # room for the next edit
    reasons = {
        "Python": [files, time, disk],
        "cv2.cv2": [files, time],
        "PIL._imaging": [files],
    }.get(framework.stem)
    if not reasons:
        return
    path = framework / "PrivacyInfo.xcprivacy"
    if path.exists():
        raise ValueError(f"Review upstream privacy declarations before replacing {path}")
    manifest = {
        "NSPrivacyTracking": False,
        "NSPrivacyCollectedDataTypes": [],
        "NSPrivacyAccessedAPITypes": [
            {
                "NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategory" + category,
                "NSPrivacyAccessedAPITypeReasons": [reason],
            }
            for category, reason in reasons
        ],
    }
    path.write_bytes(plistlib.dumps(manifest))


def fetch(cache: Path, spec: str) -> Path:
    """Cache only pinned, verified archives. Concurrent builds may share downloads."""
    url, expected = spec.split("#sha256=")
    cache.mkdir(exist_ok=True, parents=True)
    dest = cache / url.split("/")[-1]
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == expected:
        return dest
    with tempfile.TemporaryDirectory(dir=cache) as folder:
        temp = Path(folder) / dest.name
        subprocess.run(
            [
                "/usr/bin/curl",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "2",
                "--proto",
                "=https",
                "-o",
                temp,
                url,
            ],
            check=True,
        )
        if hashlib.sha256(temp.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {dest.name}")
        temp.replace(dest)
    return dest


def prepare_library(binary: Path) -> None:
    """Give each native module its installed framework name before signing."""
    name = f"@rpath/{binary.name}.framework/{binary.name}"
    if binary.name != "cv2.cv2":
        subprocess.run(["/usr/bin/install_name_tool", "-id", name, binary], check=True)
        return

    # The pinned OpenCV wheel builds a standalone MH_BUNDLE with only system
    # dependencies. Reuse its unused CI-only LC_RPATH for LC_ID_DYLIB. This
    # leaves all segment offsets, code, bindings and data unchanged.
    with binary.open("r+b") as file:
        magic, _, _, kind, count, size, _, _ = struct.unpack("<8I", file.read(32))
        if magic != 0xFEEDFACF or kind != 8:
            raise ValueError("Review the new OpenCV wheel's Mach-O format")
        commands = file.read(size)
        offset = 0
        for _ in range(count):
            cmd, length = struct.unpack_from("<II", commands, offset)
            if cmd == 0x8000001C:  # LC_RPATH
                path = commands[offset + 12 : offset + length].rstrip(b"\0")
                header = struct.pack("<6I", 13, length, 24, 0, 0x10000, 0x10000)
                identity = header + name.encode() + b"\0"
                if not path.startswith(b"/Users/runner/") or len(identity) > length:
                    break
                file.seek(12)
                file.write(struct.pack("<I", 6))  # MH_DYLIB
                file.seek(32 + offset)
                file.write(identity.ljust(length, b"\0"))
                return
            offset += length
    raise ValueError("Unexpected OpenCV build path. Review the pinned wheel.")


def extensions(app: Path, base: Path, template: dict) -> None:
    """Convert native extensions into iOS frameworks for CPython's AppleFrameworkLoader."""
    for binary in list(base.rglob("*.so")):
        name = str(binary.relative_to(base)).split(".")[0].replace("/", ".")
        if any(Path(name).match(pattern) for pattern in EXCLUDE):
            binary.unlink()
            continue
        folder = app / "Frameworks" / (name + ".framework")
        folder.mkdir(parents=True)
        identifier = os.environ["PRODUCT_BUNDLE_IDENTIFIER"] + "." + name.replace("_", "-")
        info = dict(
            template,
            CFBundleIdentifier=identifier,
            CFBundleExecutable=name,
            CFBundlePackageType="FMWK",
        )
        (folder / "Info.plist").write_bytes(plistlib.dumps(info))
        binary.rename(folder / name)
        (folder / name).chmod(0o755)
        prepare_library(folder / name)
        marker = binary.with_suffix(".fwork")
        marker.write_text(str((folder / name).relative_to(app)) + "\n")
        (folder / (name + ".origin")).write_text(str(marker.relative_to(app)) + "\n")
        privacy = binary.parent / (name.split(".")[-1] + ".xcprivacy")
        if privacy.exists():
            privacy.rename(folder / "PrivacyInfo.xcprivacy")
        write_privacy(folder)


def omit_encrypted_zip_support(lib: Path) -> None:
    """Keep NumPy's unencrypted model loader without shipping the password reader."""
    module = lib / "zipfile/__init__.py"
    source = module.read_text(encoding="utf-8")
    # Bound this edit to the pinned CPython layout. Only the staged copy changes.
    start = source.index("# ZIP encryption uses")
    end = source.index("class LZMACompressor:", start)
    if "def _ZipDecrypter(pwd):" not in source[start:end]:
        raise ValueError("Review the updated Python zipfile module before packaging")
    stub = (
        "# PhotoSpruce modification: encrypted ZIP entries are unsupported.\n"
        "def _ZipDecrypter(pwd):\n"
        "    raise NotImplementedError('Encrypted ZIP files are not supported')\n\n\n"
    )
    module.write_text(source[:start] + stub + source[end:], encoding="utf-8")


def runtime(work: Path, cache: Path, platform: str, arch: str) -> None:
    deps = json.loads((IOS / "dependencies.json").read_text())
    wheels = deps[f"{arch}_{platform}"]
    archive = fetch(cache, deps["python"])
    subprocess.run(["/usr/bin/tar", "-xzf", archive, "-C", work], check=True)
    xc = work / "Python.xcframework"
    device = platform == "iphoneos"
    target = xc / ("ios-arm64" if device else "ios-arm64_x86_64-simulator")
    app = work / "payload"
    lib = app / "python/lib" / VERSION
    skip = shutil.ignore_patterns(
        "__pycache__",
        "test",
        "tests",
        "idlelib",
        "ensurepip",
        "tkinter",
        "turtledemo",
        "sqlite3",
        "dbm",
        "venv",
        "pydoc_data",
        "ssl.py",
    )
    shutil.copytree(xc / "lib" / VERSION, lib, ignore=skip)
    shutil.copytree(target / ("lib-" + arch) / VERSION, lib, dirs_exist_ok=True)
    omit_encrypted_zip_support(lib)
    site = lib / "site-packages"
    for spec in wheels.values():
        with zipfile.ZipFile(fetch(cache, spec)) as wheel:
            for file in wheel.namelist():
                # No training or development tools, unused Haar cascades or test extensions.
                if {"tests", "include", "__pycache__"}.intersection(Path(file).parts):
                    continue
                if file.endswith((".pyi", ".xml", ".a", ".pxd", ".pyx", ".pc", ".h")):
                    continue
                if "_tests.cpython-" in file:
                    continue
                wheel.extract(file, site)

    template = plistlib.loads((xc / "build/iOS-dylib-Info-template.plist").read_bytes())
    template["CFBundleSupportedPlatforms"] = ["iPhoneOS" if device else "iPhoneSimulator"]
    extensions(app, lib / "lib-dynload", template)
    extensions(app, site, template)
    framework = app / "Frameworks/Python.framework"
    shutil.copytree(
        target / "Python.framework", framework, ignore=shutil.ignore_patterns("Headers")
    )
    write_privacy(framework)
    shutil.copytree(target / "Python.framework", work / "Python.framework")
    if not device:
        subprocess.run(
            ["/usr/bin/lipo", framework / "Python", "-thin", arch, "-output", framework / "Python"],
            check=True,
        )


def embed() -> None:
    env = os.environ
    platform = env["PLATFORM_NAME"]
    arch = "arm64" if platform == "iphoneos" else env["NATIVE_ARCH_ACTUAL"]
    derived = Path(env["DERIVED_FILE_DIR"]) / "PhotoSprucePython"
    cache = ROOT / "build/mobile-deps"
    key = hashlib.sha256(
        Path(__file__).read_bytes()
        + (IOS / "dependencies.json").read_bytes()
        + env["PRODUCT_BUNDLE_IDENTIFIER"].encode()
    ).hexdigest()
    stamp = derived / "version"
    version = f"{platform}-{arch}-{key}"
    if not stamp.is_file() or stamp.read_text() != version:
        derived.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=derived) as folder:
            work = Path(folder)
            runtime(work, cache, platform, arch)
            for name in ("Python.framework", "payload"):
                dest = derived / name
                if dest.exists():
                    shutil.rmtree(dest)
                (work / name).rename(dest)
            stamp.write_text(version)

    app = Path(env["TARGET_BUILD_DIR"]) / env["UNLOCALIZED_RESOURCES_FOLDER_PATH"]
    payload = derived / "payload"
    app.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["/usr/bin/rsync", "-a", "--delete", str(payload / "python") + "/", app / "python"],
        check=True,
    )
    frameworks = app / "Frameworks"
    frameworks.mkdir(exist_ok=True)
    identity = env.get("EXPANDED_CODE_SIGN_IDENTITY") or "-"
    # Remove previously embedded extension frameworks dropped by a dependency update.
    for marker in frameworks.glob("*.framework/*.origin"):
        if (
            marker.read_text().startswith("python/lib/")
            and not (payload / "Frameworks" / marker.parent.name).exists()
        ):
            shutil.rmtree(marker.parent)
    for src in (payload / "Frameworks").glob("*.framework"):
        dest = frameworks / src.name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        if env.get("CODE_SIGNING_ALLOWED") != "NO":
            subprocess.run(
                [
                    "/usr/bin/codesign",
                    "--force",
                    "--sign",
                    identity,
                    "--timestamp=none",
                    "--generate-entitlement-der",
                    dest,
                ],
                check=True,
            )
    package = app / "python/lib" / VERSION / "site-packages/photospruce"
    package.mkdir()
    (package / "__init__.py").touch()
    for file in [*(ROOT / "apple/engine.txt").read_text().splitlines(), "presentation/mobile.py"]:
        dest = package / file
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / "photospruce" / file, dest)
    shutil.copyfile(ROOT / "LICENSE", package / "LICENSE")


if __name__ == "__main__":
    embed()
