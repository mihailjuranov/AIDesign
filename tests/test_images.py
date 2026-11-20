import base64

from app.errors import HttpError
from app.images import ensure_image, image_from_base64

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_accepts_jpeg_alias_and_data_url():
    image = ensure_image("image/jpg", PNG, 1024)
    assert image["mime"] == "image/jpeg"
    encoded = base64.b64encode(PNG).decode("ascii")
    from_url = image_from_base64(None, f"data:image/png;base64,{encoded}", 1024)
    assert from_url["mime"] == "image/png"
    assert from_url["data"] == PNG


def test_rejects_unknown_type_and_oversize():
    try:
        ensure_image("image/heic", PNG, 1024)
    except HttpError as exc:
        assert exc.status == 400
    else:
        raise AssertionError("ожидался отказ для HEIC")

    try:
        ensure_image("image/png", PNG, 2)
    except HttpError as exc:
        assert "большое" in str(exc)
    else:
        raise AssertionError("ожидался отказ из-за размера")
