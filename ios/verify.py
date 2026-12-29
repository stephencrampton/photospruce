"""Check a local archive before asking Apple to distribute it."""

import plistlib
import subprocess
import sys
from pathlib import Path


def verify(archive: Path) -> None:
    app = archive / "Products/Applications/PhotoSpruce.app"
    subprocess.run(["codesign", "--verify", "--strict", "--deep", app], check=True)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    if info["UIDeviceFamily"] != [1, 2] or info["CFBundleSupportedPlatforms"] != ["iPhoneOS"]:
        raise ValueError("Expected an iPhone and iPad device archive")
    if info["CFBundleIdentifier"].endswith(".parity"):
        raise ValueError("Simulator test identifier in archive")
    for key in (
        "NSPhotoLibraryUsageDescription",
        "NSPhotoLibraryAddUsageDescription",
        "NSCameraUsageDescription",
    ):
        if not info.get(key):
            raise ValueError(f"Missing {key}")
    for file in app.rglob("*"):
        if file.suffix in (".so", ".a", ".dylib"):
            raise ValueError(f"Unexpected standalone library: {file}")
    lib = app / "python/lib/python3.13"
    if info.get("ITSAppUsesNonExemptEncryption") is not False:
        raise ValueError("Check the export compliance declaration")
    if (app / "Frameworks/_ssl.framework").exists() or (
        app / "Frameworks/_hashlib.framework"
    ).exists():
        raise ValueError("Review export compliance for OpenSSL")
    if (
        "def _ZipDecrypter(pwd):\n    raise NotImplementedError"
        not in (lib / "zipfile/__init__.py").read_text()
    ):
        raise ValueError("Unexpected ZIP password support in the mobile package")
    for license_file in (
        "LICENSE.txt",
        "site-packages/photospruce/LICENSE",
        "site-packages/photospruce/faces/yunet-LICENSE.txt",
        "site-packages/cv2/LICENSE.txt",
        "site-packages/cv2/LICENSE-3RD-PARTY.txt",
        "site-packages/numpy-*.dist-info/licenses/LICENSE.txt",
        "site-packages/pillow-*.dist-info/licenses/LICENSE",
    ):
        if not any(path.is_file() and path.stat().st_size for path in lib.glob(license_file)):
            raise ValueError(f"Missing license notice: {license_file}")
    frameworks = app / "Frameworks"
    for bundle in (
        app,
        *(frameworks / f"{n}.framework" for n in ("Python", "cv2.cv2", "PIL._imaging")),
    ):
        manifest = plistlib.loads((bundle / "PrivacyInfo.xcprivacy").read_bytes())
        if manifest["NSPrivacyTracking"] or manifest["NSPrivacyCollectedDataTypes"]:
            raise ValueError(f"Review privacy disclosures for {bundle.name}")
        if bundle != app and not manifest["NSPrivacyAccessedAPITypes"]:
            raise ValueError(f"Missing API declarations for {bundle.name}")

    ids = set()
    for folder in frameworks.glob("*.framework"):
        details = plistlib.loads((folder / "Info.plist").read_bytes())
        identifier = details["CFBundleIdentifier"]
        if identifier in ids:
            raise ValueError(f"Duplicate framework identifier: {identifier}")
        ids.add(identifier)
        binary = folder / details["CFBundleExecutable"]
        names = subprocess.check_output(["otool", "-D", binary], text=True).splitlines()
        if names[1:] != [f"@rpath/{folder.name}/{binary.name}"]:
            raise ValueError(f"Invalid dynamic library identity: {binary}")
        if folder.stem != "Python":
            marker = app / (folder / (folder.stem + ".origin")).read_text().strip()
            if app / marker.read_text().strip() != binary:
                raise ValueError(f"Broken Python import for {folder.name}")
    print(
        f"Verified {info['CFBundleIdentifier']} {info['CFBundleShortVersionString']} "
        f"({info['CFBundleVersion']}), {len(ids)} frameworks. Apple validation is separate."
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
