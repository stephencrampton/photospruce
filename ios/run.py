"""Build, install and launch a local development copy on one connected iOS device."""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/ios-device"


def select_device(devices: list[dict], requested: str = "") -> str:
    connected = [
        d
        for d in devices
        if d.get("platform") == "com.apple.platform.iphoneos"
        and not d.get("simulator")
        and d.get("available")
        and (d.get("identifier") == requested if requested else d.get("interface") == "usb")
    ]
    if not connected:
        raise ValueError(
            "No matching device available. Connect and unlock your iPhone or iPad, "
            "trust this Mac and check Xcode → Window → Devices and Simulators."
        )
    if len(connected) > 1:
        choices = "\n".join(
            f"{d['name']}: make ios-run DEVICE={d['identifier']}" for d in connected
        )
        raise ValueError("Choose one connected device:\n" + choices)
    return connected[0]["identifier"]


def main() -> None:
    devices = json.loads(subprocess.check_output(["xcrun", "xcdevice", "list", "--timeout", "5"]))
    device = select_device(devices, os.getenv("DEVICE", ""))
    settings = []
    for variable, key in (("TEAM", "DEVELOPMENT_TEAM"), ("BUNDLE_ID", "PRODUCT_BUNDLE_IDENTIFIER")):
        if value := os.getenv(variable):
            settings.append(f"{key}={value}")
    subprocess.run(
        [
            "xcodebuild",
            "-project",
            ROOT / "ios/PhotoSpruce.xcodeproj",
            "-scheme",
            "PhotoSpruce",
            "-configuration",
            "Debug",
            "-destination",
            f"platform=iOS,id={device}",
            "-derivedDataPath",
            BUILD,
            "-allowProvisioningUpdates",
            "-allowProvisioningDeviceRegistration",
            *settings,
            "build",
        ],
        check=True,
    )
    app = BUILD / "Build/Products/Debug-iphoneos/PhotoSpruce.app"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    control = ["xcrun", "devicectl", "device"]
    subprocess.run([*control, "install", "app", "--device", device, app], check=True)
    subprocess.run([*control, "process", "launch", "--device", device, bundle], check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"{error}\nSee docs/apple/README.md for Xcode and signing setup.")
