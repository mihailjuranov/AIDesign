import base64

from fastapi.testclient import TestClient

from app.chat_service import ChatService
from app.config import ROOT, make_settings
from app.context_store import ContextStore
from app.main import create_app
from app.session_store import SessionStore

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _client(tmp_path, token="secret", limit=0, complete=None):
    settings = make_settings(
        data_dir=tmp_path,
        context_dir=ROOT / "context",
        openai_api_key="test-key",
        server_api_token=token,
        rate_limit_per_minute=limit,
    )
    kwargs = {"settings": settings, "context_store": ContextStore(settings.context_dir)}
    if complete is not None:
        kwargs["chat_service"] = ChatService(
            context_store=kwargs["context_store"],
            session_store=SessionStore(settings.data_dir, settings),
            complete=complete,
            settings=settings,
        )
    return TestClient(create_app(**kwargs)), settings


def test_home_page_serves_the_chat_interface(tmp_path):
    settings = make_settings(
        data_dir=tmp_path,
        openai_api_key="",
        server_api_token="",
        rate_limit_per_minute=0,
    )
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "text/html" in page.headers["content-type"]
        assert "Отправить" in page.text
        script = client.get("/assets/app.js")
        assert script.status_code == 200
        assert "/api/chat" in script.text
        assert client.get("/assets/styles.css").status_code == 200


def test_health_is_public_and_context_requires_token(tmp_path):
    client, _settings = _client(tmp_path)
    with client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["openaiConfigured"] is True

        hidden = client.get("/api/context")
        assert hidden.status_code == 401

        shown = client.get("/api/context", headers={"Authorization": "Bearer secret"})
        assert shown.status_code == 200
        names = [item["name"] for item in shown.json()["files"]]
        assert "system.md" in names
        assert "prompt" not in shown.json()


def test_chat_forwards_reply_and_keeps_session(tmp_path):
    seen = []

    async def complete(messages):
        seen.append(messages)
        return {
            "text": "Сделайте дорожку 120 см и миксбордер вдоль забора.",
            "model": "fake",
            "usage": {"totalTokens": 11},
        }

    client, _settings = _client(tmp_path, complete=complete)
    headers = {"Authorization": "Bearer secret"}
    with client:
        empty = client.post("/api/chat", json={"message": "   "}, headers=headers)
        assert empty.status_code == 400

        created = client.post(
            "/api/chat",
            headers=headers,
            data={"message": "Что сделать с проходом у забора?"},
            files={"images": ("yard.png", PNG, "image/png")},
        )
        assert created.status_code == 200
        body = created.json()
        assert body["reply"].startswith("Сделайте дорожку")
        assert body["model"] == "fake"

        image_parts = [
            part
            for part in seen[0]
            if isinstance(part.get("content"), list)
            for item in part["content"]
            if item.get("type") == "image_url"
        ]
        assert image_parts
        assert "Зонирование участка" in seen[0][0]["content"]

        follow = client.post(
            "/api/chat",
            json={"sessionId": body["sessionId"], "message": "Газон не нужен."},
            headers=headers,
        )
        assert follow.status_code == 200
        history = client.get(f"/api/sessions/{body['sessionId']}", headers=headers)
        assert history.status_code == 200
        assert [item["role"] for item in history.json()["messages"]] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
        assert history.json()["messages"][0]["images"][0]["mime"] == "image/png"

        removed = client.delete(f"/api/sessions/{body['sessionId']}", headers=headers)
        assert removed.status_code == 200
        missing = client.get(f"/api/sessions/{body['sessionId']}", headers=headers)
        assert missing.status_code == 404

        invalid = client.get("/api/sessions/not-a-uuid", headers=headers)
        assert invalid.status_code == 400


def test_missing_api_key_returns_503(tmp_path):
    settings = make_settings(
        data_dir=tmp_path,
        openai_api_key="",
        server_api_token="",
        rate_limit_per_minute=0,
    )
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/chat", json={"message": "Как зонировать участок 6 соток?"})
        assert response.status_code == 503
        assert "OPENAI_API_KEY" in response.json()["error"]


def test_rate_limit(tmp_path):
    async def complete(_messages):
        return {"text": "Короткий ответ.", "model": "fake", "usage": None}

    client, _settings = _client(tmp_path, token="", limit=2, complete=complete)
    with client:
        assert client.post("/api/chat", json={"message": "Первый"}).status_code == 200
        assert client.post("/api/chat", json={"message": "Второй"}).status_code == 200
        blocked = client.post("/api/chat", json={"message": "Третий"})
        assert blocked.status_code == 429
