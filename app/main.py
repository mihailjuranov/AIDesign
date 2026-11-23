import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.chat_service import ChatService
from app.config import Settings, load_settings
from app.context_store import ContextStore
from app.errors import HttpError
from app.images import ensure_image, image_from_base64
from app.openai_client import OpenAICompleter
from app.rate_limit import RateLimiter
from app.session_store import SessionStore

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app(
    settings: Settings | None = None,
    chat_service: ChatService | None = None,
    context_store: ContextStore | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    context_store = context_store or ContextStore(settings.context_dir)
    if chat_service is None:
        completer = OpenAICompleter(settings)
        chat_service = ChatService(
            context_store=context_store,
            session_store=SessionStore(settings.data_dir, settings),
            complete=completer,
            generate_image=completer.generate_image,
            settings=settings,
        )
    limiter = RateLimiter()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not settings.openai_api_key:
            print("Предупреждение: OPENAI_API_KEY не задан, POST /api/chat будет отвечать 503")
        if not settings.server_api_token:
            print("Предупреждение: SERVER_API_TOKEN не задан, API открыт без авторизации")
        yield

    app = FastAPI(
        title="Ландшафтный дизайн",
        summary="Принимает текст и фотографии участка, отвечает через OpenAI с серверным контекстом.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.chat_service = chat_service
    app.state.context_store = context_store
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HttpError)
    async def http_error_handler(_request: Request, exc: HttpError):
        if exc.status >= 500:
            print(f"Ошибка {exc.status}: {exc}")
        return JSONResponse(status_code=exc.status, content=exc.as_dict())

    @app.exception_handler(Exception)
    async def unhandled_handler(_request: Request, exc: Exception):
        print(f"Необработанная ошибка: {type(exc).__name__}: {exc}")
        return JSONResponse(status_code=500, content={"error": "Внутренняя ошибка сервера"})

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        response = await call_next(request)
        print(f"{request.method} {request.url.path} {response.status_code}")
        return response

    @app.get("/")
    async def home():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

    @app.get("/api/health")
    async def health():
        return {
            "status": "ok",
            "openaiConfigured": bool(settings.openai_api_key),
            "model": settings.openai_model,
            "authRequired": bool(settings.server_api_token),
        }

    @app.get("/api/context")
    async def context(request: Request, full: int = 0):
        _guard(request, settings, limiter, rate_limit=False)
        loaded = context_store.load()
        body = {
            "files": loaded["files"],
            "images": loaded.get("images") or [],
            "characters": loaded["characters"],
        }
        if full:
            body["prompt"] = loaded["prompt"]
        return body

    @app.post("/api/chat")
    async def chat(request: Request):
        """Принимает сообщение и необязательные фотографии.

        JSON: `message`, необязательные `sessionId` и `images`
        (`[{"mime": "image/jpeg", "data": "<base64>"}]`).

        Либо multipart/form-data: поля `message`, `sessionId` и файлы `images`.
        В ответе `reply` — текст модели, `sessionId` — идентификатор диалога на сервере.
        """
        _guard(request, settings, limiter, rate_limit=True)
        message, session_id, images = await _read_chat_request(request, settings)
        return await chat_service.handle_chat(message, session_id, images)

    @app.get("/api/sessions/{session_id}/images/{image_id}")
    async def session_image(session_id: str, image_id: str, request: Request):
        _guard(request, settings, limiter, rate_limit=False)
        data, mime = chat_service.session_store.find_image(session_id, image_id)
        return Response(content=data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: str, request: Request):
        _guard(request, settings, limiter, rate_limit=False)
        return chat_service.get_session(session_id)

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str, request: Request):
        _guard(request, settings, limiter, rate_limit=False)
        await chat_service.delete_session(session_id)
        return {"deleted": True, "sessionId": session_id}

    return app


def _guard(request: Request, settings: Settings, limiter: RateLimiter, *, rate_limit: bool) -> None:
    _authorize(request, settings)
    if rate_limit:
        host = request.client.host if request.client else "unknown"
        limiter.check(host, settings.rate_limit_per_minute)


def _authorize(request: Request, settings: Settings) -> None:
    expected = settings.server_api_token
    if not expected:
        return
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        provided = header[7:].strip()
    else:
        provided = request.headers.get("x-api-key", "").strip()
    expected_bytes = expected.encode("utf-8")
    provided_bytes = provided.encode("utf-8")
    if len(provided_bytes) != len(expected_bytes) or not secrets.compare_digest(provided_bytes, expected_bytes):
        raise HttpError(401, "Неверный или отсутствующий токен")


def _ensure_body_size(request: Request, settings: Settings) -> None:
    raw = request.headers.get("content-length")
    if raw is None:
        return
    try:
        length = int(raw)
    except ValueError as exc:
        raise HttpError(400, "Некорректный заголовок Content-Length") from exc
    allowed = settings.max_image_bytes * max(settings.max_images, 1) + settings.max_message_length + 1_000_000
    if length > allowed:
        raise HttpError(413, "Слишком большой запрос")


async def _read_chat_request(request: Request, settings: Settings) -> tuple[str, str | None, list[dict]]:
    _ensure_body_size(request, settings)
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        return await _from_json(request, settings)
    return await _from_form(request, settings)


async def _from_json(request: Request, settings: Settings) -> tuple[str, str | None, list[dict]]:
    try:
        body = await request.json()
    except Exception as exc:
        raise HttpError(400, "Некорректный JSON") from exc
    if not isinstance(body, dict):
        raise HttpError(400, "JSON должен быть объектом")
    message = body.get("message") or ""
    if not isinstance(message, str):
        raise HttpError(400, "Поле message должно быть строкой")
    session_raw = body.get("sessionId", body.get("session_id"))
    if session_raw is None:
        session_id = None
    elif isinstance(session_raw, str):
        session_id = session_raw.strip() or None
    else:
        raise HttpError(400, "Поле sessionId должно быть строкой")

    raw_images = body.get("images") or []
    if not isinstance(raw_images, list):
        raise HttpError(400, "Поле images должно быть массивом")
    if len(raw_images) > settings.max_images:
        raise HttpError(400, "Слишком много изображений")
    images = []
    for item in raw_images:
        if not isinstance(item, dict):
            raise HttpError(400, "Элемент images должен быть объектом")
        images.append(
            image_from_base64(
                item.get("mime") or item.get("mediaType"),
                item.get("data") or "",
                settings.max_image_bytes,
            )
        )
    return message, session_id, images


async def _from_form(request: Request, settings: Settings) -> tuple[str, str | None, list[dict]]:
    try:
        form = await request.form()
    except Exception as exc:
        raise HttpError(400, "Некорректная форма запроса") from exc
    try:
        message = _form_text(form, "message")
        session_id = _form_text(form, "sessionId", "session_id").strip() or None
        uploads = [item for item in [*form.getlist("images"), *form.getlist("image")] if hasattr(item, "read")]
        if len(uploads) > settings.max_images:
            raise HttpError(400, "Слишком много изображений")
        images = []
        for upload in uploads:
            data = await upload.read(settings.max_image_bytes + 1)
            images.append(ensure_image(getattr(upload, "content_type", None), data, settings.max_image_bytes))
        return message, session_id, images
    finally:
        await form.close()


def _form_text(form, *names: str) -> str:
    for name in names:
        value = form.get(name)
        if value is None or hasattr(value, "read"):
            continue
        return str(value)
    return ""


app = create_app()


def main() -> None:
    import uvicorn

    settings = app.state.settings
    print(f"Сервер: http://{settings.host}:{settings.port}")
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=os.getenv("RELOAD") == "1",
    )
