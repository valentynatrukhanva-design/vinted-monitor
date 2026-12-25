import json
from pathlib import Path

from vinted_monitor.vinted_client import VintedClient
from vinted_monitor.vinted_parse import parse_catalog
from fakes import FakeResponse, FakeSession

FIX = Path(__file__).parent / "fixtures"
no_sleep = lambda s: None


def svc():
    return json.loads((FIX / "svc_catalogue.json").read_text(encoding="utf-8"))


def test_parse_item_box_fields():
    a, b = parse_catalog(svc(), "www.vinted.it")
    assert a.url == "https://www.vinted.it/items/7012345678-felpa-zip-rosa"
    assert a.brand == "Vineyard Vines" and a.size == "S" and a.condition == "very_good"
    assert a.price_eur == 29.5 and a.photo_urls == ["https://images1.vinted.net/t/a/f800/1.webp"]
    assert a.created_ts is None
    assert b.brand == "" and b.size == "42"  # first_line equal to title is not a brand


def make_session(svc_response):
    s = FakeSession({
        "api.vinted.it/svc-catalogue/items": svc_response,
        "www.vinted.it/api/v2/catalog/items": FakeResponse(200, {"items": []}),
        "https://www.vinted.it/": FakeResponse(200, content=b"<html>", headers={"x-anon-id": "anon-123"}),
    })
    s.cookies = {"access_token_web": "TOKEN-1"}
    return s


def test_search_uses_svc_catalogue_with_auth_headers():
    s = make_session(FakeResponse(200, svc()))
    items = VintedClient("www.vinted.it", s, sleep=no_sleep).search([12], [], search_text=None)
    assert [i.id for i in items] == [7012345678, 7012345679]
    method, url, kw = s.calls[-1]
    assert url == "https://api.vinted.it/svc-catalogue/items"
    assert kw["headers"]["Authorization"] == "Bearer TOKEN-1"
    assert kw["headers"]["X-Anon-Id"] == "anon-123"
    assert kw["headers"]["Accept"].startswith("application/json")
    params = kw["params"]
    assert ("attribute_ids[brand]", 12) in params and ("order", "newest_first") in params
    assert all(v not in ("", None) for _, v in params)
    assert not any(k == "search_text" for k, _ in params)


def test_search_text_and_catalog_names():
    s = make_session(FakeResponse(200, svc()))
    VintedClient("www.vinted.it", s, sleep=no_sleep).search([], [77], search_text="Lululemon")
    params = s.calls[-1][2]["params"]
    assert ("search_text", "Lululemon") in params and ("attribute_ids[catalog]", 77) in params


def test_falls_back_to_legacy_endpoint():
    s = make_session(FakeResponse(404, {"code": 104}))
    items = VintedClient("www.vinted.it", s, sleep=no_sleep).search([], [], search_text="x")
    assert items == []
    assert s.calls[-1][1] == "https://www.vinted.it/api/v2/catalog/items"


def test_vinted_ie_host():
    s = FakeSession({"api.vinted.ie/svc-catalogue/items": FakeResponse(200, {"items": []}),
                     "https://www.vinted.ie/": FakeResponse(200, content=b"")})
    VintedClient("www.vinted.ie", s, sleep=no_sleep).search([], [], search_text="x")
    assert s.calls[-1][1] == "https://api.vinted.ie/svc-catalogue/items"
