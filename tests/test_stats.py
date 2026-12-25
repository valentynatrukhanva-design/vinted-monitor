import threading

from vinted_monitor.listing import Listing
from vinted_monitor.stats import StatsCollector, StatsStore, columns, summarize

T0 = 1_795_700_000
H = 3600
D = 24 * H


def lst(i, brand="Nike", price=20.0, currency="EUR"):
    return Listing(id=i, domain="www.vinted.dk", url="u", title="t", brand=brand, size="M", price_eur=price,
                   currency=currency)


def test_clock_interpolates_and_extrapolates(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    st.add_clock_point(1_000_000, T0)
    st.add_clock_point(1_000_000 + 36_000, T0 + 10 * H)        # 1 listing per second worldwide
    assert abs(st.estimate_ts(1_018_000) - (T0 + 5 * H)) < 60
    assert abs(st.estimate_ts(1_000_000 - 7_200) - (T0 - 2 * H)) < 60   # older than the first point
    assert abs(st.estimate_ts(1_036_000 + 3_600) - (T0 + 11 * H)) < 60   # newer: continues at the same pace
    assert st.estimate_ts(2_000_000, now=T0 + 10 * H + 5) == T0 + 10 * H + 5   # never in the future


def test_clock_needs_two_points(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    st.add_clock_point(5_000, T0)
    assert st.estimate_ts(4_000) is None


def make_clock(st):
    st.add_clock_point(1_000_000, T0 - 10 * D)
    st.add_clock_point(1_000_000 + 10 * D, T0)               # 1 id per second


def test_snapshot_counts_by_estimated_age(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    page = [lst(newest - 2 * H), lst(newest - 20 * H, price=40), lst(newest - 3 * D, price=60),
            lst(newest - 9 * D, price=80)]
    st.save_snapshot("Nike", "www.vinted.dk", page, T0)
    s = st.stats(T0)["nike"]
    assert (s["day"], s["week"], s["exact"]) == (2, 3, True)
    assert s["median_eur"] == 40.0 and s["name"] == "Nike"


def test_busy_brand_is_scaled_to_a_day_not_capped_by_the_page(tmp_path):
    """96 listings within 4 hours = about 576 a day; the week stays unknown."""
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    page = [lst(newest - i * 150) for i in range(96)]          # one every 2.5 minutes
    st.save_snapshot("Nike", "www.vinted.dk", page, T0)
    s = st.stats(T0)["nike"]
    assert s["exact"] is False and 560 <= s["day"] <= 590
    assert s["week"] is None
    c = columns(s)
    assert c["day"].startswith("≈ ") and c["week"] == "после 2-й проверки"
    assert c["trend"] == "после 3-й проверки"


def test_other_brands_on_the_page_set_the_time_span(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    page = [lst(newest - i * 450, brand="Nike" if i % 2 else "Zara") for i in range(96)]   # 12 h
    st.save_snapshot("Nike", "www.vinted.dk", [l for l in page if l.brand == "Nike"], T0, page=page)
    assert 90 <= st.stats(T0)["nike"]["day"] <= 100           # 48 in 12 h → ~96 a day


def test_sites_add_up_and_latest_snapshot_wins(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - H)], T0 - 5 * H)
    st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - H), lst(newest - 2 * H)], T0)
    st.save_snapshot("Nike", "www.vinted.se", [lst(newest - 3 * H)], T0)
    assert st.stats(T0)["nike"]["day"] == 3


def test_week_and_trend_come_from_the_days_observed(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    newest = 1_000_000 + 30 * D
    st.add_clock_point(1_000_000, T0 - 30 * D, "www.vinted.dk")
    st.add_clock_point(newest, T0, "www.vinted.dk")
    for back in range(6, 0, -1):                              # six ordinary days: 10 a day
        now = T0 - back * D
        st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - back * D - k * H) for k in range(10)], now)
    st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - k * H) for k in range(20)], T0)   # today: 20
    s = st.stats(T0)["nike"]
    assert s["days"] == 7 and s["week"] == round((60 + 20) / 7 * 7)
    assert s["trend"] == 2.0
    c = columns(s)
    assert c["day"] == "20" and c["week"] == "≈ 80" and c["trend"] == "▲ больше обычного"


def test_trend_words():
    base = {"name": "X", "day": 10, "exact": True, "week": None, "days": 3, "median_eur": 30}
    assert columns({**base, "trend": 1.5})["trend"] == "▲ больше обычного"
    assert columns({**base, "trend": 0.5})["trend"] == "▼ меньше обычного"
    assert columns({**base, "trend": 1.0})["trend"] == "как обычно"
    assert columns({**base, "trend": None})["week"] == "после 2-й проверки"
    assert summarize({**base, "trend": 1.0}) == "за 24 ч: 10 · за 7 дней: после 2-й проверки · цена: €30 · как обычно"
    assert columns(None)["trend"] == "нажмите «Проверить»"


def test_each_site_has_its_own_clock(tmp_path):
    """A small site's newest id lags the big one: mixing them made every listing look brand-new."""
    st = StatsStore(tmp_path / "stats.db")
    st.add_clock_point(1_000_000, T0 - 10 * H, "www.vinted.fr")
    st.add_clock_point(1_036_000, T0, "www.vinted.fr")
    st.add_clock_point(900_000, T0 - 10 * H, "www.vinted.dk")
    st.add_clock_point(903_600, T0, "www.vinted.dk")
    assert abs(st.estimate_ts(901_800, "www.vinted.dk") - (T0 - 5 * H)) < 60
    assert abs(st.estimate_ts(1_018_000, "www.vinted.fr") - (T0 - 5 * H)) < 60


def test_old_snapshots_wait_for_a_recount_without_losing_anything(tmp_path):
    import sqlite3
    path = tmp_path / "stats.db"
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE clock (id INTEGER NOT NULL, ts INTEGER NOT NULL);
    CREATE TABLE snapshot (brand_key TEXT, name TEXT, domain TEXT, ts INTEGER, day INTEGER, week INTEGER,
                           full INTEGER, prices TEXT, PRIMARY KEY (brand_key, domain));
    CREATE TABLE feed (listing_id INTEGER PRIMARY KEY, brand_key TEXT, name TEXT, seen_at INTEGER);
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    INSERT INTO clock VALUES (5, 6);
    INSERT INTO snapshot VALUES ('nike', 'Nike', 'www.vinted.it', %d, 540, 545, 1, '12.00,14.00');
    INSERT INTO feed VALUES (1, 'nike', 'Nike', %d);
    INSERT INTO meta VALUES ('last_round', '%d');
    """ % (T0, T0, T0))
    db.commit()
    db.close()
    st = StatsStore(path)
    s = st.stats(T0)["nike"]
    assert s["day"] is None and s["stale"] and s["median_eur"] == 13.0 and s["feed_day"] == 1
    assert columns(s)["trend"] == "пересчитываю…"
    assert st.last_round() is None                         # the next round starts right away
    assert st._all("SELECT id, ts FROM clock") == [(5, 6)]  # collected data kept
    st.set_last_round(T0)
    assert StatsStore(path).last_round() == T0             # asked only once


class FakeClient:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def search(self, brand_ids, catalog_ids, page=1, search_text=None, **kw):
        self.calls.append(search_text)
        return self.pages.get(search_text, [])


def test_collector_round(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    st.add_clock_point(1_000_000, T0 - 2 * H)
    newest = 1_000_000 + 2 * H
    feed = [lst(newest - i, brand=b) for i, b in enumerate(["Ganni", "Ganni", "Zara", "Ganni"])]
    client = FakeClient({None: feed, "Nike": [lst(newest - 600), lst(newest - 1200)]})
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, ["Nike"]), client_for=lambda d: client,
                       sleep=lambda s: False, clock=lambda: T0)
    c.run_round()
    stats = st.stats(T0)
    assert stats["nike"]["day"] == 2                              # brand snapshot
    assert stats["ganni"]["feed_day"] == 3                        # discovered in the all-brands feed
    assert st.last_round() == T0


def test_check_now(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    client = FakeClient({"Arc'teryx": [lst(newest - H, brand="Arc'teryx", price=150)]})
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, []), client_for=lambda d: client,
                       sleep=lambda s: False, clock=lambda: T0)
    s = c.check_now("Arc'teryx")
    assert s["day"] == 1 and s["median_eur"] == 150


def test_collector_thread_stops_quickly(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, ["Nike"]), client_for=lambda d: FakeClient({}),
                       clock=lambda: T0)
    c.start()
    c.stop()
    assert not c.running


def test_only_listings_of_that_brand_are_counted(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    page = [lst(newest - H, brand="Nike"), lst(newest - 2 * H, brand="Zara"), lst(newest - 3 * H, brand="NIKE")]
    client = FakeClient({"Nike": page})
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, ["Nike"]), client_for=lambda d: client,
                       sleep=lambda s: False, clock=lambda: T0)
    assert c.check_now("Nike")["day"] == 2


def test_once_a_day_keeps_week_and_trend_before_todays_round(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    newest = 1_000_000 + 30 * D
    st.add_clock_point(1_000_000, T0 - 30 * D, "www.vinted.dk")
    st.add_clock_point(newest, T0, "www.vinted.dk")
    for back in range(7, 0, -1):                              # yesterday 20, the days before 10 each
        n = 20 if back == 1 else 10
        st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - back * D - k * H) for k in range(n)], T0 - back * D)
    s = st.stats(T0)["nike"]                                  # nothing collected today yet
    assert s["day"] == 20 and s["days"] == 7 and s["week"] == 80 and s["trend"] == 2.0
    assert st.stats(T0 + D)["nike"]["day"] == 20              # the computer was off for a day
    assert st._all("SELECT COUNT(*) FROM history") == [(7,)]


def test_restart_in_the_middle_goes_on_instead_of_starting_over(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    now = [T0]
    client = FakeClient({"Nike": [lst(1_000_000 + 10 * D)]})
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, ["Nike", "Zara"]), client_for=lambda d: client,
                       sleep=lambda s: client.calls[-1] == "Nike", clock=lambda: now[0])
    c.run_round()
    assert client.calls == [None, "Nike"] and st.last_round() is None
    now[0] += H
    client.calls.clear()
    c._sleep = lambda s: False
    c.run_round()
    assert client.calls == [None, "Zara"] and st.last_round() == T0 + H
    now[0] += D
    client.calls.clear()
    c.run_round()
    assert client.calls == [None, "Nike", "Zara"]             # the next day: everything


def test_no_internet_does_not_lose_the_whole_day(tmp_path):
    class Down:
        def search(self, *a, **kw):
            raise ConnectionError("down")
    st = StatsStore(tmp_path / "stats.db")
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, ["Nike"]), client_for=lambda d: Down(),
                       sleep=lambda s: False, clock=lambda: T0)
    c.run_round()
    assert st.last_round() is None and c._retry_at == T0 + 3 * H


def test_25_brands_a_day_all_get_their_turn(tmp_path):
    names = [f"Brand{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(180)]
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    now, asked = [T0], []

    class C:
        def search(self, b, c, search_text=None, **kw):
            asked.append(search_text)
            if search_text == names[0]:
                raise RuntimeError("HTTP 404")                # a brand that always fails must not block the rest
            return []
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, names), client_for=lambda d: C(),
                       sleep=lambda s: False, clock=lambda: now[0])
    seen = []
    for day in range(8):
        asked.clear()
        c.run_round()
        assert len(asked) == 26                                # the site's feed + 25 brands
        seen += asked[1:]
        now[0] += D
    assert set(seen) == set(names)
    assert len(st.stats(now[0])) == 179                        # every brand still shown, days after its check


def test_no_internet_does_not_use_up_the_turn(tmp_path):
    class Down:
        def search(self, *a, **kw):
            raise ConnectionError("down")
    st = StatsStore(tmp_path / "stats.db")
    c = StatsCollector(st, settings=lambda: ({"www.vinted.dk"}, ["Nike"]), client_for=lambda d: Down(),
                       sleep=lambda s: False, clock=lambda: T0)
    c.run_round()
    assert st.asked() == {} and st.batch(0) == []


def test_weekly_checks_give_week_and_trend(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    newest = 1_000_000 + 30 * D
    st.add_clock_point(1_000_000, T0 - 30 * D, "www.vinted.dk")
    st.add_clock_point(newest, T0, "www.vinted.dk")

    def check(back, step):                                     # a busy brand: the page covers only some hours
        st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - back * D - i * step) for i in range(96)], T0 - back * D)
    check(16, 300)
    assert columns(st.stats(T0 - 16 * D)["nike"])["week"] == "после 2-й проверки"
    check(8, 300)
    s = st.stats(T0 - 8 * D)["nike"]
    assert 1950 <= s["week"] <= 2100 and s["trend"] is None     # ~290 a day
    check(0, 150)
    s = st.stats(T0)["nike"]
    assert 1.9 <= s["trend"] <= 2.1 and s["days"] == 3


def test_a_site_dropped_from_the_settings_stops_counting(tmp_path):
    st = StatsStore(tmp_path / "stats.db")
    make_clock(st)
    newest = 1_000_000 + 10 * D
    st.save_snapshot("Nike", "www.vinted.dk", [lst(newest - 8 * D - H)], T0 - 8 * D)
    st.save_snapshot("Nike", "www.vinted.se", [lst(newest - H)], T0)
    assert st.stats(T0)["nike"]["day"] == 1
