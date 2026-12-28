import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from photospruce import logging


class JournalTests(unittest.TestCase):
    def test_rotation(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, PHOTOSPRUCE_DATA_DIR=str(folder)))
        with closing(logging.open_journal("debug")) as handler:
            handler.maxBytes = 100
            for _ in range(10):
                logging.event(handler, None, "INFO", "testing")
        self.assertEqual(len(list(folder.glob("events.jsonl*"))), 4)
