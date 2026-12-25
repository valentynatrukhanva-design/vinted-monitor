import random

import pytest

from vinted_monitor.card import build_card, strip_brand
from vinted_monitor.listing import Listing
from vinted_monitor.sizes import us_size


def make(**kw):
    base = dict(id=5012345678, domain="www.vinted.it",
                url="https://www.vinted.it/items/5012345678-vineyard-vines-felpa-zip-rosa",
                title="pink zip pullover", brand="Vineyard Vines", size="S", price_eur=30.0,
                condition="very_good", color="Rosa", category="Felpe", description="")
    base.update(kw)
    return Listing(**base)


def test_footer_link_has_no_brand_slug():
    card = build_card(make(), "pink zip pullover", "Nice.", random.Random(1))
    assert "vineyard" not in card.text().casefold()
    assert card.footer.endswith("https://www.vinted.it/items/5012345678")


def test_common_word_brand_keeps_ordinary_words():
    assert strip_brand("No gap at the waist. Gap hoodie, GAP logo.", "Gap") == "No gap at the waist. hoodie, logo."
    assert "only once" in strip_brand("Worn only once.", "Only")


def test_brand_strip_does_not_touch_condition_templates():
    l = make(brand="Rich", title="Rich pullover")
    bodies = [build_card(l, l.title, "Cozy fleece pullover with a collar.", random.Random(s)).body for s in range(40)]
    assert any("still rich" in b for b in bodies)


def test_curly_apostrophe_brand_removed():
    assert "levi" not in strip_brand("Vintage LEVI’S jeans", "Levi's").casefold()


@pytest.mark.parametrize("text", ["TOMMY sweater", "Classic Hilfiger knit"])
def test_partial_multiword_brand_removed(text):
    assert "tommy" not in strip_brand(text, "Tommy Hilfiger").casefold()
    assert "hilfiger" not in strip_brand(text, "Tommy Hilfiger").casefold()


def test_partial_brand_ignores_common_words():
    assert strip_brand("The north side has a face print", "The North Face") == "The north side has a face print"


def test_unknown_gender_keeps_eu_size():
    assert us_size("46", "clothing", None) == "EU 46"
    assert us_size("42", "shoes", None) == "EU 42"


def test_articles_are_correct():
    texts = " ".join(build_card(make(condition=None), "oversized hoodie", "", random.Random(s)).body for s in range(60))
    assert " a 8" not in texts and " a 8/10" not in texts
    assert "A oversized" not in texts
