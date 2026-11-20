import base64

from app.errors import HttpError

ALLOWED_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def normalize_mime(mime: str | None) -> str:
    value = (mime or "").split(";")[0].strip().lower()
    if value == "image/jpg":
        return "image/jpeg"
    return value


def ensure_image(mime: str | None, data: bytes, max_bytes: int) -> dict:
    normalized = normalize_mime(mime)
    if normalized not in ALLOWED_MIME:
        raise HttpError(400, "Поддерживаются только изображения JPEG, PNG, WEBP и GIF")
    if not data:
        raise HttpError(400, "Пустой файл изображения")
    if len(data) > max_bytes:
        raise HttpError(400, "Изображение слишком большое")
    return {"mime": normalized, "data": data}


def image_from_base64(mime: str | None, payload: str, max_bytes: int) -> dict:
    if not isinstance(payload, str) or not payload.strip():
        raise HttpError(400, "Изображение передано без данных")
    raw_mime = mime
    data = payload.strip()
    if data.startswith("data:"):
        header, separator, encoded = data.partition(",")
        if not separator:
            raise HttpError(400, "Некорректный data URL изображения")
        raw_mime = raw_mime or header[5:].split(";")[0]
        data = encoded
    compacted = "".join(data.split())
    try:
        binary = base64.b64decode(compacted, validate=True)
    except Exception as exc:
        raise HttpError(400, "Не удалось декодировать изображение") from exc
    return ensure_image(raw_mime, binary, max_bytes)


def extension_for(mime: str) -> str:
    try:
        return ALLOWED_MIME[mime]
    except KeyError as exc:
        raise HttpError(400, "Поддерживаются только изображения JPEG, PNG, WEBP и GIF") from exc
