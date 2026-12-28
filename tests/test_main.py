import subprocess
import sys
import unittest
from unittest.mock import patch

import photospruce
from photospruce import main


class EntryPointTests(unittest.TestCase):
    @patch("photospruce.presentation.review.main", return_value=0)
    def test_review_command(self, review):
        self.assertEqual(main(["review", "photos"]), 0)
        review.assert_called_once_with(["photos"])

    @patch("photospruce.presentation.server.main")
    def test_web_command(self, serve):
        self.assertEqual(main(["web"]), 0)
        serve.assert_called_once_with()

    def test_package_dispatch(self):
        with patch("photospruce.cli.collection", return_value=7) as command:
            self.assertEqual(photospruce.main(("collection", "photos", "--dry-run")), 7)
        command.assert_called_once_with(["photos", "--dry-run"])

    def test_module_help(self):
        result = subprocess.run(
            [sys.executable, "-m", "photospruce", "--help"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("--compare-models", result.stdout)
