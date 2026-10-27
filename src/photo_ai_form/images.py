"""Проверка и нормализация фото: только настоящие изображения, без EXIF (геометки), ≤ max_side."""

from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
Image.MAX_IMAGE_PIXELS = 50_000_000


class ImageError(ValueError):
    pass


def normalize_image(data: bytes, max_side: int) -> bytes:
    try:
        with Image.open(BytesIO(data)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt not in ALLOWED_FORMATS:
            raise ImageError("Поддерживаются JPG, PNG и WEBP")
        with Image.open(BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((max_side, max_side))
            out = BytesIO()
            img.save(out, format="JPEG", quality=85)
    except ImageError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as e:
        raise ImageError("Файл не похож на изображение") from e
    return out.getvalue()
