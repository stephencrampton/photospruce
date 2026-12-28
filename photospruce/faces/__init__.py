"""Locate faces and protect them during enhancement."""

from .detection import detect
from .masks import face_mask, regional_mask

__all__ = ["detect", "face_mask", "regional_mask"]
