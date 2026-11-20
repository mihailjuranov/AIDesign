from app.config import make_settings
from app.errors import HttpError
from app.session_store import SessionStore


def _store(tmp_path, **overrides):
    settings = make_settings(data_dir=tmp_path, max_stored_messages=4, **overrides)
    return SessionStore(tmp_path, settings), settings


def test_rejects_path_traversal(tmp_path):
    store, _settings = _store(tmp_path)
    try:
        store.get("../secret")
    except HttpError as exc:
        assert exc.status == 400
    else:
        raise AssertionError("ожидался отказ для чужого пути")


def test_save_get_delete_and_prune_images(tmp_path):
    store, _settings = _store(tmp_path)
    session = store.blank("11111111-1111-4111-8111-111111111111")
    kept = store.write_images(session["id"], [{"mime": "image/png", "data": b"png"}])
    dropped = store.write_images(session["id"], [{"mime": "image/jpeg", "data": b"jpg"}])
    for index in range(3):
        session["messages"].append({"role": "user", "text": f"старое {index}", "images": dropped if index == 0 else []})
        session["messages"].append({"role": "assistant", "text": "ответ"})
    session["messages"].append({"role": "user", "text": "новое", "images": kept})
    session["messages"].append({"role": "assistant", "text": "свежий ответ"})
    assert len(session["messages"]) == 8

    store.save(session)
    loaded = store.get(session["id"])
    assert loaded is not None
    assert len(loaded["messages"]) == 4
    assert loaded["messages"][-2]["text"] == "новое"
    assert store.read_image(session["id"], kept[0]) == b"png"
    try:
        store.read_image(session["id"], dropped[0])
    except HttpError as exc:
        assert exc.status == 500
    else:
        raise AssertionError("старое изображение должно быть удалено")

    store.delete(session["id"])
    assert store.get(session["id"]) is None
