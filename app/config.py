import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"Переменная {name} должна быть целым числом") from exc


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise RuntimeError(f"Переменная {name} должна быть числом") from exc


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    openai_api_key: str
    openai_model: str
    openai_base_url: str | None
    openai_temperature: float
    openai_timeout: float
    server_api_token: str
    context_dir: Path
    data_dir: Path
    max_history_messages: int
    max_stored_messages: int
    image_history_turns: int
    max_images: int
    max_image_bytes: int
    max_message_length: int
    image_detail: str
    rate_limit_per_minute: int
    openai_image_model: str
    openai_image_size: str
    openai_image_quality: str
    openai_image_timeout: float


def make_settings(**overrides) -> Settings:
    """Собирает настройки. Аргументы перекрывают значения по умолчанию и окружение."""
    load_dotenv(ROOT / ".env")
    # Пустая переменная в .env не должна затирать адрес по умолчанию у клиента OpenAI.
    if not (os.getenv("OPENAI_BASE_URL") or "").strip():
        os.environ.pop("OPENAI_BASE_URL", None)
    image_detail = overrides.pop("image_detail", os.getenv("IMAGE_DETAIL", "auto")).strip()
    if image_detail not in {"auto", "low", "high"}:
        raise RuntimeError("IMAGE_DETAIL должен быть auto, low или high")

    model = overrides.pop("openai_model", os.getenv("OPENAI_MODEL", "gpt-4o")).strip()
    if not model:
        raise RuntimeError("OPENAI_MODEL не может быть пустым")

    image_model = overrides.pop("openai_image_model", os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2.5-sunburst")).strip()
    if not image_model:
        raise RuntimeError("OPENAI_IMAGE_MODEL не может быть пустым")
    image_size = overrides.pop("openai_image_size", os.getenv("OPENAI_IMAGE_SIZE", "1536x1024")).strip()
    if image_size not in {"auto", "1024x1024", "1536x1024", "1024x1536"}:
        raise RuntimeError("OPENAI_IMAGE_SIZE должен быть auto, 1024x1024, 1536x1024 или 1024x1536")
    image_quality = overrides.pop("openai_image_quality", os.getenv("OPENAI_IMAGE_QUALITY", "medium")).strip()
    if image_quality not in {"auto", "low", "medium", "high"}:
        raise RuntimeError("OPENAI_IMAGE_QUALITY должен быть auto, low, medium или high")

    base_url = overrides.pop("openai_base_url", os.getenv("OPENAI_BASE_URL") or None)
    if isinstance(base_url, str):
        base_url = base_url.strip() or None

    context_dir = Path(overrides.pop("context_dir", os.getenv("CONTEXT_DIR", str(ROOT / "context"))))
    data_dir = Path(overrides.pop("data_dir", os.getenv("DATA_DIR", str(ROOT / "data"))))
    if not context_dir.is_absolute():
        context_dir = ROOT / context_dir
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir

    values = dict(
        host=os.getenv("HOST", "127.0.0.1"),
        port=_int("PORT", 3000),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_model=model,
        openai_base_url=base_url,
        openai_temperature=_float("OPENAI_TEMPERATURE", 0.4),
        openai_timeout=_float("OPENAI_TIMEOUT", 120),
        server_api_token=os.getenv("SERVER_API_TOKEN", "").strip(),
        context_dir=context_dir.resolve(),
        data_dir=data_dir.resolve(),
        max_history_messages=_int("MAX_HISTORY_MESSAGES", 20),
        max_stored_messages=_int("MAX_STORED_MESSAGES", 100),
        image_history_turns=_int("IMAGE_HISTORY_TURNS", 3),
        max_images=_int("MAX_IMAGES", 4),
        max_image_bytes=_int("MAX_IMAGE_BYTES", 10 * 1024 * 1024),
        max_message_length=_int("MAX_MESSAGE_LENGTH", 8000),
        image_detail=image_detail,
        rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 30),
        openai_image_model=image_model,
        openai_image_size=image_size,
        openai_image_quality=image_quality,
        openai_image_timeout=_float("OPENAI_IMAGE_TIMEOUT", 180),
    )
    values.update(overrides)
    return Settings(**values)


def load_settings() -> Settings:
    return make_settings()
