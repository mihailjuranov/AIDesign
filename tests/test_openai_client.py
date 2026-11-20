import os

from app.config import make_settings
from app.openai_client import DEFAULT_BASE_URL, OpenAICompleter, _rate_limit_error


def test_empty_base_url_uses_official_endpoint(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    settings = make_settings(openai_api_key="test-key", openai_base_url=None)

    assert settings.openai_base_url is None
    assert "OPENAI_BASE_URL" not in os.environ
    client = OpenAICompleter(settings)._client_get()
    assert str(client.base_url).rstrip("/") == DEFAULT_BASE_URL.rstrip("/")


def test_missing_credits_is_reported_as_billing():
    error = _rate_limit_error(Exception("Error code: 429 - You have no credits remaining. Add credits in billing."))
    assert error.status == 402
    assert "нет средств" in str(error)
