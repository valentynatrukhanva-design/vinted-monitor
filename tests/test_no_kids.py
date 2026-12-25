import pytest

from vinted_monitor.app import run_once
from vinted_monitor.kids import is_kids
from vinted_monitor.listing import Listing
from test_app import L, NOW, make


def lst(**kw):
    base = dict(id=1, domain="www.vinted.it", url="u", title="Hoodie", brand="Nike", size="M", price_eur=10.0)
    base.update(kw)
    return Listing(**base)


@pytest.mark.parametrize("kw", [
    {"category": "Kids > Boys clothing > Outerwear > Coats"},
    {"category": "Bambini > Ragazza > Felpe"},
    {"category": "Enfants > Filles > Manteaux"},
    {"category": "Dzieci > Chłopcy"},
    {"size": "4 years / 104 cm"},
    {"size": "4 ans / 104 cm"},
    {"size": "18 mesi / 86 cm"},
    {"size": "12 months"},
    {"title": "Manteau enfant bleu marine"},
    {"title": "Felpa bambino Nike"},
    {"title": "Baby hoodie"},
])
def test_kids_detected(kw):
    assert is_kids(lst(**kw))


@pytest.mark.parametrize("kw", [
    {"category": "Women > Clothing > Jumpers"},
    {"category": "Men > Clothing > Hoodies"},
    {"size": "M / 38 / 10"},
    {"size": "42"},
    {"title": "Girlfriend jeans"},
    {"title": "Babydoll dress women"},
])
def test_adult_items_not_kids(kw):
    assert not is_kids(lst(**kw))


def test_kids_never_posted(tmp_path):
    items = [L(1, size="4 years / 104 cm"), L(2, title="Adult grey joggers women", price_eur=18.0),
             L(3, title="Navy coat", price_eur=6.0, category="Kids > Boys clothing")]
    cfg, deps, vinted, tg = make(tmp_path, items)
    assert run_once(cfg, deps, NOW) == 1
    assert tg.posts[0][1].footer.split(" · ")[1].endswith("/items/2")
    assert run_once(cfg, deps, NOW) == 0


def test_kids_found_only_on_item_page_skipped(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1, category=None)])
    vinted.extra = {1: {"category": "Kids > Girls clothing", "description": "Pretty coat for a little one."}}
    assert run_once(cfg, deps, NOW) == 0 and tg.posts == []
