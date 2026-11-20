import base64
import re

from openai import APIConnectionError, APIError, APITimeoutError, AsyncOpenAI, AuthenticationError, RateLimitError

from app.config import Settings
from app.errors import HttpError

_SECRET_RE = re.compile(r"sk-[A-Za-z0-9_\-]+")
DEFAULT_BASE_URL = "https://api.openai.com/v1"


class OpenAICompleter:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client: AsyncOpenAI | None = None

    def _client_get(self) -> AsyncOpenAI:
        if not self.settings.openai_api_key:
            raise HttpError(503, "Не задан OPENAI_API_KEY")
        if self._client is None:
            kwargs = {
                "api_key": self.settings.openai_api_key,
                "timeout": self.settings.openai_timeout,
                "base_url": self.settings.openai_base_url or DEFAULT_BASE_URL,
            }
            self._client = AsyncOpenAI(**kwargs)
        return self._client

    async def __call__(self, messages: list[dict]) -> dict:
        client = self._client_get()
        try:
            response = await client.chat.completions.create(
                model=self.settings.openai_model,
                messages=messages,
                temperature=self.settings.openai_temperature,
            )
        except Exception as exc:
            _raise_openai(exc)

        if not response.choices:
            raise HttpError(502, "OpenAI вернул пустой ответ")
        text = _message_text(response.choices[0].message.content)
        if not text:
            raise HttpError(502, "OpenAI вернул пустой ответ")

        usage = None
        if response.usage is not None:
            usage = {
                "promptTokens": response.usage.prompt_tokens,
                "completionTokens": response.usage.completion_tokens,
                "totalTokens": response.usage.total_tokens,
            }
        return {"text": text, "model": response.model, "usage": usage}

    async def generate_image(self, prompt: str) -> dict:
        client = self._client_get()
        try:
            response = await client.images.generate(
                model=self.settings.openai_image_model,
                prompt=prompt,
                size=self.settings.openai_image_size,
                quality=self.settings.openai_image_quality,
                output_format="png",
                n=1,
                timeout=self.settings.openai_image_timeout,
            )
        except Exception as exc:
            _raise_openai(exc)
        if not response.data or not response.data[0].b64_json:
            raise HttpError(502, "OpenAI не вернул изображение")
        return {"mime": "image/png", "data": base64.b64decode(response.data[0].b64_json)}


def _raise_openai(exc: Exception) -> None:
    if isinstance(exc, AuthenticationError):
        raise HttpError(502, "OpenAI отклонил ключ API") from exc
    if isinstance(exc, RateLimitError):
        raise _rate_limit_error(exc) from exc
    if isinstance(exc, APITimeoutError):
        raise HttpError(504, "OpenAI не ответил вовремя") from exc
    if isinstance(exc, APIConnectionError):
        cause = exc.__cause__ or exc
        raise HttpError(502, "Нет соединения с OpenAI", _safe_detail(cause)) from exc
    if isinstance(exc, APIError):
        raise HttpError(502, "Ошибка запроса к OpenAI", _safe_detail(exc)) from exc
    raise exc


def _message_text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict):
                chunks.append(str(part.get("text") or ""))
            else:
                text = getattr(part, "text", None)
                if text:
                    chunks.append(str(text))
        return "".join(chunks).strip()
    return ""


def _rate_limit_error(exc: Exception) -> HttpError:
    detail = _safe_detail(exc)
    lowered = detail.lower()
    if "no credits" in lowered or "insufficient_quota" in lowered or "billing" in lowered:
        return HttpError(
            402,
            "На счёте OpenAI нет средств. Пополните баланс: https://platform.openai.com/settings/organization/billing/",
            detail,
        )
    return HttpError(429, "OpenAI ограничил частоту запросов", detail)


def _safe_detail(exc: Exception) -> str:
    text = _SECRET_RE.sub("sk-***", str(exc))
    return text[:500]
