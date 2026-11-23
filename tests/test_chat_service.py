import asyncio
import base64

from app.chat_service import ChatService
from app.config import make_settings
from app.context_store import ContextStore
from app.errors import HttpError
from app.session_store import SessionStore

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _service(tmp_path, complete, **overrides):
    context = tmp_path / "context"
    (context / "knowledge").mkdir(parents=True)
    (context / "system.md").write_text("Ты ландшафтный дизайнер.", encoding="utf-8")
    (context / "knowledge" / "marker.md").write_text("МАРКЕР_БАЗЫ про зонирование.", encoding="utf-8")
    settings = make_settings(
        context_dir=context,
        data_dir=tmp_path / "data",
        image_history_turns=1,
        max_history_messages=10,
        **overrides,
    )
    store = ContextStore(settings.context_dir)
    sessions = SessionStore(settings.data_dir, settings)
    return ChatService(store, sessions, complete, settings), sessions


def test_server_context_and_history_are_sent(tmp_path):
    seen = []

    async def complete(messages):
        seen.append(messages)
        return {"text": f"Ответ {len(seen)}", "model": "fake", "usage": None}

    service, sessions = _service(tmp_path, complete)
    first = asyncio.run(service.handle_chat("Куда поставить дорожку?", None, []))
    second = asyncio.run(
        service.handle_chat("Сделай её уже.", first["sessionId"], [{"mime": "image/png", "data": PNG}])
    )

    assert first["reply"] == "Ответ 1"
    assert second["reply"] == "Ответ 2"
    prompt = seen[1][0]["content"]
    assert seen[1][0]["role"] == "system"
    assert "МАРКЕР_БАЗЫ" in prompt
    assert seen[1][1]["content"] == "Куда поставить дорожку?"
    assert seen[1][2]["content"] == "Ответ 1"
    current = seen[1][3]["content"]
    assert any(part.get("type") == "image_url" and part["image_url"]["url"].startswith("data:image/png;base64,") for part in current)

    stored = sessions.get(first["sessionId"])
    assert stored is not None
    assert [item["role"] for item in stored["messages"]] == ["user", "assistant", "user", "assistant"]
    assert "filename" in stored["messages"][2]["images"][0]
    assert sessions.read_image(first["sessionId"], stored["messages"][2]["images"][0]) == PNG


def test_reference_images_are_sent_before_the_user(tmp_path):
    seen = []

    async def complete(messages):
        seen.append(messages)
        return {"text": "Дорожка вдоль забора.", "model": "fake", "usage": None}

    service, _sessions = _service(tmp_path, complete)
    references = tmp_path / "context" / "knowledge" / "references"
    references.mkdir()
    (references / "board.png").write_bytes(PNG)

    asyncio.run(service.handle_chat("Куда поставить дорожку?", None, []))

    assert seen[0][1]["role"] == "user"
    content = seen[0][1]["content"]
    assert any(part.get("type") == "text" and "Эталонные изображения" in part["text"] for part in content)
    assert any(
        part.get("type") == "image_url" and part["image_url"]["url"].startswith("data:image/png;base64,")
        for part in content
    )
    assert seen[0][2]["role"] == "assistant"
    assert seen[0][3]["content"] == "Куда поставить дорожку?"


def test_old_images_are_omitted_and_failed_call_is_not_stored(tmp_path):
    seen = []

    async def complete(messages):
        seen.append(messages)
        if len(seen) == 1:
            return {"text": "Сначала дорожка.", "model": "fake", "usage": None}
        raise HttpError(502, "Ошибка запроса к OpenAI")

    service, sessions = _service(tmp_path, complete)
    first = asyncio.run(
        service.handle_chat("Смотри фото.", None, [{"mime": "image/png", "data": PNG}])
    )
    try:
        asyncio.run(service.handle_chat("А если без плитки?", first["sessionId"], []))
    except HttpError as exc:
        assert exc.status == 502
    else:
        raise AssertionError("ожидалась ошибка OpenAI")

    follow_up = seen[1]
    previous_user = follow_up[1]["content"]
    assert isinstance(previous_user, list)
    assert any("не включены" in part["text"] for part in previous_user if part["type"] == "text")
    assert all(part["type"] != "image_url" for part in previous_user)
    stored = sessions.get(first["sessionId"])
    assert stored is not None
    assert len(stored["messages"]) == 2
