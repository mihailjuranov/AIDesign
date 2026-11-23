import base64
import uuid

from app.config import Settings
from app.context_store import ContextStore
from app.drawing import fallback_image_prompt, split_image_prompt, wants_drawing, without_drawing_apology
from app.errors import HttpError
from app.session_store import SessionStore, public_session, utc_now

IMAGE_ONLY_PROMPT = "Проанализируй приложенные изображения с точки зрения ландшафтного дизайна."
REFERENCE_DETAIL = "low"
REFERENCE_INTRO = (
    "Эталонные изображения базы знаний. Это не сообщение клиента. "
    "Смотри композицию, материалы, маршруты и подписи. "
    "Подписи и размеры относятся только к названному листу."
)
REFERENCE_ACK = (
    "Эталоны базы знаний приняты. Опираюсь на их композицию и подачу. "
    "Размеры, подписи и набор построек конкретного листа не переношу на другой участок без прямой просьбы."
)


def _public_images(session_id: str, images: list[dict]) -> list[dict]:
    return [
        {
            "id": image["id"],
            "mime": image["mime"],
            "generated": True,
            "url": f"/api/sessions/{session_id}/images/{image['id']}",
        }
        for image in images
    ]


def trim_history(messages: list[dict], limit: int) -> list[dict]:
    if limit <= 0:
        return []
    if len(messages) <= limit:
        return list(messages)
    sliced = list(messages[-limit:])
    if sliced and sliced[0].get("role") == "assistant":
        sliced = sliced[1:]
    return sliced


def build_api_messages(
    *,
    system_prompt: str,
    history: list[dict],
    current: dict,
    image_history_turns: int,
    image_detail: str,
    read_image,
    reference_images: list[dict] | None = None,
    read_reference=None,
) -> list[dict]:
    messages = [{"role": "system", "content": system_prompt}]
    reference = _reference_message(reference_images or [], read_reference)
    if reference is not None:
        messages.append(reference)
        messages.append({"role": "assistant", "content": REFERENCE_ACK})
    turns = [*history, current]
    user_indexes = [index for index, turn in enumerate(turns) if turn.get("role") == "user"]
    if image_history_turns <= 0:
        keep_images = set()
    else:
        keep_images = set(user_indexes[-image_history_turns:])

    for index, turn in enumerate(turns):
        if turn.get("role") == "assistant":
            messages.append({"role": "assistant", "content": turn.get("text") or ""})
            continue
        messages.append(
            {
                "role": "user",
                "content": _user_content(
                    turn,
                    include_images=index in keep_images,
                    image_detail=image_detail,
                    read_image=read_image,
                ),
            }
        )
    return messages


def _reference_message(images: list[dict], read_reference) -> dict | None:
    if not images or read_reference is None:
        return None
    parts: list[dict] = [{"type": "text", "text": REFERENCE_INTRO}]
    for image in images:
        parts.append({"type": "text", "text": image["name"]})
        try:
            raw = read_reference(image["name"])
        except (HttpError, OSError, KeyError):
            parts.append({"type": "text", "text": "(Эталонное изображение недоступно.)"})
            continue
        encoded = base64.b64encode(raw).decode("ascii")
        parts.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{image['mime']};base64,{encoded}",
                    "detail": REFERENCE_DETAIL,
                },
            }
        )
    return {"role": "user", "content": parts}


def _user_content(turn: dict, *, include_images: bool, image_detail: str, read_image) -> str | list[dict]:
    text = (turn.get("text") or "").strip()
    images = turn.get("images") or []
    if not text and images:
        text = IMAGE_ONLY_PROMPT

    parts: list[dict] = []
    if text:
        parts.append({"type": "text", "text": text})

    if images and include_images:
        for image in images:
            try:
                raw = image["data"] if "data" in image else read_image(image)
            except (HttpError, OSError, KeyError):
                parts.append({"type": "text", "text": "(Одно из сохранённых изображений недоступно.)"})
                continue
            encoded = base64.b64encode(raw).decode("ascii")
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{image['mime']};base64,{encoded}",
                        "detail": image_detail,
                    },
                }
            )
    elif images:
        parts.append(
            {
                "type": "text",
                "text": f"(Изображения этого сообщения не включены в текущий запрос: {len(images)}.)",
            }
        )

    if not parts:
        return "(пустое сообщение)"
    if len(parts) == 1 and parts[0]["type"] == "text":
        return parts[0]["text"]
    return parts


class ChatService:
    def __init__(
        self,
        context_store: ContextStore,
        session_store: SessionStore,
        complete,
        settings: Settings,
        generate_image=None,
    ):
        self.context_store = context_store
        self.session_store = session_store
        self.complete = complete
        self.generate_image = generate_image
        self.settings = settings

    async def handle_chat(self, message: str, session_id: str | None, images: list[dict]) -> dict:
        text = (message or "").strip()
        files = images or []
        if not text and not files:
            raise HttpError(400, "Нужен текст или изображение")
        if len(text) > self.settings.max_message_length:
            raise HttpError(400, "Слишком длинное сообщение")
        if len(files) > self.settings.max_images:
            raise HttpError(400, "Слишком много изображений")

        created_new = not session_id
        if created_new:
            session_id = str(uuid.uuid4())
        else:
            self.session_store.validate(session_id)

        async with self.session_store.lock_for(session_id):
            if created_new:
                session = self.session_store.blank(session_id)
            else:
                session = self.session_store.get(session_id)
                if session is None:
                    raise HttpError(404, "Сессия не найдена")

            current = {
                "role": "user",
                "text": text,
                "images": files,
                "createdAt": utc_now(),
            }
            context = self.context_store.load()
            history = trim_history(session["messages"], self.settings.max_history_messages)
            payload = build_api_messages(
                system_prompt=context["prompt"],
                history=history,
                current=current,
                image_history_turns=self.settings.image_history_turns,
                image_detail=self.settings.image_detail,
                read_image=lambda image: self.session_store.read_image(session_id, image),
                reference_images=context.get("images") or [],
                read_reference=self.context_store.read_reference,
            )
            result = await self.complete(payload)
            reply, image_prompt = split_image_prompt(result["text"])
            if image_prompt is None and wants_drawing(text):
                image_prompt = fallback_image_prompt(text, reply)
            warning = None
            pictures: list[dict] = []
            if image_prompt and self.generate_image is not None:
                try:
                    pictures.append(await self.generate_image(image_prompt))
                    reply = without_drawing_apology(reply) or "План на рисунке."
                except Exception as exc:
                    warning = str(exc) if isinstance(exc, HttpError) else "Текст готов, но изображение не удалось создать."
                    print(f"Не удалось создать изображение: {type(exc).__name__}: {exc}")

            stored_images: list[dict] = []
            generated_images: list[dict] = []
            try:
                stored_images = self.session_store.write_images(session_id, files)
                generated_images = self.session_store.write_images(session_id, pictures)
                for image in generated_images:
                    image["generated"] = True
                session["messages"].append(
                    {
                        "role": "user",
                        "text": text,
                        "images": stored_images,
                        "createdAt": current["createdAt"],
                    }
                )
                assistant_message = {
                    "role": "assistant",
                    "text": reply,
                    "createdAt": utc_now(),
                }
                if generated_images:
                    assistant_message["images"] = generated_images
                session["messages"].append(assistant_message)
                session["updatedAt"] = utc_now()
                self.session_store.save(session)
            except Exception as exc:
                self.session_store.delete_images(session_id, [*stored_images, *generated_images])
                print(f"Не удалось сохранить сессию {session_id}: {type(exc).__name__}: {exc}")
                return {
                    "sessionId": None if created_new else session_id,
                    "reply": reply,
                    "model": result.get("model"),
                    "usage": result.get("usage"),
                    "images": [],
                    "warning": warning or "Ответ получен, но история на сервере не сохранилась",
                }

        response = {
            "sessionId": session["id"],
            "reply": reply,
            "model": result.get("model"),
            "usage": result.get("usage"),
            "images": _public_images(session["id"], generated_images),
        }
        if warning:
            response["warning"] = warning
        return response

    def get_session(self, session_id: str) -> dict:
        session = self.session_store.get(session_id)
        if session is None:
            raise HttpError(404, "Сессия не найдена")
        return public_session(session)

    async def delete_session(self, session_id: str) -> None:
        self.session_store.validate(session_id)
        async with self.session_store.lock_for(session_id):
            self.session_store.delete(session_id)
