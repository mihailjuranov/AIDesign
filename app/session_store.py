import asyncio
import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.errors import HttpError
from app.images import extension_for

UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
FILENAME_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(jpg|png|webp|gif)$",
    re.IGNORECASE,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def public_session(session: dict) -> dict:
    messages = []
    for message in session["messages"]:
        item = {
            "role": message["role"],
            "text": message.get("text") or "",
            "createdAt": message.get("createdAt"),
        }
        images = message.get("images") or []
        if images:
            item["images"] = [
                {
                    "id": image["id"],
                    "mime": image["mime"],
                    "generated": bool(image.get("generated")),
                    "url": f"/api/sessions/{session['id']}/images/{image['id']}",
                }
                for image in images
            ]
        messages.append(item)
    return {
        "id": session["id"],
        "createdAt": session["createdAt"],
        "updatedAt": session["updatedAt"],
        "messages": messages,
    }


class SessionStore:
    def __init__(self, data_dir: Path, settings: Settings):
        self.root = Path(data_dir) / "sessions"
        self.settings = settings
        self._locks: dict[str, asyncio.Lock] = {}

    def validate(self, session_id: str) -> None:
        if not isinstance(session_id, str) or UUID_RE.fullmatch(session_id) is None:
            raise HttpError(400, "Некорректный идентификатор сессии")

    def lock_for(self, session_id: str) -> asyncio.Lock:
        self.validate(session_id)
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock

    def blank(self, session_id: str) -> dict:
        self.validate(session_id)
        now = utc_now()
        return {"id": session_id, "createdAt": now, "updatedAt": now, "messages": []}

    def get(self, session_id: str) -> dict | None:
        path = self._session_path(session_id)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, session: dict) -> None:
        removed_images = self._detach_overflow(session)
        path = self._session_path(session["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
        for image in removed_images:
            self._unlink_image(session["id"], image)

    def delete(self, session_id: str) -> None:
        directory = self._session_dir(session_id)
        if not directory.exists():
            raise HttpError(404, "Сессия не найдена")
        shutil.rmtree(directory)

    def write_images(self, session_id: str, images: list[dict]) -> list[dict]:
        if not images:
            return []
        directory = self._images_dir(session_id)
        directory.mkdir(parents=True, exist_ok=True)
        stored = []
        try:
            for image in images:
                image_id = str(uuid.uuid4())
                filename = f"{image_id}{extension_for(image['mime'])}"
                (directory / filename).write_bytes(image["data"])
                stored.append({"id": image_id, "mime": image["mime"], "filename": filename})
        except Exception:
            for image in stored:
                self._unlink_image(session_id, image)
            raise
        return stored

    def delete_images(self, session_id: str, images: list[dict]) -> None:
        for image in images:
            self._unlink_image(session_id, image)
        directory = self._images_dir(session_id)
        self._remove_if_empty(directory)
        self._remove_if_empty(directory.parent)

    def find_image(self, session_id: str, image_id: str) -> tuple[bytes, str]:
        if UUID_RE.fullmatch(image_id or "") is None:
            raise HttpError(400, "Некорректный идентификатор изображения")
        session = self.get(session_id)
        if session is None:
            raise HttpError(404, "Сессия не найдена")
        for message in session["messages"]:
            for image in message.get("images") or []:
                if image.get("id") == image_id:
                    return self.read_image(session_id, image), image["mime"]
        raise HttpError(404, "Изображение не найдено")

    def read_image(self, session_id: str, image: dict) -> bytes:
        filename = image.get("filename") or ""
        if FILENAME_RE.fullmatch(filename) is None:
            raise HttpError(500, "Повреждена запись изображения в сессии")
        path = self._images_dir(session_id) / filename
        if not path.is_file():
            raise HttpError(500, "Файл изображения сессии не найден")
        return path.read_bytes()

    def _detach_overflow(self, session: dict) -> list[dict]:
        limit = self.settings.max_stored_messages
        messages = session["messages"]
        if limit <= 0 or len(messages) <= limit:
            return []
        overflow = len(messages) - limit
        removed = messages[:overflow]
        del messages[:overflow]
        images = []
        for message in removed:
            images.extend(message.get("images") or [])
        return images

    def _unlink_image(self, session_id: str, image: dict) -> None:
        filename = image.get("filename") or ""
        if FILENAME_RE.fullmatch(filename) is None:
            return
        path = self._images_dir(session_id) / filename
        try:
            path.unlink()
        except FileNotFoundError:
            return

    def _session_dir(self, session_id: str) -> Path:
        self.validate(session_id)
        return self.root / session_id

    def _session_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "session.json"

    def _images_dir(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "images"

    @staticmethod
    def _remove_if_empty(directory: Path) -> None:
        try:
            directory.rmdir()
        except OSError:
            return
