"""Second Telegram group «Основы»: own filters, own prompt, brand kept, X/10, no price."""
import json
import random

import pytest

from test_ai_writer import MODELS, lst, ok_reply, photo
from test_app import FakeTelegram, FakeVinted, L, NOW
from vinted_monitor.ai_writer import GeminiWriter, item_text, parse_listing
from vinted_monitor.app import Deps, run_once
from vinted_monitor.card import Card, build_card_osnovy
from vinted_monitor.factory import build_all
from vinted_monitor.prompt import DEFAULT_PROMPT_OSNOVY, load_prompt
from vinted_monitor.settings import Osnovy, Settings, load_settings, pages_for, save_settings
from vinted_monitor.store import Store
from vinted_monitor.vinted_parse import parse_item_page
from fakes import FakeSession

OSN = """```
Lululemon Align Women's Black Ribbed Tank, Size 4

Sleek black ribbed tank with a scoop neck and racerback straps. Condition is 9/10 with no holes, stains or pilling, and the fabric keeps its stretch. Size 4.

Measurements: pit to pit 15 in, length 24 in

$32
Конвертация: 34 € × 1.35 × 0.7
```"""


# ---- settings ----

def test_settings_roundtrip_with_osnovy(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1",
                 osnovy=Osnovy(enabled=True, chat_id="-2", chat_title="Основы", brands=["Lululemon"],
                               max_age_hours=24 * 7, price_max=80.0))
    save_settings(s, tmp_path / "s.json")
    back = load_settings(tmp_path / "s.json")
    assert back == s and isinstance(back.osnovy, Osnovy)


def test_old_settings_file_gets_osnovy_off(tmp_path):
    (tmp_path / "s.json").write_text('{"bot_token": "1:A", "setup_done": true}', encoding="utf-8")
    assert load_settings(tmp_path / "s.json").osnovy.enabled is False


def test_pages_grow_with_period():
    assert pages_for(48) == 2 and pages_for(24 * 7) == 7 and pages_for(24 * 30) == 10 and pages_for(6) == 1


def test_build_all_two_groups(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", gemini_key="AQ.k",
                 osnovy=Osnovy(enabled=True, chat_id="-2", brands=["Lululemon"], max_age_hours=24 * 7))
    runs = build_all(s, tmp_path, tmp_path / "photos")
    assert [cfg.group for cfg, _ in runs] == ["Прогревы", "Основы"]
    (c1, d1), (c2, d2) = runs
    assert c2.style == "osnovy" and c2.brands == ["Lululemon"] and c2.max_age_hours == 168 and c2.pages == 7
    assert d1.telegram.chat_id == "-1" and d2.telegram.chat_id == "-2"
    assert d1.store is not d2.store                          # separate duplicate protection
    assert d2.writer.style == "osnovy" and "Poshmark" in d2.writer.prompt
    assert (tmp_path / "prompt_osnovy.txt").exists()


def test_build_all_osnovy_off(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", osnovy=Osnovy(enabled=False, chat_id="-2"))
    assert [cfg.group for cfg, _ in build_all(s, tmp_path, tmp_path)] == ["Прогревы"]


# ---- prompt and AI output ----

def test_osnovy_prompt_is_the_users_text():
    assert DEFAULT_PROMPT_OSNOVY.startswith("Ты помогаешь мне писать объявления для Poshmark")
    assert "Measurements:" in DEFAULT_PROMPT_OSNOVY


def test_osnovy_item_text_keeps_brand_and_rules():
    t = item_text(lst(condition="new_with_tags"), style="osnovy")
    assert "Brand: American Eagle" in t and "Condition: New with tags" in t
    assert "no price" in t.casefold() and "defect" in t.casefold()


def test_osnovy_parse_keeps_brand_drops_price():
    card = parse_listing(OSN, lst(brand="Lululemon"), style="osnovy")
    assert card.title.startswith("Lululemon Align Women's")
    assert "9/10" in card.body and card.body.endswith("Measurements: pit to pit 15 in, length 24 in")
    assert card.price == "" and card.note is None
    text = card.text()
    assert "$" not in text and "Конвертация" not in text and text.count("\n\n") == 2


def test_osnovy_without_measurements():
    raw = OSN.replace("Measurements: pit to pit 15 in, length 24 in\n\n", "")
    card = parse_listing(raw, lst(brand="Lululemon"), style="osnovy")
    assert "Measurements" not in card.body and card.text().count("\n\n") == 1


def test_osnovy_writer_uses_style(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(OSN)})
    w = GeminiWriter("K", s, DEFAULT_PROMPT_OSNOVY, sleep=lambda x: None, clock=lambda: 0.0, style="osnovy")
    card = w.write(lst(brand="Lululemon"), photo(tmp_path))
    assert card.price == "" and "Lululemon" in card.title


def test_osnovy_template_card():
    l = lst(brand="Lululemon", title="Lululemon black tank top women", condition="good", size="4",
            category="Women > Tops")
    card = build_card_osnovy(l, l.title, "Black ribbed tank with racerback straps, soft fabric.", random.Random(1))
    assert card.title.startswith("Lululemon ") and card.price == ""
    assert "8/10" in card.body and "\n\n" not in card.body       # one paragraph
    assert card.body.rstrip(".").endswith("Size 4") or "Size 4" in card.body


# ---- search period ----

def test_item_page_upload_time_from_flight_data():
    row = ["$", "div", None, {"item": {"id": 7, "description": "d", "created_at_ts": "2026-11-20T10:00:00+00:00",
                                       "photos": [{"url": "https://i/t/a/f800/1.jpeg"}]}}]
    html = f"<script>self.__next_f.push({json.dumps([1, '1a:' + json.dumps(row) + chr(10)])})</script>"
    assert parse_item_page(html, item_id=7)["created_ts"] == 1795168800


class PagedVinted(FakeVinted):
    def search(self, brand_ids, catalog_ids, page=1, search_text=None, **price):
        self.searches.append((brand_ids, catalog_ids, search_text, price, page))
        return [x for x in self.items if (x.id - 1) // 2 + 1 == page]   # 2 items per page


def test_osnovy_scans_several_pages_and_uses_its_period(tmp_path):
    from vinted_monitor.config import Config
    items = [L(i, title=f"Item {i} hoodie women", price_eur=10.0 + i, created_ts=NOW - i * 24 * 3600)
             for i in range(1, 7)]
    v = PagedVinted(items)
    tg = FakeTelegram()

    def save(urls, dest, session, sleep=None):
        dest.mkdir(parents=True, exist_ok=True)
        return [dest / "1.jpg"]
    deps = Deps(vinted={"www.vinted.it": v}, telegram=tg, store=Store(tmp_path / "s.db"), deepl=None,
                session=None, save_photos=save, rng=random.Random(1), sleep=lambda s: None)
    cfg = Config(domains=["www.vinted.it"], brands=["Lululemon"], output_dir=tmp_path / "o",
                 max_age_hours=24 * 4 + 1, pages=3, style="osnovy", group="Основы")
    assert run_once(cfg, deps, NOW) == 4                          # days 1–4 inside the period, 5–6 too old
    assert sorted({s[4] for s in v.searches}) == [1, 2, 3]
    assert tg.posts[0][1].price == ""


def test_progrev_can_be_switched_off(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", progrev_enabled=False,
                 osnovy=Osnovy(enabled=True, chat_id="-2", brands=["Lululemon"]))
    assert [cfg.group for cfg, _ in build_all(s, tmp_path, tmp_path)] == ["Основы"]


def test_both_groups_off_is_an_error(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", progrev_enabled=False)
    with pytest.raises(ValueError, match="хотя бы одну"):
        build_all(s, tmp_path, tmp_path)


def test_progrev_on_by_default(tmp_path):
    (tmp_path / "s.json").write_text('{"bot_token": "1:A", "setup_done": true}', encoding="utf-8")
    assert load_settings(tmp_path / "s.json").progrev_enabled is True
