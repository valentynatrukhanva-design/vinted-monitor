from vinted_monitor.cache import cache_size, clear_cache, human_size

KEEP = ["settings.json", "state.db", "state_osnovy.db", "stats.db", "prompt.txt", "prompt_osnovy.txt",
        "recent_texts.json"]


def make(tmp_path):
    photos, data = tmp_path / "photos", tmp_path / "data"
    for folder in ("2026-12-01_1_pink-hoodie", "Основы/2026-12-02_2_tank"):
        d = photos / folder
        d.mkdir(parents=True)
        (d / "1.jpg").write_bytes(b"x" * 5000)
        (d / "listing.txt").write_text("card", encoding="utf-8")
    data.mkdir()
    for name in KEEP:
        (data / name).write_text("keep", encoding="utf-8")
    (data / "monitor.log").write_bytes(b"log line\n" * 1000)   # bytes: same size on Windows
    (data / "download.tmp").write_text("junk", encoding="utf-8")
    return photos, data


def test_size_counts_only_removable_things(tmp_path):
    photos, data = make(tmp_path)
    size = cache_size(photos, data)
    assert size >= 10_000 + 9000 and size < 10_000 + 9000 + 200


def test_clear_removes_photos_and_junk_but_keeps_memory(tmp_path):
    photos, data = make(tmp_path)
    freed = clear_cache(photos, data)
    assert freed >= 19_000
    assert photos.exists() and list(photos.iterdir()) == []
    assert (data / "monitor.log").read_text(encoding="utf-8") == ""
    assert not (data / "download.tmp").exists()
    for name in KEEP:
        assert (data / name).read_text(encoding="utf-8") == "keep", name
    assert cache_size(photos, data) == 0


def test_missing_folders_are_fine(tmp_path):
    assert cache_size(tmp_path / "nope", tmp_path / "nope2") == 0
    assert clear_cache(tmp_path / "nope", tmp_path / "nope2") == 0


def test_human_size():
    assert human_size(0) == "0 КБ" and human_size(2048) == "2 КБ" and human_size(5 * 1024 * 1024) == "5.0 МБ"


def test_brand_statistics_untouched_by_clear_cache(tmp_path):
    """«Бренды → Ваша статистика» must look exactly the same after «Очистить кеш»."""
    from vinted_monitor.listing import Listing
    from vinted_monitor.stats import StatsStore
    photos, data = make(tmp_path)
    (data / "stats.db").unlink()                               # make() puts a text placeholder there
    now = 1_795_700_000
    st = StatsStore(data / "stats.db")
    st.add_clock_point(1_000_000, now - 10 * 86400)
    st.add_clock_point(1_000_000 + 10 * 86400, now)
    newest = 1_000_000 + 10 * 86400
    for brand in ("Lululemon", "Izod", "Arc'teryx"):
        st.save_snapshot(brand, "www.vinted.it",
                         [Listing(id=newest - k * 3600, domain="d", url="u", title="t", brand=brand, size="M",
                                  price_eur=30) for k in range(5)], now)
    st.set_last_round(now)
    before, last = st.stats(now), st.last_round()
    db_bytes = (data / "stats.db").read_bytes()
    for name in ("stats.db.tmp", "stats.bak"):                 # look like junk, but are protected
        (data / name).write_text("keep", encoding="utf-8")
    clear_cache(photos, data)
    after = StatsStore(data / "stats.db")
    assert after.stats(now) == before and after.last_round() == last
    assert (data / "stats.db").read_bytes() == db_bytes
    assert (data / "stats.db.tmp").exists() and (data / "stats.bak").exists()
