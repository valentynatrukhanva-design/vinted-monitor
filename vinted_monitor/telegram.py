"""Telegram Bot API: one forum topic per brand, photo albums with the card text."""
from __future__ import annotations

import json
import time
from contextlib import ExitStack
from pathlib import Path

from .card import Card, fit_caption

CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096
ALBUM_LIMIT = 10
SYSTEM_TOPIC = "⚙️ System"


class TelegramError(RuntimeError):
    pass


class ThreadNotFound(TelegramError):
    pass


class PartialPost(TelegramError):
    """Photos were posted but the follow-up text was not."""


def brand_key(name: str) -> str:
    return " ".join(name.split()).casefold()


class Telegram:
    def __init__(self, token: str, chat_id: str, store, session, sleep=time.sleep) -> None:
        self.base = f"https://api.telegram.org/bot{token}/"
        self.chat_id = chat_id
        self.store = store
        self.session = session
        self.sleep = sleep

    def _call(self, method: str, data: dict, files: dict | None = None) -> dict:
        for _ in range(5):
            r = self.session.post(self.base + method, data=data, files=files, timeout=120)
            try:
                body = r.json()
            except ValueError:
                body = {}
            if r.status_code == 429:
                self.sleep(int((body.get("parameters") or {}).get("retry_after", 5)) + 1)
                if files:
                    for f in files.values():
                        f.seek(0)
                continue
            if body.get("ok"):
                return body.get("result") or {}
            desc = str(body.get("description") or f"HTTP {r.status_code}")
            if "thread not found" in desc.casefold():
                raise ThreadNotFound(desc)
            raise TelegramError(f"{method}: {desc}")
        raise TelegramError(f"{method}: still rate-limited")

    def thread_for(self, brand: str) -> int:
        key = brand_key(brand)
        existing = self.store.topic_id(key)
        if existing is not None:
            return existing
        result = self._call("createForumTopic", {"chat_id": self.chat_id, "name": " ".join(brand.split())[:128]})
        thread = int(result["message_thread_id"])
        self.store.set_topic(key, thread)
        return thread

    def _send(self, thread: int, text: str, photos: list[Path], code_len: int = 0, footer: str = "") -> None:
        """Photos as an album with the text as caption (or a message after it).

        code_len: the first code_len characters are shown as a Telegram code block (tap to copy).
        footer: a short extra message after the card (Vinted price and link).
        """
        photos = photos[:ALBUM_LIMIT]
        caption = text if len(text) <= CAPTION_LIMIT else None
        base = {"chat_id": self.chat_id, "message_thread_id": thread}
        entities = json.dumps([{"type": "pre", "offset": 0, "length": utf16_len(text[:code_len])}]) if code_len else None
        if len(photos) == 1:
            with open(photos[0], "rb") as f:
                data = dict(base)
                if caption:
                    data["caption"] = caption
                    if entities:
                        data["caption_entities"] = entities
                self._call("sendPhoto", data, {"photo": f})
        elif photos:
            with ExitStack() as stack:
                files, media = {}, []
                for i, p in enumerate(photos):
                    files[f"p{i}"] = stack.enter_context(open(p, "rb"))
                    item = {"type": "photo", "media": f"attach://p{i}"}
                    if i == 0 and caption:
                        item["caption"] = caption
                        if code_len:
                            item["caption_entities"] = [{"type": "pre", "offset": 0,
                                                         "length": utf16_len(text[:code_len])}]
                    media.append(item)
                self._call("sendMediaGroup", dict(base, media=json.dumps(media)), files)
        follow = []
        if not photos or caption is None:
            msg = dict(base, text=text, disable_web_page_preview=True)
            if entities:
                msg["entities"] = entities
            follow.append(msg)
        if footer:
            follow.append(dict(base, text=footer, disable_web_page_preview=True, disable_notification=True))
        for i, msg in enumerate(follow):
            try:
                self._call("sendMessage", msg)
            except TelegramError as exc:
                if photos or i > 0:
                    raise PartialPost(str(exc)) from exc
                raise

    def _send_to(self, name: str, text: str, photos: list[Path], **kw) -> None:
        try:
            self._send(self.thread_for(name), text, photos, **kw)
        except ThreadNotFound:
            self.store.forget_topic(brand_key(name))  # topic was deleted in Telegram
            self._send(self.thread_for(name), text, photos, **kw)

    def post(self, brand: str, card: Card, photos: list[Path]) -> None:
        """The whole card as one message: photos + caption (or one text message without photos)."""
        card = fit_caption(card, CAPTION_LIMIT if photos else MESSAGE_LIMIT)
        self._send_to(brand or "Other", card.caption(), photos, code_len=len(card.text()))

    def notice(self, text: str) -> None:
        self._send_to(SYSTEM_TOPIC, text, [])

    def warn(self, text: str) -> None:
        self._send_to(SYSTEM_TOPIC, f"⚠️ {text}", [])


def utf16_len(text: str) -> int:
    """Telegram counts entity offsets in UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2
