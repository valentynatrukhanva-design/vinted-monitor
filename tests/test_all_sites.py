import json
import random

from vinted_monitor.app import run_once
from vinted_monitor.card import build_card
from vinted_monitor.currency import FALLBACK, Rates, parse_ecb
from vinted_monitor.sites import SITES
from vinted_monitor.vinted_parse import parse_catalog
from fakes import FakeResponse, FakeSession
from test_app import L, NOW, make

ECB = """<?xml version="1.0"?><gesmes:Envelope xmlns:gesmes="x" xmlns="y"><Cube><Cube time="2026-11-26">
<Cube currency="GBP" rate="0.8500"/><Cube currency="PLN" rate="4.2500"/><Cube currency="CZK" rate="25.000"/>
</Cube></Cube></gesmes:Envelope>"""


def test_every_vinted_country_listed():
    for d in ["www.vinted.fr", "www.vinted.de", "www.vinted.it", "www.vinted.es", "www.vinted.nl",
              "www.vinted.be", "www.vinted.at", "www.vinted.pl", "www.vinted.pt", "www.vinted.co.uk",
              "www.vinted.ie", "www.vinted.cz", "www.vinted.se", "www.vinted.dk", "www.vinted.fi",
              "www.vinted.lt", "www.vinted.lu", "www.vinted.sk", "www.vinted.hu", "www.vinted.ro",
              "www.vinted.hr", "www.vinted.gr", "www.vinted.si", "www.vinted.lv", "www.vinted.ee"]:
        assert d in SITES
    assert SITES["www.vinted.co.uk"].currency == "GBP" and SITES["www.vinted.fr"].currency == "EUR"


def test_ecb_rates_parsed():
    assert parse_ecb(ECB) == {"GBP": 0.85, "PLN": 4.25, "CZK": 25.0}


def test_conversion_uses_ecb_then_fallback():
    s = FakeSession({"ecb.europa.eu": FakeResponse(200, content=ECB.encode())})
    r = Rates(s, clock=lambda: 0)
    assert r.to_eur(85, "GBP") == 100.0
    assert r.to_eur(10, "EUR") == 10
    assert r.to_eur(100, "SEK") == round(100 / FALLBACK["SEK"], 2)


def test_conversion_works_offline():
    r = Rates(FakeSession({"ecb.europa.eu": FakeResponse(500)}), clock=lambda: 0)
    assert r.to_eur(100, "PLN") == round(100 / FALLBACK["PLN"], 2)


def test_currency_parsed_from_listing():
    data = {"items": [{"id": 1, "title": "t", "price": {"amount": "120", "currency_code": "PLN"}}]}
    item = parse_catalog(data, "www.vinted.pl")[0]
    assert item.price_eur == 120.0 and item.currency == "PLN"


def test_foreign_price_follows_prompt_rule(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1, domain="www.vinted.pl", price_eur=127.5, currency="PLN")])
    assert run_once(cfg, deps, NOW) == 1
    card = tg.posts[0][1]
    assert card.price == "$115"                      # 127.5 × 1.35 × 0.67, the number as is
    assert card.note == "Валюта PLN — проверь цену."
    assert card.footer.startswith("Vinted: 127.50 PLN")


def test_gbp_like_euro(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1, domain="www.vinted.co.uk", price_eur=10.04, currency="GBP")])
    assert run_once(cfg, deps, NOW) == 1
    assert tg.posts[0][1].price == "$9" and tg.posts[0][1].note is None
    assert tg.posts[0][1].footer.startswith("Vinted: £10.04")


def test_euro_footer_unchanged():
    card = build_card(L(1), "pink hoodie", "Nice soft hoodie.", random.Random(1))
    assert card.footer == "Vinted: €30.00 · https://www.vinted.it/items/1"
