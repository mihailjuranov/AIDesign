import re

_DRAWING = re.compile(
    r"(нарис|рисун|изобрази|картин|схем|черт[её]ж|генплан|визуализ|эскиз|отрисуй|покажи\s+план|план\s+участ)",
    re.IGNORECASE,
)
_PROMPT_BLOCK = re.compile(r"```image-prompt\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_APOLOGY = re.compile(
    r"[^.!\n]*не могу создать (?:графическое )?изображени[ея][^.!\n]*[.!]?\s*",
    re.IGNORECASE,
)


def wants_drawing(text: str) -> bool:
    return _DRAWING.search(text or "") is not None


def split_image_prompt(text: str) -> tuple[str, str | None]:
    match = _PROMPT_BLOCK.search(text or "")
    if match is None:
        return (text or "").strip(), None
    prompt = match.group(1).strip()
    visible = f"{text[: match.start()]}{text[match.end() :]}".strip()
    visible = re.sub(
        r"\n+\s*(?:теперь\s+)?(?:блок\s+с\s+)?описани\w*\s+изображени\w*\s*:?\s*$",
        "",
        visible,
        flags=re.IGNORECASE,
    ).strip()
    return visible, prompt or None


def fallback_image_prompt(user_text: str, reply: str) -> str:
    return (
        "Top-down landscape architecture site plan, clean colored drawing on a white background, "
        "north arrow, paths, buildings, beds and trees, short Russian labels, no people. "
        f"Client request: {(user_text or '').strip()[:1200]}. "
        f"Design decisions: {(reply or '').strip()[:1800]}"
    )


def without_drawing_apology(text: str) -> str:
    return _APOLOGY.sub("", text or "").strip()
