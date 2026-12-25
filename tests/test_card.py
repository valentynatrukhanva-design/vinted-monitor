import random
import re

import pytest

from vinted_monitor.card import build_card, strip_brand
from vinted_monitor.lang import is_english
from vinted_monitor.listing import Listing


def make(**kw):
    base = dict(
        id=1, domain="www.vinted.it", url="https://www.vinted.it/items/1-x",
        title="Vineyard Vines pink quarter zip fleece pullover women", brand="Vineyard Vines",
        size="S", price_eur=30.0, condition="very_good", color="Rosa",
        category="Felpe", description="",
    )
    base.update(kw)
    return Listing(**base)


@pytest.mark.parametrize("variant", ["Vineyard Vines", "VINEYARD VINES®", "vineyard-vines", "vineyardvines"])
def test_brand_removed_everywhere(variant):
    desc = f"Lovely {variant} pullover. Made by {variant}, super soft fleece with a 1/4 zip."
    l = make(title=f"{variant} pink zip pullover")
    card = build_card(l, l.title, desc, random.Random(1))
    text = (card.title + " " + card.body).casefold()
    assert "vineyard" not in text and "vines" not in text


def test_title_short_with_gender_color_size():
    l = make()
    card = build_card(l, l.title, "Soft fleece pullover with a quarter zip.", random.Random(1))
    assert card.title == "Women's Pink Quarter Zip Fleece Pullover, Size S"
    assert len(card.title) <= 70


def test_shoe_size_converted_in_title():
    l = make(title="Nike running shoes men", brand="Nike", size="43", category="Scarpe", color="Nero")
    card = build_card(l, l.title, "Running shoes.", random.Random(1))
    assert card.title.endswith("Size US 9.5")
    assert card.title.startswith("Men's Black")


def test_empty_description_still_has_body_and_rating():
    l = make(condition=None)
    card = build_card(l, l.title, "", random.Random(3))
    assert len(card.body) > 80
    assert "/10" not in card.body and "out of 10" not in card.body   # prompt RULE 4: no numeric score
    assert re.search(r"very good|great shape", card.body)              # not given → assume very good


def test_condition_varies_between_cards():
    l = make()
    bodies = {build_card(l, l.title, "Nice pullover.", random.Random(s)).body for s in range(6)}
    assert len(bodies) >= 4


def test_seller_chatter_and_hashtags_removed():
    desc = "Cozy fleece pullover in great shape. Shipping in 24h, bundle discount available! #vineyardvines #preppy"
    card = build_card(make(), "pink pullover", desc, random.Random(1))
    assert "Cozy fleece pullover" in card.body
    assert "Shipping" not in card.body and "#" not in card.body


def test_price_and_footer():
    card = build_card(make(price_eur=30.0), "pink pullover", "x", random.Random(1))
    assert card.price == "$27"
    assert card.footer == "Vinted: €30.00 · https://www.vinted.it/items/1"
    assert card.text().split("\n\n")[0] == card.title
    assert "$27" in card.text()


def test_new_with_tags_never_called_new():          # user rule: no «new» claims
    card = build_card(make(condition="new_with_tags"), "pink pullover", "x", random.Random(2))
    assert "tags" not in card.body.casefold() and "new" not in card.body.casefold()


def test_strip_brand_keeps_other_words():
    assert strip_brand("Made by Lululemon, size 4", "Lululemon") == "Made, size 4"


def test_is_english():
    assert is_english("A fitted black tank with a V-neck, great for the gym and it is in very good condition")
    assert not is_english("Felpa in pile con mezza zip, colore rosa, taglia S. Come nuova, usata poche volte")
    assert not is_english("Pull en laine avec col roulé, très bon état, porté deux fois")


def test_condition_is_separate_paragraph():
    card = build_card(make(), make().title, "Cozy fleece pullover with a collared neckline and long sleeves.", random.Random(7))
    desc, cond = card.body.split("\n\n")
    assert desc.startswith("Cozy") and re.match(r"(It's in very good condition|Very good pre-owned condition|It's in great shape overall)\.", cond)


@pytest.mark.parametrize("cond,start", [
    ("new_with_tags", "VG"), ("new_without_tags", "VG"),
    ("good", "It's in good"), ("satisfactory", "It's in fair pre-owned condition."),
])
def test_condition_openers_from_prompt(cond, start):
    card = build_card(make(condition=cond), "pink pullover", "Cozy fleece pullover with long sleeves.", random.Random(1))
    para = card.body.split("\n\n")[1]
    assert re.match(r"(It's in very good condition|Very good pre-owned condition|It's in great shape overall)\.", para) if start == "VG" else para.startswith(start)


def test_plural_items_use_theyre():
    l = make(title="Running sneakers", condition="very_good", category="Scarpe")
    card = build_card(l, "white running sneakers", "Light running sneakers with a mesh upper.", random.Random(1))
    assert card.body.split("\n\n")[1].startswith("They're in very good condition.")


def test_like_new_not_used():
    card = build_card(make(), "pink pullover", "Come nuova, usata due volte.", random.Random(1))
    assert "like-new" not in card.body and "new" not in card.body.split("\n\n")[1].casefold()


def test_no_capital_letters_mid_sentence():
    import re as _re
    for seed in range(40):
        for cond in ("very_good", "good", "satisfactory", None):
            body = build_card(make(condition=cond), "pink pullover", "Cozy fleece pullover.", random.Random(seed)).body
            assert not _re.search(r", (and|but) [A-Z]", body), body
