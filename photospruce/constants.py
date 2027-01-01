"""Package resources, image formats, model identifiers and units."""

from pathlib import Path

STATIC_DIR = Path(__file__).with_name("static")

MIB = 1024**2
OUTPUTS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}
INPUTS = {**OUTPUTS, ".heic": "HEIF", ".heif": "HEIF"}


APP_PRESETS = ("adaptive", "conservative", "aggressive", "detail", "backlit", "low-light")

DEFAULT_SEEDVR = "seedvr2-3b-4bit"
MODEL_LABELS = {
    DEFAULT_SEEDVR: "SeedVR2 3B 4-bit",
    "seedvr2-3b-8bit": "SeedVR2 3B 8-bit",
    "seedvr2-7b-4bit": "SeedVR2 7B 4-bit",
    "scunet": "SCUNet PSNR",
}


# Edited HEIF photos get a JPEG extension after the original suffix.
GENERATED_SUFFIXES = ("_enhanced", "_enhanced.heic", "_enhanced.heif", "_comparison", "_preview")
