import json
from pathlib import Path

from app.errors import HttpError

_KNOWLEDGE_SUFFIXES = {".md", ".jsonl"}
_IMAGE_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


class ContextStore:
    """Собирает системный промпт из context/system.md и context/knowledge/*.md, *.jsonl."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self._signature: str | None = None
        self._cached: dict | None = None

    def load(self) -> dict:
        system_path = self.directory / "system.md"
        if not system_path.is_file():
            raise HttpError(500, "На сервере нет файла контекста context/system.md")

        files = [system_path]
        knowledge_dir = self.directory / "knowledge"
        if knowledge_dir.is_dir():
            files.extend(
                sorted(
                    path
                    for path in knowledge_dir.iterdir()
                    if path.is_file() and path.suffix.lower() in _KNOWLEDGE_SUFFIXES
                )
            )
        images = _reference_paths(self.directory)

        signature = self._signature_for([*files, *images])
        if signature == self._signature and self._cached is not None:
            return self._cached

        system_text = system_path.read_text(encoding="utf-8-sig").strip()
        chunks = [system_text]
        meta = [{"name": "system.md", "characters": len(system_text)}]
        for path in files[1:]:
            text = _read_knowledge(path)
            relative = f"knowledge/{path.name}"
            chunks.append(f"## Источник: {relative}\n\n{text}")
            meta.append({"name": relative, "characters": len(text)})

        prompt = "\n\n".join(chunks)
        image_meta = [
            {
                "name": f"knowledge/references/{path.name}",
                "mime": _IMAGE_MIME[path.suffix.lower()],
                "bytes": path.stat().st_size,
            }
            for path in images
        ]
        loaded = {
            "prompt": prompt,
            "files": meta,
            "characters": len(prompt),
            "images": image_meta,
        }
        self._signature = signature
        self._cached = loaded
        print(f"Контекст загружен: {len(meta)} файлов, {len(prompt)} символов")
        if len(prompt) > 200_000:
            print("Предупреждение: база знаний большая и целиком уходит в каждый запрос")
        return loaded

    def read_reference(self, name: str) -> bytes:
        root = (self.directory / "knowledge" / "references").resolve()
        path = (self.directory / name).resolve()
        if root not in path.parents or not path.is_file():
            raise HttpError(500, "Эталонное изображение недоступно")
        return path.read_bytes()

    @staticmethod
    def _signature_for(files: list[Path]) -> str:
        parts = []
        for path in files:
            stat = path.stat()
            parts.append(f"{path}:{stat.st_mtime_ns}:{stat.st_size}")
        return "|".join(parts)


def _reference_paths(directory: Path) -> list[Path]:
    folder = directory / "knowledge" / "references"
    if not folder.is_dir():
        return []
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in _IMAGE_MIME
    )


def _read_knowledge(path: Path) -> str:
    if path.suffix.lower() == ".jsonl":
        return _read_jsonl(path)
    return path.read_text(encoding="utf-8-sig").strip()


def _read_jsonl(path: Path) -> str:
    blocks = [
        "Примеры авторского стиля и согласованные решения конкретных участков. "
        "Заметки задают границы примера: размеры, этап и исключения нельзя переносить на другой участок без прямого запроса. "
        "Английское описание изображения — ориентир подачи, когда пользователь просит картинку по этому проекту."
    ]
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise HttpError(500, f"Некорректный JSON в {path.name}, строка {number}") from exc
        if not isinstance(item, dict):
            raise HttpError(500, f"Строка {number} в {path.name} должна быть объектом")
        parts = [f"### Пример {number}"]
        request = str(item.get("user_request_ru") or "").strip()
        notes = str(item.get("design_notes") or "").strip()
        image_prompt = str(item.get("flux_prompt_en") or "").strip()
        if request:
            parts.append(f"Запрос: {request}")
        if notes:
            parts.append(f"Заметки: {notes}")
        if image_prompt:
            parts.append(f"Описание изображения: {image_prompt}")
        blocks.append("\n\n".join(parts))
    return "\n\n".join(blocks)
