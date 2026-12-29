"""Report accelerator availability in an isolated process."""

import json

from ..constants import MIB
from .scunet import accelerator


def probe() -> tuple[str, str | None, int | None]:
    """Return the device type, display name and available dedicated memory in MiB."""
    try:
        import torch
    except ImportError:
        return "cpu", None, None

    device = accelerator()
    if device == "cuda":
        return device, torch.cuda.get_device_name(), torch.cuda.mem_get_info()[0] // MIB
    if device == "mps":
        return device, "Apple Metal (shared memory)", None
    return device, None, None


if __name__ == "__main__":
    print(json.dumps(probe()))
