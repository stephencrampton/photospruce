import sys
import unittest
from unittest.mock import Mock, patch

from photospruce.ai import scunet, worker


class WorkerTests(unittest.TestCase):
    def setUp(self):
        worker.load.cache_clear()
        self.addCleanup(worker.load.cache_clear)
        self.enterContext(patch.dict(sys.modules, torch=Mock()))
        self.checkpoint = self.enterContext(patch.object(scunet, "checkpoint_path")).return_value
        self.load_model = self.enterContext(patch.object(scunet, "load_model"))

    def test_collection_never_requests_missing_weights(self):
        self.checkpoint.is_file.return_value = False
        with self.assertRaisesRegex(RuntimeError, "checkpoint"):
            worker.load()
        self.load_model.assert_not_called()

    def test_cached_checkpoint_loaded_once_per_worker(self):
        self.checkpoint.is_file.return_value = True
        with patch.object(scunet, "accelerator", return_value="mps"):
            model, device = worker.load()
            self.assertEqual(worker.load(), (model, device))
        self.load_model.assert_called_once_with("mps")
        self.assertIs(model, self.load_model.return_value)
