import random
from dataclasses import replace
from pathlib import Path

from vinted_monitor.app import Deps, run_once
from vinted_monitor.config import Config
from vinted_monitor.listing import Listing
from vinted_monitor.store import Store

NOW = 1_795_700_000


def L(id, **kw):
    base = dict(id=id, domain="www.vinted.it", url=f"https://www.vinted.it/items/{id}", title="Pink hoodie women",
                brand="Lululemon", size="S", price_eur=30.0, condition="very_good", color="Rosa",
                category="Hoodies", description="", photo_urls=["u1", "u2"], created_ts=NOW - 3600)
    base.update(kw)
    return Listing(**base)


class FakeVinted:
    def __init__(self, items, details=None, fail_ids=()):
        self.items, self.extra, self.fail_ids = items, details or {}, set(fail_ids)
        self.searches = []

    def search(self, brand_ids, catalog_ids, page=1, search_text=None, **price):
        self.searches.append((brand_ids, catalog_ids, search_text, price))
        return list(self.items)

    def details(self, l):
        if l.id in self.fail_ids:
            raise RuntimeError("boom")
        return replace(l, **self.extra.get(l.id, {"description": "A soft and cozy hoodie with a front pocket and it is great for the gym."}))

    def brand_id(self, name):
        return 77 if name == "Lululemon" else None


class FakeTelegram:
    def __init__(self):
        self.posts, self.warnings = [], []

    def post(self, brand, card, photos):
        self.posts.append((brand, card, photos))

    def warn(self, text):
        self.warnings.append(text)


class FakeDeepL:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def translate(self, texts):
        self.calls += 1
        return self.result


def make(tmp_path, items, deepl=None, **kw):
    details = kw.pop("details", None)
    cfg = Config(domains=["www.vinted.it"], brands=["Lululemon"], output_dir=tmp_path / "out")
    for k, v in kw.items():
        setattr(cfg, k, v)
    vinted = FakeVinted(items, details=details)
    tg = FakeTelegram()

    def fake_save(urls, dest, session, sleep=None):
        dest.mkdir(parents=True, exist_ok=True)
        return [dest / f"{i + 1}.jpg" for i in range(len(urls))]

    deps = Deps(vinted={"www.vinted.it": vinted}, telegram=tg, store=Store(tmp_path / "s.db"), deepl=deepl,
                session=None, save_photos=fake_save, rng=random.Random(1), sleep=lambda s: None)
    return cfg, deps, vinted, tg


def test_posts_fresh_english_listing(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    assert run_once(cfg, deps, NOW) == 1
    brand, card, photos = tg.posts[0]
    assert brand == "Lululemon" and card.title.startswith("Women's Pink Hoodie")
    assert len(photos) == 2
    folder = photos[0].parent
    saved = (folder / "listing.txt").read_text(encoding="utf-8")
    assert saved.startswith(card.text()) and card.footer in saved
    assert vinted.searches[0][0] == [77]


def test_old_listing_skipped(tmp_path):
    cfg, deps, _, tg = make(tmp_path, [L(1, created_ts=NOW - 49 * 3600)])
    assert run_once(cfg, deps, NOW) == 0 and tg.posts == []


def test_second_run_posts_nothing(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1), L(2, title="Grey joggers women", price_eur=18.0)])
    assert run_once(cfg, deps, NOW) == 2
    assert run_once(cfg, deps, NOW) == 0


def test_other_brand_and_excluded_category_skipped(tmp_path):
    items = [L(1, brand="Nike"), L(2, title="Running sneakers women", category="Sneakers")]
    cfg, deps, _, tg = make(tmp_path, items, exclude_catalogs=["Sneakers"])
    assert run_once(cfg, deps, NOW) == 0


def test_include_filter(tmp_path):
    items = [L(1, title="Black leggings", category="Leggings"), L(2)]
    cfg, deps, _, tg = make(tmp_path, items, include_catalogs=["Hoodies"])
    assert run_once(cfg, deps, NOW) == 1 and tg.posts[0][1].title.startswith("Women's Pink Hoodie")


def test_non_english_translated(tmp_path):
    it = {1: {"title": "Felpa rosa donna", "description": "Felpa morbida con tasca, come nuova, usata poche volte"}}
    deepl = FakeDeepL(["Pink hoodie women", "Soft hoodie with a pocket, like new, worn only a few times."])
    cfg, deps, _, tg = make(tmp_path, [L(1)], deepl=deepl, details=it)
    assert run_once(cfg, deps, NOW) == 1
    assert "Soft hoodie with a pocket" in tg.posts[0][1].body


def test_quota_exhausted_skips_and_warns_once(tmp_path):
    it = {i: {"title": "Felpa rosa donna", "description": "Felpa morbida con tasca, come nuova, usata poche volte"} for i in (1, 2)}
    cfg, deps, _, tg = make(tmp_path, [L(1), L(2)], deepl=FakeDeepL(None), details=it)
    assert run_once(cfg, deps, NOW) == 0
    run_once(cfg, deps, NOW)
    assert sum("DeepL" in w for w in tg.warnings) == 1


def test_failing_listing_does_not_block_others(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1), L(2)])
    vinted.fail_ids = {1}
    assert run_once(cfg, deps, NOW) == 1 and tg.posts[0][1].footer.split(" · ")[1].endswith("/items/2")


def test_all_brands_mode(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1, brand="Nike")], brands=[])
    assert run_once(cfg, deps, NOW) == 1
    assert vinted.searches[0][:3] == ([], [], None) and tg.posts[0][0] == "Nike"


def test_partial_post_marked_sent_and_warned(tmp_path):
    from vinted_monitor.telegram import PartialPost
    cfg, deps, _, tg = make(tmp_path, [L(1)])
    attempts = []

    def post(brand, card, photos):
        attempts.append(1)
        raise PartialPost("text failed")
    tg.post = post
    assert run_once(cfg, deps, NOW) == 1
    assert run_once(cfg, deps, NOW) == 0
    assert len(attempts) == 1 and sum("Фото отправлены" in w for w in tg.warnings) == 1


def test_no_photos_downloaded_means_retry_later(tmp_path):
    cfg, deps, _, tg = make(tmp_path, [L(1)])
    real = deps.save_photos
    deps.save_photos = lambda urls, dest, session, sleep=None: []
    assert run_once(cfg, deps, NOW) == 0 and tg.posts == []
    deps.save_photos = real
    assert run_once(cfg, deps, NOW) == 1


def test_on_posted_called(tmp_path):
    cfg, deps, _, tg = make(tmp_path, [L(1)])
    seen = []
    deps.on_posted = seen.append
    run_once(cfg, deps, NOW)
    assert seen[0]["brand"] == "Lululemon" and seen[0]["price"] == "$27"
    assert seen[0]["url"] == "https://www.vinted.it/items/1"


def test_one_network_hiccup_is_not_reported(tmp_path):
    """«Vinted не отвечает» only when a site fails several checks in a row, never because of «Стоп»."""
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    broken = {"on": True}
    real_search = vinted.search

    def search(*a, **kw):
        if broken["on"]:
            raise ConnectionError("no response from https://api.vinted.it/svc-catalogue/items")
        return real_search(*a, **kw)
    vinted.search = search
    run_once(cfg, deps, NOW)
    run_once(cfg, deps, NOW)
    assert not [w for w in tg.warnings if "Vinted" in w]
    broken["on"] = False
    run_once(cfg, deps, NOW)                          # works again: the count starts over
    broken["on"] = True
    run_once(cfg, deps, NOW + 60)
    run_once(cfg, deps, NOW + 120)
    assert not [w for w in tg.warnings if "Vinted" in w]
    run_once(cfg, deps, NOW + 180)
    vinted_warnings = [w for w in tg.warnings if "Vinted" in w]
    assert len(vinted_warnings) == 1 and "3 проверки подряд" in vinted_warnings[0]
    assert "no response" not in vinted_warnings[0]


def test_stop_during_a_request_is_not_reported(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.site_failures["www.vinted.it"] = 5

    def search(*a, **kw):
        deps.should_stop = lambda: True               # «Стоп» pressed while waiting
        raise ConnectionError("no response")
    vinted.search = search
    run_once(cfg, deps, NOW)
    assert not [w for w in tg.warnings if "Vinted" in w]


def test_report_says_where_listings_went(tmp_path):
    from vinted_monitor.app import report_line
    items = [L(1), L(2, created_ts=NOW - 72 * 3600), L(3, brand="Zara"), L(4, price_eur=999.0)]
    cfg, deps, vinted, tg = make(tmp_path, items, price_max=100.0)
    deps.store.mark_sent(5)
    vinted.items.append(L(5))
    assert run_once(cfg, deps, NOW) == 1
    r = deps.report
    assert r["found"] == 5 and r["posted"] == 1 and r["old"] == 1 and r["brand"] == 1
    assert r["price"] == 1 and r["sent"] == 1
    line = report_line(r)
    assert line.startswith("найдено 5 · отправлено 1")
    assert "уже были 1" in line and "старше периода 1" in line and "другой бренд 1" in line
    assert deps.report_sites["www.vinted.it"] == r


def test_quiet_hours_send_one_report_to_system(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.store.mark_sent(1)                              # nothing new to post
    run_once(cfg, deps, NOW)
    run_once(cfg, deps, NOW + 3 * 3600)
    assert not [w for w in tg.warnings if "без новых карточек" in w]
    run_once(cfg, deps, NOW + 6 * 3600 + 60)
    reports = [w for w in tg.warnings if "без новых карточек" in w]
    assert len(reports) == 1
    assert "vinted.it: найдено 1 · отправлено 0 · уже были 1" in reports[0]
    assert "уже было отправлено раньше" in reports[0]
    run_once(cfg, deps, NOW + 6 * 3600 + 600)            # not repeated right away
    assert len([w for w in tg.warnings if "без новых карточек" in w]) == 1


def test_report_is_live_during_a_check(tmp_path):
    from vinted_monitor.app import report_line
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    seen = []
    deps.on_report = lambda r: seen.append(report_line(r))
    run_once(cfg, deps, NOW)
    assert seen[0] == "проверяю vinted.it (сайт 1 из 1) · пока ничего не найдено"
    assert seen[-1] == "найдено 1 · отправлено 1"


def test_silent_sites_one_message_with_the_real_reason(tmp_path):
    from vinted_monitor.app import report_line
    from vinted_monitor.http import NoResponse
    from vinted_monitor.vinted_client import VintedError
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    other = type(vinted)([])
    cfg.domains = ["www.vinted.it", "www.vinted.ie"]
    deps.vinted = {"www.vinted.it": vinted, "www.vinted.ie": other}
    tries, reports = [], []

    def limited(*a, **kw):
        tries.append(vinted.tries)
        raise VintedError("HTTP 403", 403)

    def silent(*a, **kw):
        raise NoResponse("https://api.vinted.ie/x", TimeoutError("Read timed out."))
    vinted.search, other.search = limited, silent
    deps.on_report = reports.append
    for i in range(5):
        run_once(cfg, deps, NOW + 60 * i)
    warnings = [w for w in tg.warnings if "Vinted" in w]
    assert len(warnings) == 1 and "2 из 2" in warnings[0]
    assert "код 403): vinted.it" in warnings[0] and "ответа нет: vinted.ie" in warnings[0]
    assert tries == [4, 1, 1, 1, 1]                   # a failing site no longer holds up the check
    assert "код 403" in report_line(reports[-1])
