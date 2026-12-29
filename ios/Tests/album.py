"""Exercise the Photos album round trip only on a newly created, disposable simulator."""

import json
import os
import subprocess
import time
from pathlib import Path

from .parity import APP, BUNDLE, fixtures, simctl


def main():
    devices = json.loads(simctl("list", "devices", "available", "-j"))["devices"]
    runtime, model = next(
        (runtime, d["deviceTypeIdentifier"])
        for runtime, entries in devices.items()
        if ".iOS-" in runtime
        for d in entries
        if d["name"].startswith("iPhone")
    )
    udid = simctl("create", "PhotoSpruce album test", model, runtime)
    try:
        simctl("boot", udid)
        simctl("bootstatus", udid, "-b")
        simctl("install", udid, APP)
        simctl("privacy", udid, "grant", "photos", BUNDLE)
        root = Path(simctl("get_app_container", udid, BUNDLE, "data")) / "Documents/Smoke/cases"
        root.mkdir(parents=True)
        fixtures(root)
        subprocess.run(
            ["xcrun", "simctl", "launch", udid, BUNDLE],
            env={**os.environ, "SIMCTL_CHILD_SPRUCE_TEST_ALBUM": "isolated"},
            check=True,
        )
        status = root / "status"
        deadline = time.monotonic() + 120
        while not status.exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        if not status.exists() or status.read_text() != "passed":
            raise RuntimeError(status.read_text() if status.exists() else "Album test timed out")
        print("Album test passed. Three originals retained, two selected AI 2× copies saved.")
    finally:
        subprocess.run(["xcrun", "simctl", "shutdown", udid], check=False)
        simctl("delete", udid)


if __name__ == "__main__":
    main()
