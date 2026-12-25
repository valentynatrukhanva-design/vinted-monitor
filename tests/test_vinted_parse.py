import json
from pathlib import Path

from vinted_monitor.vinted_parse import merge_details, parse_catalog, parse_item_page

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_catalog_fields():
    items = parse_catalog(load("catalog.json"), "www.vinted.it")
    first = items[0]
    assert first.id == 5012345678
    assert first.domain == "www.vinted.it"
    assert first.brand == "Vineyard Vines"
    assert first.size == "S"
    assert first.price_eur == 29.5
    assert first.condition == "very_good"
    assert first.created_ts == 1795686000
    assert first.photo_urls == ["https://images1.vinted.net/t/a/f1/1.webp"]
    assert first.description == ""


def test_catalog_string_price_and_missing_fields():
    second = parse_catalog(load("catalog.json"), "www.vinted.it")[1]
    assert second.price_eur == 40.0
    assert second.url == "https://www.vinted.it/items/5012345679-sneakers-nike"
    assert second.photo_urls == []
    assert second.created_ts is None
    assert second.condition is None


def test_merge_details():
    base = parse_catalog(load("catalog.json"), "www.vinted.it")[0]
    full = merge_details(base, load("item.json"))
    assert full.description.startswith("Felpa in pile")
    assert full.photo_urls == [
        "https://images1.vinted.net/t/a/f1/1.webp",
        "https://images1.vinted.net/t/b/f1/2.webp",
        "https://images1.vinted.net/t/c/f800/3.webp",
    ]
    assert full.color == "Rosa"
    assert full.category == "Felpe con cappuccio e maglioni"
    assert full.created_ts == 1795683600
    assert full.condition == "very_good"


def test_merge_details_keeps_catalog_values_when_missing():
    base = parse_catalog(load("catalog.json"), "www.vinted.it")[0]
    full = merge_details(base, {"item": {}})
    assert full.photo_urls == base.photo_urls
    assert full.created_ts == base.created_ts


def test_item_page_fallback():
    data = parse_item_page((FIX / "item_page.html").read_text(encoding="utf-8"))
    assert data["description"] == "Pink half-zip fleece, size S. Barely worn."
    assert data["photo_urls"] == [
        "https://images1.vinted.net/t/x/f800/1.jpeg",
        "https://images1.vinted.net/t/y/f800/2.jpeg",
    ]
    assert data["category"] == "Hoodies & Sweatshirts"


def test_item_page_og_only():
    html = '<meta property="og:description" content="Only og &amp; text">'
    assert parse_item_page(html)["description"] == "Only og & text"
