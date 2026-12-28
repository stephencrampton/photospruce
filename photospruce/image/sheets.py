"""Build labelled comparison sheets for photos and collection reviews."""

from PIL import Image, ImageDraw, ImageFont, ImageOps


def sheet(previews: dict[str, Image.Image], scores: dict[str, float]) -> Image.Image:
    """Arrange the scored previews in trial order, starting with the original."""
    canvas = Image.new("RGB", (400 * len(previews), 430), "#152c25")
    draw = ImageDraw.Draw(canvas)
    for index, (label, image) in enumerate(previews.items()):
        x = index * 400
        draw.text((x + 10, 10), f"{label}  {scores[label]:+.2f}", fill="white", font_size=17)
        canvas.paste(image, (x + (400 - image.width) // 2, 40 + (384 - image.height) // 2))
    return canvas


def comparison(
    original: Image.Image, target: Image.Image, strengths: tuple[float, ...]
) -> Image.Image:
    """Labelled overview and matching 1:1 centre crops, using one inference."""
    width = 860 if len(strengths) == 1 else 480
    thumb = ImageOps.contain(original, (width, 800))
    w, h = thumb.size
    cw, ch = min(w, original.width), min(300, original.height)
    x, y = (original.width - cw) // 2, (original.height - ch) // 2
    box = (x, y, x + cw, y + ch)
    sheet = Image.new("RGB", ((width + 16) * (len(strengths) + 1) + 16, h + ch + 110), "#182024")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=20)
    after = target.resize(thumb.size, Image.Resampling.LANCZOS)
    for i, strength in enumerate((0, *strengths)):
        left = 16 + i * (width + 16)
        label = "Original" if i == 0 else f"Enhanced   {strength:.1%}"
        draw.text((left, 14), label, font=font)
        sheet.paste(Image.blend(thumb, after, strength), (left + (width - w) // 2, 48))
        draw.text((left, h + 60), "Centre detail   1:1", font=font)
        crop = Image.blend(original.crop(box), target.crop(box), strength)
        sheet.paste(crop, (left + (width - cw) // 2, h + 94))
    if original.info.get("icc_profile"):
        sheet.info["icc_profile"] = original.info["icc_profile"]
    return sheet
