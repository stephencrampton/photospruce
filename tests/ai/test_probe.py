import sys
import unittest
from unittest.mock import Mock, patch

from photospruce.ai.probe import probe
from photospruce.constants import MIB


class ProbeTests(unittest.TestCase):
    def test_device_and_memory(self):
        torch = Mock()
        torch.cuda.get_device_name.return_value = "Example GPU"
        torch.cuda.mem_get_info.return_value = (4096 * MIB, 8192 * MIB)
        with patch.dict(sys.modules, torch=torch):
            torch.cuda.is_available.return_value = True
            self.assertEqual(probe(), ("cuda", "Example GPU", 4096))
            torch.cuda.is_available.return_value = False
            torch.backends.mps.is_available.return_value = True
            self.assertEqual(probe(), ("mps", "Apple Metal (shared memory)", None))
            torch.backends.mps.is_available.return_value = False
            self.assertEqual(probe(), ("cpu", None, None))
