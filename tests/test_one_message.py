import json
import random

from vinted_monitor.card import Card, fit_caption
from vinted_monitor.store import Store
from vinted_monitor.telegram import CAPTION_LIMIT, Telegram
from fakes import FakeResponse, FakeSession

OK = FakeResponse(200, {"ok": True, "result": {}})


def long_card(n=14):
    sentences = [f"Sentence number {i} tells something useful about this lovely hoodie and its fabric." for i in range(n)]
    sentences[0] = "Forest green pullover hoodie with a large arched graphic."
    sentences[-1] = "EU size 42.5, about US men's 9."
    return Card(title="Men's Green Graphic Pullover Hoodie, Size L", body=" ".join(sentences) +
                "\n\nIt's in good pre-owned condition. No holes or stains.", price="$23",
                footer="Vinted: €25.00 · https://www.vinted.it/items/9", note="Валюта PLN — проверь цену.")


def test_fit_keeps_first_last_condition_and_price():
    card = fit_caption(long_card(), CAPTION_LIMIT)
    text = card.caption()
    assert len(text) <= CAPTION_LIMIT
    first, cond = card.body.split("\n\n")
    assert first.startswith("Forest green pullover") and first.endswith("about US men's 9.")
    assert cond == "It's in good pre-owned condition. No holes or stains."
    assert card.price == "$23" and text.endswith("https://www.vinted.it/items/9")


def test_short_card_unchanged():
    c = Card(title="T", body="One. Two.\n\nGood.", price="$5", footer="Vinted: €5.00 · u")
    assert fit_caption(c, CAPTION_LIMIT) == c


def photos(tmp_path, n):
    out = []
    for i in range(n):
        p = tmp_path / f"{i}.jpg"
        p.write_bytes(b"x")
        out.append(p)
    return out


def tg(tmp_path):
    s = FakeSession({"createForumTopic": FakeResponse(200, {"ok": True, "result": {"message_thread_id": 4}}),
                     "sendMediaGroup": OK, "sendPhoto": OK, "sendMessage": OK})
    return Telegram("T", "-100", Store(tmp_path / "s.db"), s), s


def test_whole_card_is_one_message(tmp_path):
    t, s = tg(tmp_path)
    card = long_card()
    t.post("Nike", card, photos(tmp_path, 5))
    sent = [c for c in s.calls if "/send" in c[1]]
    assert len(sent) == 1 and sent[0][1].endswith("sendMediaGroup")
    media = json.loads(sent[0][2]["data"]["media"])
    caption = media[0]["caption"]
    assert len(caption) <= CAPTION_LIMIT
    assert "Валюта PLN" in caption and caption.endswith("https://www.vinted.it/items/9")
    pre = media[0]["caption_entities"][0]
    assert caption[:pre["length"]].endswith("$23")          # code block = the listing only


def test_card_without_photos_is_one_message(tmp_path):
    t, s = tg(tmp_path)
    t.post("Nike", long_card(), [])
    sent = [c for c in s.calls if "/send" in c[1]]
    assert len(sent) == 1 and sent[0][1].endswith("sendMessage")
