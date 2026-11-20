import asyncio
import base64

from app.chat_service import ChatService
from app.config import make_settings
from app.context_store import ContextStore
from app.drawing import fallback_image_prompt, split_image_prompt, wants_drawing, without_drawing_apology
from app.errors import HttpError
from app.session_store import SessionStore

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_drawing_request_is_detected_and_prompt_block_is_removed():
    assert wants_drawing("Вот и нарисуй такой план")
    assert not wants_drawing("Сначала опиши зонирование")
    visible, prompt = split_image_prompt(
        "Дом на севере.\n\nТеперь блок с описанием изображения:\n```image-prompt\nTop-down plan\n```"
    )
    assert visible == "Дом на севере."
    assert prompt == "Top-down plan"
    assert "не могу" not in without_drawing_apology("К сожалению, я не могу создать графическое изображение. Дом на севере.")


def test_chat_stores_generated_plan(tmp_path):
    context = tmp_path / "context"
    context.mkdir()
    (context / "system.md").write_text("Дизайнер.", encoding="utf-8")
    settings = make_settings(context_dir=context, data_dir=tmp_path / "data", openai_api_key="test")
    prompts = []

    async def complete(_messages):
        return {
            "text": "К сожалению, я не могу создать графическое изображение. Дом у севера.\n```image-prompt\nTop-down yard\n```",
            "model": "fake",
            "usage": None,
        }

    async def generate_image(prompt):
        prompts.append(prompt)
        return {"mime": "image/png", "data": PNG}

    service = ChatService(
        ContextStore(settings.context_dir),
        SessionStore(settings.data_dir, settings),
        complete,
        settings,
        generate_image=generate_image,
    )
    result = asyncio.run(service.handle_chat("Нарисуй план участка", None, []))
    assert prompts == ["Top-down yard"]
    assert result["reply"] == "Дом у севера."
    assert result["images"][0]["generated"] is True
    stored = service.get_session(result["sessionId"])
    assert stored["messages"][1]["images"][0]["url"].endswith(result["images"][0]["id"])
    body, mime = service.session_store.find_image(result["sessionId"], result["images"][0]["id"])
    assert mime == "image/png"
    assert body == PNG


def test_failed_drawing_keeps_the_text(tmp_path):
    context = tmp_path / "context"
    context.mkdir()
    (context / "system.md").write_text("Дизайнер.", encoding="utf-8")
    settings = make_settings(context_dir=context, data_dir=tmp_path / "data", openai_api_key="test")

    async def complete(_messages):
        return {"text": "Сначала дорожки.", "model": "fake", "usage": None}

    async def generate_image(_prompt):
        raise HttpError(402, "На счёте OpenAI нет средств.")

    service = ChatService(
        ContextStore(settings.context_dir),
        SessionStore(settings.data_dir, settings),
        complete,
        settings,
        generate_image=generate_image,
    )
    result = asyncio.run(service.handle_chat("Нарисуй схему дорожек", None, []))
    assert result["reply"] == "Сначала дорожки."
    assert result["images"] == []
    assert "средств" in result["warning"]
    assert fallback_image_prompt("участок", "дом")
