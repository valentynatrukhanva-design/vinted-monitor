import json

import pytest
from PIL import Image

from vinted_monitor.ai_writer import GeminiWriter, WriterError, item_text, parse_listing, pick_models
from vinted_monitor.listing import Listing
from vinted_monitor.pricing import listing_price
from fakes import FakeResponse, FakeSession

GOOD = """```
Men's Green Graphic Pullover Hoodie, Size L

Forest green pullover hoodie with a large arched American Eagle graphic on the chest, drawstrings on the hood and a roomy kangaroo pocket. Ribbed cuffs and hem keep the shape. It measures about 23" pit to pit and 27" long.

It's in good pre-owned condition. There are normal signs of wash and wear 😀, and no holes or stains.

$99
```"""


def lst(**kw):
    base = dict(id=9, domain="www.vinted.it", url="u", title="Felpa American Eagle verde", brand="American Eagle",
                size="L", price_eur=25.0, condition="good", color="Verde", category="Uomo > Felpe",
                description="Felpa con cappuccio verde, ascella 58 cm, lunghezza 69 cm")
    base.update(kw)
    return Listing(**base)


def test_price_rules_from_prompt():
    assert listing_price(15, "EUR") == (14, None)
    assert listing_price(10, "EUR")[0] == 9 and listing_price(7, "EUR")[0] == 6
    assert listing_price(20, "EUR")[0] == 18 and listing_price(9.65, "EUR")[0] == 9
    assert listing_price(16.99, "EUR")[0] == 15
    assert listing_price(10.04, "GBP") == (9, None)
    assert listing_price(25, "USD") == (17, None)
    assert listing_price(100, "PLN") == (90, "Валюта PLN — проверь цену.")


def test_parse_enforces_price_brand_and_no_emoji():
    card = parse_listing(GOOD, lst())
    assert card.title == "Men's Green Graphic Pullover Hoodie, Size L"
    assert card.price == "$23"                                   # computed by code, not the AI's "$99"
    text = card.text()
    assert "american eagle" not in text.casefold()               # brand removed even if the AI slipped
    assert "😀" not in text and "```" not in text
    assert text.count("\n\n") == 3                               # title, 2 paragraphs, price
    assert card.note is None


def test_parse_adds_currency_warning_and_drops_ai_copy():
    raw = GOOD + "\nВалюта PLN — проверь цену."
    card = parse_listing(raw, lst(currency="PLN", price_eur=100.0))
    assert card.note == "Валюта PLN — проверь цену." and "Валюта" not in card.text()


def test_parse_without_code_fence_and_labels():
    raw = "Title: Women's Black Tank, Size 4\n\nA fitted black tank.\n\nIt's in very good condition.\n\nPrice: $30"
    card = parse_listing(raw, lst(brand="Lululemon"))
    assert card.title == "Women's Black Tank, Size 4" and card.body.startswith("A fitted")


def test_parse_rejects_garbage():
    with pytest.raises(ValueError):
        parse_listing("Sorry, I can't help with that.", lst())


def test_item_text_has_everything_the_prompt_needs():
    t = item_text(lst())
    for part in ("Vinted", "Uomo > Felpe", "Felpa American Eagle verde", "American Eagle", "Size field: L",
                 "Condition: Good", "Colour: Verde", "25.00 EUR", "ascella 58 cm"):
        assert part in t


def test_model_order_flash_then_lite_newest_first():
    names = ["models/gemini-3.6-flash", "models/gemini-3.8-flash", "models/gemini-3.5-flash-lite",
             "models/gemini-3.8-pro", "models/gemini-3.8-flash-preview-tts", "models/embedding-001",
             "models/gemini-3.8-flash-image"]
    data = {"models": [{"name": n, "supportedGenerationMethods": ["generateContent"]} for n in names]}
    assert pick_models(data) == ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def ok_reply(text):
    return FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


MODELS = FakeResponse(200, {"models": [
    {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]})


def photo(tmp_path, n=1):
    out = []
    for i in range(n):
        p = tmp_path / f"{i + 1}.jpg"
        Image.new("RGB", (1600, 1200), (30, 120, 60)).save(p, "JPEG")
        out.append(p)
    return out


def writer(session):
    return GeminiWriter("KEY", session, "PROMPT", sleep=lambda s: None, clock=lambda: 1_795_700_000.0)


def test_request_has_prompt_text_and_resized_photos(tmp_path):
    s = FakeSession({"/models?": MODELS, "/models": MODELS, ":generateContent": ok_reply(GOOD)})
    card = writer(s).write(lst(), photo(tmp_path, 8))
    assert card.price == "$23"
    method, url, kw = [c for c in s.calls if ":generateContent" in c[1]][0]
    assert url.endswith("/models/gemini-3.8-flash:generateContent")
    assert kw["headers"]["x-goog-api-key"] == "KEY"
    body = kw["json"]
    assert body["system_instruction"]["parts"][0]["text"] == "PROMPT"
    parts = body["contents"][0]["parts"]
    images = [p for p in parts if "inline_data" in p]
    assert len(images) == 6 and images[0]["inline_data"]["mime_type"] == "image/jpeg"
    assert "American Eagle" in parts[0]["text"]


def test_daily_quota_switches_to_next_model(tmp_path):
    day = FakeResponse(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded for metric: "
                             "generate_content_free_tier_requests, limit: 20, GenerateRequestsPerDayPerProjectPerModel"}})
    s = FakeSession({"/models": MODELS, "gemini-3.8-flash:generateContent": day,
                     "gemini-3.5-flash-lite:generateContent": ok_reply(GOOD)})
    w = writer(s)
    assert w.write(lst(), photo(tmp_path)).title.startswith("Men's")
    w.write(lst(), photo(tmp_path))
    flash_calls = [c for c in s.calls if "gemini-3.8-flash:generateContent" in c[1]]
    assert len(flash_calls) == 1          # not asked again the same day


def test_all_quota_used_returns_none(tmp_path):
    day = FakeResponse(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "PerDay quota"}})
    s = FakeSession({"/models": MODELS, ":generateContent": day})
    assert writer(s).write(lst(), photo(tmp_path)) is None


def test_per_minute_limit_waits_and_retries(tmp_path):
    minute = FakeResponse(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "PerMinute",
                                          "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",
                                                       "retryDelay": "17s"}]}})
    s = FakeSession({"/models": MODELS, "gemini-3.8-flash:generateContent": [minute, ok_reply(GOOD)]})
    waits = []
    w = GeminiWriter("KEY", s, "PROMPT", sleep=waits.append, clock=lambda: 0.0)
    assert w.write(lst(), photo(tmp_path)) is not None
    assert 17 in waits


def test_bad_key_raises(tmp_path):
    bad = FakeResponse(400, {"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid."}})
    s = FakeSession({"/models": bad})
    with pytest.raises(WriterError, match="Ключ Gemini"):
        writer(s).write(lst(), photo(tmp_path))


def test_new_model_names_are_found():
    names = ["models/gemini-4-hydrogen", "models/gemini-4-neon-ultra", "models/gemini-3.8-flash",
             "models/gemini-3.5-flash-lite", "models/gemini-4-pro", "models/gemini-embedding-2"]
    data = {"models": [{"name": n, "supportedGenerationMethods": ["generateContent"]} for n in names]}
    picked = pick_models(data)
    assert picked[0] == "gemini-4-hydrogen"
    assert "gemini-3.8-flash" in picked and "gemini-3.5-flash-lite" in picked
    assert not any("pro" in m or "ultra" in m or "embedding" in m for m in picked)
    assert picked.index("gemini-3.8-flash") < picked.index("gemini-3.5-flash-lite")


def test_model_without_free_quota_is_skipped(tmp_path):
    models = FakeResponse(200, {"models": [
        {"name": "models/gemini-4-neon", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-4-hydrogen", "supportedGenerationMethods": ["generateContent"]}]})
    paid = FakeResponse(429, {"error": {"status": "RESOURCE_EXHAUSTED",
                                        "message": "Quota exceeded for metric: free_tier_requests, limit: 0"}})
    denied = FakeResponse(403, {"error": {"status": "PERMISSION_DENIED",
                                          "message": "Your API key does not have access to this model."}})
    for answer in (paid, denied):
        s = FakeSession({"/models": models, "gemini-4-neon:generateContent": answer,
                         "gemini-4-hydrogen:generateContent": ok_reply(GOOD)})
        assert writer(s).write(lst(), photo(tmp_path)) is not None


def test_new_aq_key_sent_in_header_not_url(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(GOOD)})
    w = GeminiWriter("AQ.Ab8TESTtestTESTtest-xyz", s, "PROMPT", sleep=lambda x: None, clock=lambda: 0.0)
    assert w.write(lst(), photo(tmp_path)) is not None
    for method, url, kw in s.calls:
        assert "AQ." not in url and "key=" not in url
        assert kw["headers"]["x-goog-api-key"] == "AQ.Ab8TESTtestTESTtest-xyz"
