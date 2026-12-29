"""Runtime paths and defaults shared by the command line and the viewer."""

import os
import shutil
import sys
from pathlib import Path


def data_directory() -> Path:
    """Resolve the local history and log directory without creating it."""
    if path := os.getenv("PHOTOSPRUCE_DATA_DIR"):
        return Path(path).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/PhotoSpruce"
    if os.name == "nt":
        return Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local")) / "PhotoSpruce"
    return Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state")) / "photospruce"


def mlxgen_path() -> str | None:
    """Look in the active environment first, then on PATH."""
    return shutil.which("mlxgen", path=str(Path(sys.executable).parent)) or shutil.which("mlxgen")


DEFAULT_MODEL = "seedvr2" if mlxgen_path() else "pop"
DEFAULT_STRENGTH = 0.35


def default_strength(model: str) -> float:
    return 1.0 if model == "pop" else DEFAULT_STRENGTH


DEFAULT_TIMEOUT = 600
COLLECTION_STRENGTH = 0.65
LOG_LEVELS = ("off", "error", "warning", "info", "debug")
