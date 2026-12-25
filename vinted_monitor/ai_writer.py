"""Listing text written by Google Gemini (free tier) from the user's prompt and the item photos.

The AI writes the title and the two paragraphs. Price, the currency warning and the
Vinted link are always computed by code (card.finish_card), and the brand is stripped
once more as a safety net.
"""
from __future__ import annotations

import base64
import random
from dataclasses import replace
import io
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .card import Card, drop_new_words, finish_card, scrub_new_claims, strip_brand
from .listing import Listing

log = logging.getLogger("vinted_monitor")

API = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest"]
SKIP_WORDS = ("pro", "ultra", "preview", "exp", "tts", "image", "live", "embedding", "audio", "thinking",
              "learnlm", "gemma", "nano", "vision", "aqa", "native", "computer", "robotics", "latest")
MAX_PHOTOS = 6
PHOTO_SIDE = 1024
CONDITION_LABELS = {
    "new_with_tags": "Very good", "new_without_tags": "Very good", "very_good": "Very good",   # never «new»
    "good": "Good", "satisfactory": "Satisfactory",
}
EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0001F1E6-\U0001F1FF‍]")
LABEL = re.compile(r"^\s*(title|description|condition|price|paragraph \d)\s*:\s*", re.I)
PRICE_LINE = re.compile(r"^\s*(price\s*:\s*)?\$\s*\d")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")


RECENT = 10
STYLING = re.compile(r"\b(pair|style|wear|layer|dress it|throw it on|team it|perfect for|great for)\b", re.I)
FOCUS = (
    "the color (how rich or faded it is)", "the fabric surface (pilling, softness, sheen)",
    "the seams and stitching", "the buttons, zipper or other hardware", "the shape and stretch",
    "the print, embroidery or other details", "the lining or inside", "the cuffs, hem or collar",
    "the soles and uppers (for shoes)", "how clean and fresh it looks overall",
)


def _load_recent(path: Path | None) -> dict:
    data = {"conditions": [], "openings": [], "cond_openers": [], "styling": []}
    if path and path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            for key in data:
                data[key] = [str(x) for x in loaded.get(key, [])][-RECENT:]
        except (OSError, ValueError, AttributeError):
            pass
    return data


class WriterError(Exception):
    """A problem the user has to fix (e.g. a wrong key)."""


def pick_models(data: dict) -> list[str]:
    """Usable text models, newest generation first; within a generation Flash before Flash-Lite.

    Names change between generations (gemini-3.8-flash, gemini-4-hydrogen …), so any
    gemini-* text model is accepted except paid/special families. Models without free
    quota are dropped at run time (see GeminiWriter.write).
    """
    found = []
    for m in data.get("models") or []:
        name = str(m.get("name", "")).removeprefix("models/")
        if not name.startswith("gemini-") or "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        words = re.split(r"[-.]", name.removeprefix("gemini-"))
        if any(w in SKIP_WORDS for w in words):
            continue
        m_ver = re.match(r"gemini-(\d+(?:\.\d+)?)", name)
        version = tuple(int(x) for x in m_ver.group(1).split(".")) if m_ver else (0,)
        found.append(((tuple(-v for v in version), "lite" in words, name), name))
    return [name for _, name in sorted(found)]


MODES = ("auto", "main", "lite")


def filter_mode(models: list[str], mode: str) -> list[str]:
    """auto: main models, then Lite · main: only main models · lite: only Lite models."""
    if mode == "main":
        return [m for m in models if "lite" not in m]
    if mode == "lite":
        return [m for m in models if "lite" in m]
    return list(models)


OSNOVY_RULES = """PROGRAM RULES (they override the format above):
- No price: do NOT write any price line, "$" amount or currency/conversion note (the price is added by hand later).
- "New with tags" / "New without tags" (10/10) may be used only if the photos show no defects at all.
  If anything is visible (pilling, stains, snags, marks, worn edges, fading), rate the actual condition
  (9/10 or lower) and mention that defect honestly."""


def item_text(l: Listing, style: str = "progrev") -> str:
    if style == "osnovy":
        labels = {"new_with_tags": "New with tags", "new_without_tags": "New without tags",
                  "very_good": "Very good", "good": "Good", "satisfactory": "Satisfactory"}
        return "\n".join([
            f"Site: Vinted ({l.domain.removeprefix('www.')})",
            f"Category: {l.category or 'unknown'}",
            f"Title: {l.title}",
            f"Brand: {l.brand or 'unknown'}",
            f"Size field: {l.size or 'not given'}",
            f"Condition: {labels.get(l.condition or '', 'not given')}",
            f"Colour: {l.color or 'not given'}",
            "Seller description:",
            l.description.strip() or "(none)",
            "",
            OSNOVY_RULES,
        ])
    lines = [
        f"Site: Vinted ({l.domain.removeprefix('www.')})",
        f"Category: {l.category or 'unknown'}",
        f"Title: {l.title}",
        f"Brand (never write it): {l.brand or 'unknown'}",
        f"Size field: {l.size or 'not given'}",
        f"Condition: {CONDITION_LABELS.get(l.condition or '', 'not given')}",
        f"Colour: {l.color or 'not given'}",
        f"Price: {l.price_eur:.2f} {l.currency} (item price without the buyer fee)",
        "Seller description:",
        l.description.strip() or "(none)",
    ]
    return "\n".join(lines)


def _clean(line: str) -> str:
    line = EMOJI.sub("", line)
    line = LABEL.sub("", line)
    return re.sub(r"[ \t]{2,}", " ", line).strip()


def _parse_osnovy(blocks: list[str], l: Listing) -> Card:
    title, paragraph = blocks[0], blocks[1]
    measurements = next((b for b in blocks[2:] if b.lower().startswith("measurements")), "")
    body = paragraph + (f"\n\n{measurements}" if measurements else "")
    return finish_card(l, title, body, style="osnovy")


def parse_listing(text: str, l: Listing, style: str = "progrev") -> Card:
    """AI reply → Card. Raises ValueError when the reply is not a listing."""
    fenced = re.search(r"```[a-zA-Z]*\n?(.*?)```", text, re.S)
    body = fenced.group(1) if fenced else text
    blocks = [b.strip() for b in re.split(r"\n\s*\n", body.replace("\r", "")) if b.strip()]
    blocks = [b for b in blocks if not PRICE_LINE.match(b) and not CYRILLIC.search(b)]
    blocks = [" ".join(_clean(x) for x in b.splitlines() if _clean(x)) for b in blocks]
    blocks = [b for b in blocks if b]
    if style == "osnovy":
        if len(blocks) < 2 or len(blocks[0]) > 140 or len(blocks[1]) < 10:
            raise ValueError("not a listing")
        return _parse_osnovy(blocks, l)
    if len(blocks) < 3 or len(blocks[0]) > 120 or len(blocks[1]) < 10:
        raise ValueError("not a listing")
    title = drop_new_words(strip_brand(blocks[0], l.brand) if l.brand else blocks[0])
    paragraphs = [strip_brand(b, l.brand) if l.brand else b for b in blocks[1:3]]
    paragraphs[0] = drop_new_words(paragraphs[0])
    paragraphs[1] = scrub_new_claims(paragraphs[1], plural=paragraphs[1].startswith("They"))
    return finish_card(l, title, "\n\n".join(paragraphs))


def _jpeg_b64(path: Path) -> str | None:
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
    except Exception:
        return None
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _retry_seconds(body: dict) -> float | None:
    for d in (body.get("error") or {}).get("details") or []:
        delay = d.get("retryDelay")
        if delay:
            m = re.match(r"([\d.]+)s", str(delay))
            if m:
                return float(m.group(1))
    return None


class GeminiWriter:
    def __init__(self, api_key: str, session, prompt: str, sleep=time.sleep, clock=time.time,
                 min_interval: float = 7.0, mode: str = "auto", memory: Path | None = None,
                 rng: random.Random | None = None, style: str = "progrev") -> None:
        self.style = style
        self.memory = Path(memory) if memory else None   # recent texts, so new cards are worded differently
        self.rng = rng or random.Random()
        self.recent = _load_recent(self.memory)
        self.mode = mode if mode in MODES else "auto"
        self.key = api_key.strip()
        self.session = session
        self.prompt = prompt
        self.sleep = sleep
        self.clock = clock
        self.min_interval = min_interval     # free tier allows only a few requests a minute
        self._models: list[str] | None = None
        self._exhausted: dict[str, str] = {}  # model -> UTC day its daily quota ran out
        self._last_call = 0.0
        self.last_error: str | None = None    # shown to the user when the template had to be used

    def _headers(self) -> dict:
        return {"x-goog-api-key": self.key, "Content-Type": "application/json"}

    def models(self) -> list[str]:
        if self._models is None:
            r = self.session.get(f"{API}/models", params={"pageSize": 200}, headers=self._headers(), timeout=30)
            if r.status_code in (400, 401, 403):
                raise WriterError("Ключ Gemini не подходит. Скопируйте его в aistudio.google.com → Get API key.")
            try:
                picked = pick_models(r.json()) if r.status_code == 200 else []
            except ValueError:
                picked = []
            self._models = filter_mode(picked or list(FALLBACK_MODELS), self.mode)
        return self._models

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m-%d")

    def _pace(self) -> None:
        wait = self.min_interval - (self.clock() - self._last_call)
        if self._last_call and wait > 0:
            self.sleep(wait)
        self._last_call = self.clock()

    def _variety(self) -> str:
        lines = ["", "STYLE VARIETY (important):"]
        if self.recent["conditions"]:
            lines.append("These condition paragraphs were already used in recent listings. Write paragraph 2 "
                         "with clearly different wording and sentence structure, never copy them:")
            lines += [f"- {c}" for c in self.recent["conditions"]]
        if self.recent["openings"]:
            lines.append("Recent listings started paragraph 1 like this, so start it differently:")
            lines += [f"- {o}" for o in self.recent["openings"]]
        if self.recent["cond_openers"]:
            lines.append("Recent opening sentences of paragraph 2 (use a different wording with the same meaning):")
            lines += [f"- {o}" for o in self.recent["cond_openers"]]
        if self.recent["styling"]:
            lines.append("Recent styling sentences (suggest different ideas and start the sentence differently):")
            lines += [f"- {o}" for o in self.recent["styling"]]
        lines.append(f"For this listing, open the specifics of paragraph 2 with {self.rng.choice(FOCUS)} "
                     "if it is visible in the photos or stated by the seller; never invent details.")
        return "\n".join(lines)

    def _remember(self, card: Card) -> None:
        first, _, cond = card.body.partition("\n\n")
        if self.style == "osnovy":
            cond = ""   # one paragraph; the second block is measurements
        opening = " ".join(first.split()[:8])
        sentences = re.split(r"(?<=[.!?])\s+", first.strip())
        styling = next((x for x in sentences if STYLING.search(x)), "")
        cond_opener = re.split(r"(?<=[.!?])\s+", cond.strip())[0] if cond.strip() else ""
        for key, value in (("conditions", cond.strip()), ("openings", opening),
                           ("cond_openers", cond_opener), ("styling", styling)):
            if value:
                self.recent[key] = (self.recent[key] + [value])[-RECENT:]
        if self.memory:
            try:
                self.memory.write_text(json.dumps(self.recent, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                pass

    def _body(self, l: Listing, photos: list[Path]) -> dict:
        parts: list[dict] = [{"text": item_text(l, self.style) + "\n" + self._variety()}]
        for p in photos[:MAX_PHOTOS]:
            data = _jpeg_b64(p)
            if data:
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": data}})
        return {
            "system_instruction": {"parts": [{"text": self.prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 1.0, "maxOutputTokens": 8192},
        }

    def write(self, l: Listing, photos: list[Path]) -> Card | None:
        """A finished card, or None when every model's free quota for today is used up."""
        body = self._body(l, photos)
        today = self._today()
        for model in list(self.models()):
            if self._exhausted.get(model) == today:
                continue
            for attempt in range(2):
                self._pace()
                try:
                    r = self.session.post(f"{API}/models/{model}:generateContent", headers=self._headers(),
                                          json=body, timeout=60)
                except Exception as exc:
                    log.warning("Gemini %s: %s", model, exc)
                    self.last_error = f"{model}: нет связи ({exc})"
                    break
                try:
                    data = r.json()
                except ValueError:
                    data = {}
                if r.status_code == 200:
                    text = "".join(p.get("text", "") for c in data.get("candidates") or []
                                   for p in (c.get("content") or {}).get("parts") or [] if not p.get("thought"))
                    try:
                        card = parse_listing(text, l, self.style)
                        self._remember(card)
                        return replace(card, footer=f"{card.footer} · {model}")  # who wrote it
                    except ValueError:
                        log.warning("Gemini %s: unexpected reply: %.200s", model, text)
                        self.last_error = f"{model}: ответ не похож на карточку: {text[:120]!r}"
                        break
                message = json.dumps(data.get("error") or {})
                if r.status_code == 429:
                    if "PerDay" in message or "per day" in message.lower() or "limit: 0" in message:
                        self._exhausted[model] = today
                        break
                    if attempt == 0:
                        self.sleep(min(_retry_seconds(data) or 30, 90))
                        continue
                    break
                if r.status_code in (400, 401) and ("API_KEY_INVALID" in message or "key not valid" in message.lower()):
                    raise WriterError("Ключ Gemini не подходит. Скопируйте его в aistudio.google.com → Get API key.")
                if r.status_code in (403, 404):  # no access to this model (paid) or it was retired
                    self._models = [m for m in self.models() if m != model]
                log.warning("Gemini %s: HTTP %s %.200s", model, r.status_code, message)
                self.last_error = f"{model}: HTTP {r.status_code} {message[:200]}"
                break
        if not self.models():
            self.last_error = {"lite": "для этого ключа нет модели Lite — выберите «Авто» или «Основная»",
                               "main": "для этого ключа нет основной модели — выберите «Авто» или «Lite»",
                               }.get(self.mode, "нет доступных бесплатных моделей Gemini для этого ключа")
        return None

    def quota_used_up(self) -> bool:
        today = self._today()
        return bool(self._models) and all(self._exhausted.get(m) == today for m in self._models)
