import io
import json
from pathlib import Path

from PIL import Image

from vinted_monitor.http import get_with_retry
from vinted_monitor.listing import Listing
from vinted_monitor.photos import save_photos
from vinted_monitor.store import Store
from vinted_monitor.translate import DeepL
from vinted_monitor.vinted_client import VintedClient
from fakes import FakeResponse, FakeSession

FIX = Path(__file__).parent / "fixtures"
no_sleep = lambda s: None


def test_retry_until_success():
    s = FakeSession({"x": [FakeResponse(429), FakeResponse(503), FakeResponse(200, {"ok": 1})]})
    r = get_with_retry(s, "https://x", sleep=no_sleep)
    assert r.status_code == 200 and len(s.calls) == 3


def test_retry_gives_up():
    s = FakeSession({"x": [FakeResponse(403)]})
    r = get_with_retry(s, "https://x", tries=3, sleep=no_sleep)
    assert r.status_code == 403 and len(s.calls) == 3


def test_search_refreshes_cookies_on_401():
    catalog = json.loads((FIX / "catalog.json").read_text())
    s = FakeSession({
        "/api/v2/catalog/items": [FakeResponse(401), FakeResponse(200, catalog)],
        "www.vinted.it/": FakeResponse(200, content=b"<html>"),
    })
    items = VintedClient("www.vinted.it", s, sleep=no_sleep).search(brand_ids=[1], catalog_ids=[])
    assert [i.id for i in items] == [5012345678, 5012345679]
    homepage_calls = [c for c in s.calls if c[1] == "https://www.vinted.it/"]
    assert len(homepage_calls) == 2  # first warm-up + refresh after 401
    params = s.calls[-1][2]["params"]
    assert ("order", "newest_first") in params and ("brand_ids[]", 1) in params


def test_details_falls_back_to_page():
    page = (FIX / "item_page.html").read_text()
    s = FakeSession({
        "/api/v2/items/": FakeResponse(404),
        "/items/7-": FakeResponse(200, content=page.encode()),
        "www.vinted.it/": FakeResponse(200, content=b"<html>"),
    })
    l = Listing(id=7, domain="www.vinted.it", url="https://www.vinted.it/items/7-hoodie",
                title="Hoodie", brand="X", size="S", price_eur=10)
    full = VintedClient("www.vinted.it", s, sleep=no_sleep).details(l)
    assert full.description == "Pink half-zip fleece, size S. Barely worn."
    assert len(full.photo_urls) == 2


def test_brand_id_lookup():
    s = FakeSession({
        "/api/v2/brands": FakeResponse(200, {"brands": [{"id": 9, "title": "Vineyard Vines Kids"}, {"id": 5, "title": "Vineyard Vines"}]}),
        "www.vinted.it/": FakeResponse(200, content=b"<html>"),
    })
    assert VintedClient("www.vinted.it", s, sleep=no_sleep).brand_id("vineyard vines") == 5


def test_deepl_translates_and_counts(tmp_path):
    store = Store(tmp_path / "s.db")
    s = FakeSession({"deepl.com": FakeResponse(200, {"translations": [{"text": "Pink hoodie"}, {"text": "Like new"}]})})
    out = DeepL("key:fx", store, s, month=lambda: "2026-11").translate(["Felpa rosa", "Come nuova"])
    assert out == ["Pink hoodie", "Like new"]
    assert store.deepl_chars("2026-11") == len("Felpa rosa") + len("Come nuova")
    assert "api-free.deepl.com" in s.calls[0][1]


def test_deepl_quota_refusal_skips_network(tmp_path):
    store = Store(tmp_path / "s.db")
    store.add_deepl_chars("2026-11", 499_995)
    s = FakeSession()
    assert DeepL("key:fx", store, s, month=lambda: "2026-11").translate(["0123456789"]) is None
    assert s.calls == []


def test_deepl_456_means_quota(tmp_path):
    s = FakeSession({"deepl.com": FakeResponse(456)})
    assert DeepL("key:fx", Store(tmp_path / "s.db"), s, month=lambda: "2026-11").translate(["ciao"]) is None


def _img_bytes(fmt, mode):
    buf = io.BytesIO()
    Image.new(mode, (40, 30), (200, 50, 120, 128) if mode == "RGBA" else (200, 50, 120)).save(buf, fmt)
    return buf.getvalue()


def test_photos_saved_one_jpeg_each(tmp_path):
    s = FakeSession({
        "a.webp": FakeResponse(200, content=_img_bytes("WEBP", "RGB")),
        "b.png": FakeResponse(200, content=_img_bytes("PNG", "RGBA")),
        "c.jpg": FakeResponse(200, content=_img_bytes("JPEG", "RGB")),
        "broken": FakeResponse(500),
    })
    paths = save_photos(["https://i/a.webp", "https://i/broken", "https://i/b.png", "https://i/c.jpg"],
                        tmp_path / "out", s, sleep=no_sleep)
    assert [p.name for p in paths] == ["1.jpg", "2.jpg", "3.jpg"]
    for p in paths:
        with Image.open(p) as im:
            assert im.format == "JPEG" and im.mode == "RGB" and im.size == (40, 30)


def test_details_raises_when_vinted_blocks_both_sources():
    import pytest
    from vinted_monitor.vinted_client import VintedError
    s = FakeSession({"/api/v2/items/": FakeResponse(403), "/items/7-": FakeResponse(403),
                     "www.vinted.it/": FakeResponse(200, content=b"<html>")})
    l = Listing(id=7, domain="www.vinted.it", url="https://www.vinted.it/items/7-hoodie",
                title="Hoodie", brand="X", size="S", price_eur=10)
    with pytest.raises(VintedError):
        VintedClient("www.vinted.it", s, sleep=no_sleep).details(l)


def test_no_response_tells_the_cause():
    import pytest
    import requests
    from vinted_monitor.http import NoResponse

    class Broken:
        def __init__(self, exc):
            self.exc = exc

        def get(self, *a, **kw):
            raise self.exc
    for exc, words in ((requests.exceptions.ReadTimeout("Read timed out."), "ответа нет"),
                       (requests.exceptions.ConnectTimeout("x"), "не удаётся соединиться"),
                       (requests.exceptions.ConnectionError("getaddrinfo failed"), "DNS"),
                       (requests.exceptions.ConnectionError("[WinError 10054]"), "обрывается")):
        with pytest.raises(NoResponse) as e:
            get_with_retry(Broken(exc), "https://x", sleep=no_sleep)
        assert words in e.value.reason and type(exc).__name__ in str(e.value)


def test_limited_search_does_not_also_ask_the_old_address():
    import pytest
    from vinted_monitor.vinted_client import VintedError
    s = FakeSession({"svc-catalogue": FakeResponse(403), "www.vinted.it/": FakeResponse(200, content=b"<html>")})
    with pytest.raises(VintedError) as e:
        VintedClient("www.vinted.it", s, sleep=no_sleep).search([1], [])
    assert "403" in e.value.reason
    assert not [c for c in s.calls if "/api/v2/" in c[1]]


def test_log_hides_keys():
    import logging
    import pytest
    pytest.importorskip("customtkinter")
    from vinted_monitor.gui import SafeFormatter
    rec = logging.LogRecord("x", 20, "f", 1, "/bot%s/send %s", ("1234567890:" + "A" * 35, "AIza" + "b" * 35), None)
    assert SafeFormatter("%(message)s").format(rec) == "/bot***/send ***"
