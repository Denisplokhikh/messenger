import io
import logging
import re
from contextlib import closing

from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError

from app.services import s3_storage

logger = logging.getLogger(__name__)
AVATARS_URL_PREFIX = "/media/avatars/"
AVATAR_SIZE = (512, 512)
MAX_AVATAR_BYTES = 5 * 1024 * 1024
# Защита от «декомпрессионных бомб»: маленький файл, который распаковывается в гигантскую картинку
MAX_AVATAR_PIXELS = 40_000_000


def process_avatar(data: bytes) -> bytes:
    """Проверяет, что это картинка, и перекодирует её в квадратный WebP.

    Перекодирование выкидывает EXIF (геолокацию и т.п.) и всё постороннее, что могли спрятать в файл.
    Синхронная и грузит процессор — из async-кода вызывать через run_in_threadpool.
    """
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > MAX_AVATAR_PIXELS:
                raise ValueError("too many pixels")
            # Фото с телефона часто повёрнуты через EXIF, а не сами пиксели
            img = ImageOps.exif_transpose(img)
            # Фронтенд уже присылает квадрат, но обрезаем по центру на случай запроса в обход UI
            img = ImageOps.fit(
                img.convert("RGBA"), AVATAR_SIZE, Image.Resampling.LANCZOS
            )
            out = io.BytesIO()
            img.save(out, format="WEBP", quality=85)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise ValueError("not an image") from e


def _avatar_key(filename: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}[.]webp", filename):
        raise FileNotFoundError(filename)
    return f"avatars/{filename}"


async def upload_avatar(filename: str, data: bytes) -> None:
    await s3_storage.upload_file(_avatar_key(filename), data, "image/webp")


async def read_avatar(filename: str) -> bytes:
    # Только уменьшенные WebP 512×512, не исходные фотографии.
    with closing(await s3_storage.download_file(_avatar_key(filename))) as stream:
        return await run_in_threadpool(stream.read)


async def delete_avatar_file(avatar_url: str | None) -> None:
    if not avatar_url or not avatar_url.startswith(AVATARS_URL_PREFIX):
        return
    try:
        filename = avatar_url.removeprefix(AVATARS_URL_PREFIX)
        await s3_storage.delete_file(_avatar_key(filename))
    except Exception:
        logger.exception("Failed to delete avatar %s", avatar_url)
