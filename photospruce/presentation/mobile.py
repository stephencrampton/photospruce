"""Entry point called by the embedded interpreter. All paths are app-private."""

import json
import shutil
from pathlib import Path

from PIL import Image, ImageOps
from PIL.ExifTags import IFD, Base

from ..image.photos import save_photo
from ..orchestration.automatic import enhance

CAPTURE_FIELDS = (
    Base.DateTimeOriginal,
    Base.DateTimeDigitized,
    Base.OffsetTime,
    Base.OffsetTimeOriginal,
    Base.OffsetTimeDigitized,
    Base.SubsecTime,
    Base.SubsecTimeOriginal,
    Base.SubsecTimeDigitized,
    Base.ExposureTime,
    Base.FNumber,
    Base.ExposureProgram,
    Base.ISOSpeedRatings,
    Base.SensitivityType,
    Base.ISOSpeed,
    Base.ShutterSpeedValue,
    Base.ApertureValue,
    Base.BrightnessValue,
    Base.ExposureBiasValue,
    Base.MaxApertureValue,
    Base.MeteringMode,
    Base.LightSource,
    Base.Flash,
    Base.FocalLength,
    Base.ExposureMode,
    Base.WhiteBalance,
    Base.DigitalZoomRatio,
    Base.FocalLengthIn35mmFilm,
    Base.SceneCaptureType,
    Base.LensSpecification,
    Base.LensMake,
    Base.LensModel,
)


def capture_metadata(photo: Image.Image, result: Image.Image) -> Image.Exif:
    """Carry capture details, excluding stale thumbnails, maker notes and owner identifiers."""
    source = photo.getexif()
    output = Image.Exif()
    for key in (Base.Make, Base.Model, Base.DateTime, Base.Copyright):
        if key in source:
            output[key] = source[key]
    details = source.get_ifd(IFD.Exif)
    # Some encoders put capture tags in the primary directory.
    capture = {
        key: details.get(key, source.get(key))
        for key in CAPTURE_FIELDS
        if key in details or key in source
    }
    if gps := source.get_ifd(IFD.GPSInfo):
        output[IFD.GPSInfo] = gps
    if capture or output:
        capture[Base.ExifImageWidth], capture[Base.ExifImageHeight] = result.size
        output[IFD.Exif] = capture
        output[Base.Orientation] = 1
    return output


def process(source: str, destination: str, correction: str, upscale: bool = False) -> str:
    """Accept an extensionless Photos export or a PNG decoded by ImageIO."""
    with Image.open(source, formats=["JPEG", "PNG"]) as photo:
        if photo.width * photo.height > 26_000_000:
            raise ValueError("Photo exceeds the 26 megapixel limit.")
        if upscale:
            from ..image.upscale import check_size
            from ..image.upscale import upscale as double

            check_size(photo, mobile=True)
        # Allow one uncompressed RGBA frame for the next temporary edit.
        required = photo.width * photo.height * (16 if upscale else 4)
        if shutil.disk_usage(Path(destination).parent).free < required:
            raise OSError("Free up storage on this device before enhancing more photos.")
        ImageOps.exif_transpose(photo, in_place=True)
        target, report, _ = enhance(photo, None, correction, "auto", review_sheet=False)
        if upscale:
            target = double(target, mobile=True, original=photo, report=report)
            report["upscale_backend"] = target.info["upscale_backend"]
        if upscale or report["method"] != "original":
            output = Path(destination)
            save_photo(output, target, photo, exif=capture_metadata(photo, target))
            report["output"] = output.name
    return json.dumps(report, allow_nan=False)
