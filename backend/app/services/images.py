"""Safe image storage: size cap, real decoding, metadata stripped, random file names."""
import io
import uuid
import warnings
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import get_settings

FORMATS = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"), "WEBP": ("webp", "image/webp")}
MAX_PIXELS = 40_000_000


def store_image(upload: UploadFile) -> tuple[str, str, int]:
    """Validate and re-encode an upload. Returns stored name, content type and size."""
    settings = get_settings()
    data = upload.file.read(settings.max_image_bytes + 1)
    if len(data) > settings.max_image_bytes:
        raise HTTPException(413, f"Image is larger than {settings.max_image_bytes // 1024 // 1024} MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data), formats=list(FORMATS))
        if image.width * image.height > MAX_PIXELS:
            raise HTTPException(422, "Image dimensions are too large")
        fmt = image.format
        image = ImageOps.exif_transpose(image)
        # Copying pixels into a new image drops EXIF, GPS and any trailing data.
        mode = "RGBA" if fmt != "JPEG" and image.has_transparency_data else "RGB"
        clean = Image.new(mode, image.size)
        clean.paste(image.convert(mode))
        output = io.BytesIO()
        clean.save(output, fmt, quality=88)
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Upload a valid JPEG, PNG or WebP image") from exc
    extension, content_type = FORMATS[fmt]
    name = f"{uuid.uuid4().hex}.{extension}"
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    (settings.upload_dir / name).write_bytes(output.getvalue())
    return name, content_type, output.getbuffer().nbytes


def image_path(stored_name: str) -> Path:
    return get_settings().upload_dir / stored_name


def delete_image(stored_name: str) -> None:
    image_path(stored_name).unlink(missing_ok=True)
