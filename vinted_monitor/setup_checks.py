"""Checks behind the setup wizard's «Проверить» buttons. Messages are short and in Russian."""
from __future__ import annotations

import re
from dataclasses import dataclass

TG = "https://api.telegram.org/bot{token}/{method}"


class SetupError(Exception):
    pass


@dataclass
class Group:
    id: str
    title: str
    is_forum: bool


def _tg(session, token: str, method: str, params: dict | None = None) -> dict:
    try:
        r = session.get(TG.format(token=token, method=method), params=params, timeout=20)
    except Exception as exc:
        raise SetupError("Нет связи с Telegram. Проверьте интернет.") from exc
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code in (401, 404):
        raise SetupError("Токен не подходит. Скопируйте его из @BotFather ещё раз.")
    if not body.get("ok"):
        raise SetupError(f"Telegram: {body.get('description') or r.status_code}")
    return body.get("result")


def check_token(session, token: str) -> tuple[int, str]:
    token = token.strip()
    if not re.fullmatch(r"\d+:[\w-]{20,}", token) and not re.fullmatch(r"\d+:[\w-]+", token):
        raise SetupError("Токен выглядит так: 123456:ABC… Скопируйте его из @BotFather.")
    me = _tg(session, token, "getMe")
    return int(me["id"]), str(me.get("username") or "")


def find_groups(session, token: str) -> list[Group]:
    updates = _tg(session, token.strip(), "getUpdates") or []
    found: dict[str, Group] = {}
    for upd in updates:
        for key in ("message", "my_chat_member", "chat_member", "edited_message"):
            chat = (upd.get(key) or {}).get("chat")
            if chat and chat.get("type") in ("group", "supergroup"):
                cid = str(chat["id"])
                found[cid] = Group(cid, str(chat.get("title") or cid), bool(chat.get("is_forum")))
    return list(found.values())


def check_admin(session, token: str, chat_id: str, bot_id: int) -> None:
    chat = _tg(session, token, "getChat", {"chat_id": chat_id})
    if not chat.get("is_forum"):
        raise SetupError("В группе не включены Темы: Настройки группы → Темы.")
    member = _tg(session, token, "getChatMember", {"chat_id": chat_id, "user_id": bot_id})
    if member.get("status") not in ("administrator", "creator"):
        raise SetupError("Бот не администратор. Сделайте его админом группы.")
    if member.get("status") == "administrator" and not member.get("can_manage_topics"):
        raise SetupError("Дайте боту право «Управление темами».")


def check_deepl(session, key: str) -> int:
    key = key.strip()
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    try:
        r = session.get(f"https://{host}/v2/usage", headers={"Authorization": f"DeepL-Auth-Key {key}"}, timeout=20)
    except Exception as exc:
        raise SetupError("Нет связи с DeepL. Проверьте интернет.") from exc
    if r.status_code != 200:
        raise SetupError("Ключ DeepL не подходит. Скопируйте его из вкладки API Keys.")
    data = r.json()
    return int(data.get("character_limit", 0)) - int(data.get("character_count", 0))


def check_gemini(session, key: str) -> str:
    """Returns the model that will write the cards."""
    from .ai_writer import FALLBACK_MODELS, GeminiWriter, WriterError
    key = key.strip()
    if len(key) < 20:
        raise SetupError("Ключ Gemini слишком короткий. Скопируйте его целиком кнопкой «Copy key» в aistudio.google.com.")
    try:
        models = GeminiWriter(key, session, "").models()
    except WriterError as exc:
        raise SetupError(str(exc)) from exc
    except Exception as exc:
        raise SetupError("Нет связи с Gemini. Проверьте интернет.") from exc
    if models == FALLBACK_MODELS:
        raise SetupError("Gemini не ответил списком моделей. Проверьте ключ и попробуйте ещё раз.")
    return models[0]
