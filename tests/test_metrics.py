import unittest
from unittest.mock import patch

from photospruce import metrics


class MeasurementTests(unittest.TestCase):
    def test_restricted_process_list(self):
        with (
            patch("psutil.Process.children", side_effect=PermissionError),
            metrics.process_usage() as usage,
        ):
            pass
        self.assertGreaterEqual(usage["cpu_s"], 0)
        self.assertGreater(usage["peak_rss_mb"], 0)
