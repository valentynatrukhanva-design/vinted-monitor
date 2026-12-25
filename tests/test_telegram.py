import json

from vinted_monitor.card import Card
from vinted_monitor.store import Store
from vinted_monitor.telegram import Telegram
from fakes import FakeResponse, FakeSession

no_sleep = lambda s: None
OK = FakeResponse(200, {"ok": True, "result": {}})


def topic(n):
    return FakeResponse(200, {"ok": True, "result": {"message_thread_id": n}})


def make_tg(tmp_path, routes):
    s = FakeSession(routes)
    return Telegram("TOKEN", "-100", Store(tmp_path / "s.db"), s, sleep=no_sleep), s


def photos(tmp_path, n):
    out = []
    for i in range(n):
        p = tmp_path / f"{i + 1}.jpg"
        p.write_bytes(b"jpg")
        out.append(p)
    return out


def calls(s, method):
    return [c for c in s.calls if c[1].endswith("/" + method)]


def card(body="Body", note=None):
    return Card(title="Title", body=body, price="$27", footer="Vinted: €30.00 · u", note=note)


def test_one_topic_per_brand_ignoring_case(tmp_path):
    tg, s = make_tg(tmp_path, {"createForumTopic": [topic(11), topic(12)], "sendMediaGroup": OK})
    assert tg.thread_for("Vineyard Vines") == 11
    assert tg.thread_for("vineyard  VINES") == 11
    assert len(calls(s, "createForumTopic")) == 1
    assert calls(s, "createForumTopic")[0][2]["data"]["name"] == "Vineyard Vines"


def test_album_limited_to_ten_with_caption(tmp_path):
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(5), "sendMediaGroup": OK, "sendMessage": OK})
    tg.post("Nike", card(), photos(tmp_path, 12))
    (_, _, kw), = calls(s, "sendMediaGroup")
    media = json.loads(kw["data"]["media"])
    assert len(media) == 10 and all(m["type"] == "photo" for m in media)
    assert media[0]["caption"] == "Title\n\nBody\n\n$27\n\nVinted: €30.00 · u"   # one message
    assert media[0]["caption_entities"] == [{"type": "pre", "offset": 0, "length": len("Title\n\nBody\n\n$27")}]
    assert kw["data"]["message_thread_id"] == 5
    assert calls(s, "sendMessage") == []


def test_long_text_fitted_into_one_caption(tmp_path):
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(5), "sendMediaGroup": OK, "sendMessage": OK})
    tg.post("Nike", card("x" * 1100), photos(tmp_path, 3))
    media = json.loads(calls(s, "sendMediaGroup")[0][2]["data"]["media"])
    assert len(media[0]["caption"]) <= 1024 and media[0]["caption"].startswith("Title")
    assert calls(s, "sendMessage") == []


def test_single_photo_uses_send_photo(tmp_path):
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(5), "sendPhoto": OK, "sendMessage": OK})
    tg.post("Nike", card(), photos(tmp_path, 1))
    assert calls(s, "sendPhoto")[0][2]["data"]["message_thread_id"] == 5


def test_rate_limit_retried(tmp_path):
    limited = FakeResponse(429, {"ok": False, "parameters": {"retry_after": 3}})
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(5), "sendMessage": [limited, OK]})
    tg.post("Nike", card(), [])
    assert len(calls(s, "sendMessage")) == 2   # 429, then OK


def test_deleted_topic_recreated(tmp_path):
    gone = FakeResponse(400, {"ok": False, "description": "Bad Request: message thread not found"})
    tg, s = make_tg(tmp_path, {"createForumTopic": [topic(5), topic(6)], "sendMessage": [gone, OK]})
    tg.post("Nike", card(), [])
    assert calls(s, "sendMessage")[-1][2]["data"]["message_thread_id"] == 6
    assert tg.store.topic_id("nike") == 6


def test_warn_goes_to_system_topic(tmp_path):
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(9), "sendMessage": OK})
    tg.warn("DeepL limit reached")
    assert calls(s, "createForumTopic")[0][2]["data"]["name"] == "⚙️ System"
    assert calls(s, "sendMessage")[0][2]["data"]["message_thread_id"] == 9


def test_rejected_album_raises(tmp_path):
    import pytest
    from vinted_monitor.telegram import TelegramError
    err = FakeResponse(400, {"ok": False, "description": "Bad Request: wrong file"})
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(5), "sendMediaGroup": err})
    with pytest.raises(TelegramError):
        tg.post("Nike", card(), photos(tmp_path, 3))


def test_currency_note_outside_code_block(tmp_path):
    tg, s = make_tg(tmp_path, {"createForumTopic": topic(5), "sendPhoto": OK, "sendMessage": OK})
    tg.post("Nike", card(note="Валюта PLN — проверь цену."), photos(tmp_path, 1))
    data = calls(s, "sendPhoto")[0][2]["data"]
    assert data["caption"].endswith("\n\nВалюта PLN — проверь цену.\n\nVinted: €30.00 · u")
    pre = json.loads(data["caption_entities"])[0]
    assert pre["length"] == len("Title\n\nBody\n\n$27")


def test_code_block_length_counts_utf16():
    from vinted_monitor.telegram import utf16_len
    assert utf16_len("abc") == 3 and utf16_len("a😀") == 3
