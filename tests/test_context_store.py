from app.config import ROOT
from app.context_store import ContextStore
from app.errors import HttpError


def test_shipped_context_includes_knowledge():
    loaded = ContextStore(ROOT / "context").load()
    names = [item["name"] for item in loaded["files"]]
    assert names[0] == "system.md"
    assert "knowledge/01-principles.md" in names
    assert "knowledge/04-ilyasova-dovletyarova-2008.md" in names
    assert "knowledge/05-reference-boards.md" in names
    assert "knowledge/06-svod-pravil-2026-11-23.md" in names
    assert "knowledge/07-plan-check-buildings-paths.md" in names
    assert "knowledge/08-five-variants-errors.md" in names
    assert "knowledge/09-five-variants-prompt.md" in names
    assert "knowledge/10-house29-components.md" in names
    assert "Участок в деталях" in loaded["prompt"]
    assert "HOUSE_29_ROOT" in loaded["prompt"]
    assert "9,1 м — проектный размер для этой посадки" in loaded["prompt"]
    assert "Отмостка жилого дома по умолчанию 1,2 м" in loaded["prompt"]
    assert "пять разных исправленных проектов" in loaded["prompt"]
    assert "Зонирование участка" in loaded["prompt"]
    assert "ландшафтный дизайнер" in loaded["prompt"]
    assert "Ильясова" in loaded["prompt"]
    assert "Цветущий бор" in loaded["prompt"]
    image_names = [item["name"] for item in loaded["images"]]
    assert "knowledge/references/03-aleksandra-plan.jpg" in image_names
    assert "knowledge/references/06-tikhaya-zavod.jpg" in image_names
    assert "knowledge/references/08-variant-01.jpg" in image_names
    assert "knowledge/references/08-variant-05.jpg" in image_names
    assert "knowledge/references/10-house29-siting-01.jpg" in image_names
    assert "knowledge/references/10-house29-twilight-pines.jpg" in image_names
    assert "knowledge/references/10-house29-walk-markup.jpg" in image_names
    assert len(image_names) == 31


def test_context_reloads_when_file_changes(tmp_path):
    (tmp_path / "system.md").write_text("Роль дизайнера.", encoding="utf-8")
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    article = knowledge / "note.md"
    article.write_text("Первая версия.", encoding="utf-8")

    store = ContextStore(tmp_path)
    first = store.load()
    assert "Первая версия." in first["prompt"]

    article.write_text("Первая версия.\n\nМАРКЕР_ОБНОВЛЕНИЯ", encoding="utf-8")
    second = store.load()
    assert "МАРКЕР_ОБНОВЛЕНИЯ" in second["prompt"]
    assert second["characters"] > first["characters"]


def test_jsonl_examples_join_the_context(tmp_path):
    (tmp_path / "system.md").write_text("Роль дизайнера.", encoding="utf-8")
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    (knowledge / "examples.jsonl").write_text(
        '{"user_request_ru":"Дом слева","flux_prompt_en":"Top-down plan","design_notes":"Пример 01. Участок 33 × 35 м."}\n',
        encoding="utf-8",
    )
    loaded = ContextStore(tmp_path).load()
    assert "knowledge/examples.jsonl" in [item["name"] for item in loaded["files"]]
    assert "Дом слева" in loaded["prompt"]
    assert "33 × 35 м" in loaded["prompt"]
    assert "Top-down plan" in loaded["prompt"]


def test_missing_system_file(tmp_path):
    try:
        ContextStore(tmp_path).load()
    except HttpError as exc:
        assert exc.status == 500
    else:
        raise AssertionError("ожидалась ошибка отсутствия system.md")
