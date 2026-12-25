from vinted_monitor.app import run_once
from vinted_monitor.currency import Rates
from vinted_monitor.settings import Settings
from vinted_monitor.vinted_client import VintedClient
from fakes import FakeResponse, FakeSession
from test_app import L, NOW, make
from test_all_sites import ECB

no_sleep = lambda s: None


def test_settings_carry_price_range(tmp_path):
    cfg = Settings(price_min=10, price_max=40).to_config(tmp_path)
    assert (cfg.price_min, cfg.price_max) == (10, 40)
    assert Settings().to_config(tmp_path).price_min is None


def test_listings_outside_range_skipped(tmp_path):
    items = [L(1, title="Cheap tee", price_eur=5.0), L(2, title="Good hoodie", price_eur=25.0),
             L(3, title="Pricey coat", price_eur=90.0)]
    cfg, deps, vinted, tg = make(tmp_path, items, price_min=10.0, price_max=40.0)
    assert run_once(cfg, deps, NOW) == 1
    assert tg.posts[0][1].price == "$23"  # 25 € × 1.35 × 0.67
    assert vinted.searches[0][3] == {"price_from": 10.0, "price_to": 40.0}


def test_only_minimum(tmp_path):
    cfg, deps, _, tg = make(tmp_path, [L(1, price_eur=5.0), L(2, title="Other", price_eur=50.0)], price_min=10.0)
    assert run_once(cfg, deps, NOW) == 1


def test_foreign_site_range_converted(tmp_path):
    items = [L(1, domain="www.vinted.pl", currency="PLN", price_eur=127.5),   # €30 → in range
             L(2, domain="www.vinted.pl", currency="PLN", title="Other", price_eur=425.0)]  # €100 → out
    cfg, deps, vinted, tg = make(tmp_path, items, price_min=10.0, price_max=40.0)
    deps.rates = Rates(FakeSession({"ecb.europa.eu": FakeResponse(200, content=ECB.encode())}), clock=lambda: 0)
    assert run_once(cfg, deps, NOW) == 1


def test_client_sends_price_params():
    s = FakeSession({"svc-catalogue/items": FakeResponse(200, {"items": []}),
                     "https://www.vinted.pl/": FakeResponse(200, content=b"")})
    VintedClient("www.vinted.pl", s, sleep=no_sleep).search([], [], search_text="x", price_from=42.5, price_to=170)
    params = s.calls[-1][2]["params"]
    assert ("price_from", 42.5) in params and ("price_to", 170) in params


def test_client_omits_empty_price():
    s = FakeSession({"svc-catalogue/items": FakeResponse(200, {"items": []}),
                     "https://www.vinted.it/": FakeResponse(200, content=b"")})
    VintedClient("www.vinted.it", s, sleep=no_sleep).search([], [], search_text="x")
    assert not any(k.startswith("price") for k, _ in s.calls[-1][2]["params"])
