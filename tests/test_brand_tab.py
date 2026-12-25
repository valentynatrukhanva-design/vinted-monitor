from vinted_monitor.brand_catalog import GROUPS, catalog_brands
from vinted_monitor.brands import all_brands, norm
from vinted_monitor.listing import Listing
from vinted_monitor.store import Store

DAY = 24 * 3600
NOW = 1_795_700_000


def test_groups_present_and_brands_known_to_autocomplete():
    assert {"Топ продаж", "Набирают популярность", "Классика", "Новые и нишевые"} <= set(GROUPS)
    known = {norm(b) for b in all_brands()}
    assert all(norm(b) in known for b in catalog_brands())


def lst(i, brand, price=20.0, currency="EUR"):
    return Listing(id=i, domain="www.vinted.it", url="u", title="t", brand=brand, size="M", price_eur=price,
                   currency=currency)


def test_brand_stats(tmp_path):
    st = Store(tmp_path / "s.db")
    for i in range(3):                       # this week: 3 Nike today
        st.observe(lst(i, "Nike", 20 + i * 10), NOW - 3600)
    st.observe(lst(10, "Nike", 100), NOW - 10 * DAY)   # previous week: 1
    st.observe(lst(0, "Nike", 999), NOW)               # same listing again: not counted twice
    st.observe(lst(20, "Arc'teryx", 600, "SEK"), NOW - 2 * DAY)
    stats = st.brand_stats(NOW)
    nike = stats["nike"]
    assert (nike["day"], nike["week"], nike["prev_week"]) == (3, 3, 1)
    assert nike["name"] == "Nike" and nike["median_eur"] == 30.0
    arc = stats["arcteryx"]
    assert arc["day"] == 0 and arc["week"] == 1 and 50 < arc["median_eur"] < 60   # SEK → €
