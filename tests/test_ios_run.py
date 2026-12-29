"""Exercise the signed launch command without provisioning or installing an app."""

import json
import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ios import run

PHONE = dict(
    name="Phone",
    identifier="one",
    platform="com.apple.platform.iphoneos",
    simulator=False,
    interface="usb",
    available=True,
)


class DeviceTests(unittest.TestCase):
    def test_select_one_connected_physical_device(self):
        other = dict(PHONE, identifier="two")
        ignored = [
            dict(PHONE, simulator=True),
            dict(PHONE, available=False),
            dict(PHONE, platform="com.apple.platform.macosx"),
            dict(other, interface="network"),
        ]
        with self.assertRaisesRegex(ValueError, "unlock"):
            run.select_device(ignored)
        self.assertEqual(run.select_device([*ignored, PHONE]), "one")
        with self.assertRaisesRegex(ValueError, "DEVICE=two"):
            run.select_device([PHONE, other])
        self.assertEqual(run.select_device([PHONE, other], "two"), "two")

    def test_install_and_launch_built_identifier(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(run, "BUILD", Path(directory)),
        ):
            app = run.BUILD / "Build/Products/Debug-iphoneos/PhotoSpruce.app"
            app.mkdir(parents=True)
            (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "test.app"}))
            with (
                patch.dict(
                    os.environ, {"TEAM": "EXAMPLE", "BUNDLE_ID": "test.app", "DEVICE": "one"}
                ),
                patch("subprocess.check_output", return_value=json.dumps([PHONE])),
                patch("subprocess.run") as command,
            ):
                run.main()
            build, install, launch = [call.args[0] for call in command.call_args_list]
            self.assertIn("platform=iOS,id=one", build)
            self.assertIn("DEVELOPMENT_TEAM=EXAMPLE", build)
            self.assertIn("PRODUCT_BUNDLE_IDENTIFIER=test.app", build)
            self.assertEqual(install[3:], ["install", "app", "--device", "one", app])
            self.assertEqual(launch[3:], ["process", "launch", "--device", "one", "test.app"])
