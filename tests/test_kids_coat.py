"""The real case from the user: Vinted 'Manteau bleu marine 4 ans', Tartine et Chocolat, Kids > Boys."""
import json
import random
import re

from vinted_monitor.app import run_once
from vinted_monitor.card import build_card, strip_brand
from vinted_monitor.listing import Listing
from vinted_monitor.sizes import us_size
from vinted_monitor.vinted_parse import parse_item_page
from test_app import L, NOW, make

DESC_EN = ("Lined coat. 2 patch pockets. TARTINE & CHOCOLAT brand. In very good condition. "
           "Size 4 years / 104 cm. 5 €.")


def coat(**kw):
    base = dict(id=10984237411, domain="www.vinted.it", url="u", title="Manteau bleu marine 4 ans",
                brand="Tartine et Chocolat", size="4 years / 104 cm", price_eur=6.0, condition="very_good",
                color="Navy", category="Kids > Boys clothing > Outerwear > Coats > Trench coats",
                description="Manteau doublé. 2 poches plaquées. Marque TARTINE & CHOCOLAT. Très bon état. "
                            "Taille 4 ans / 104 cm. 5 €.")
    base.update(kw)
    return Listing(**base)


def test_brand_with_ampersand_instead_of_et_removed_whole():
    out = strip_brand("TARTINE & CHOCOLAT brand. Made by Tartine et Chocolat.", "Tartine et Chocolat")
    assert "tartine" not in out.casefold() and "chocolat" not in out.casefold() and "&" not in out


def test_kids_sizes():
    assert us_size("4 years / 104 cm", "clothing", "boys") == "4T"
    assert us_size("2 ans / 86 cm", "clothing", None) == "2T"
    assert us_size("8 years / 128 cm", "clothing", "girls") == "8"
    assert us_size("M / 8-10 years", "clothing", "boys") == "M"


def test_template_card_for_the_coat():
    card = build_card(coat(), "Navy blue coat 4 years", DESC_EN, random.Random(1))
    assert card.title == "Boys' Navy Blue Coat, Size 4T"
    desc, cond = card.body.split("\n\n")
    low = desc.casefold()
    for junk in ("&", "brand", "5 €", "€", "size", "104 cm", "condition"):
        assert junk not in low, junk
    assert "lined coat" in low and "patch pockets" in low
    assert re.match(r"(It's in very good condition|Very good pre-owned condition|It's in great shape overall)\.", cond)
    assert ".." not in card.body
    assert "zipper" not in card.body and "print" not in card.body   # never invent details
    assert card.price == "$5"


def test_breadcrumbs_from_item_page():
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": f"https://www.vinted.it/c/{i}"}
        for i, n in enumerate(["Home", "Kids", "Boys clothing", "Outerwear", "Coats", "Trench coats"])]}
    html = f'<script type="application/ld+json">{json.dumps(crumbs)}</script>'
    assert parse_item_page(html)["category"] == "Kids > Boys clothing > Outerwear > Coats > Trench coats"


def test_gemini_problem_reported_when_template_used(tmp_path):
    class Broken:
        def write(self, l, photos):
            self.last_error = "HTTP 401 ACCESS_TOKEN_TYPE_UNSUPPORTED"
            return None

        def quota_used_up(self):
            return False

    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.writer = Broken()
    for _ in range(3):
        run_once(cfg, deps, NOW)
    assert len(tg.posts) == 1
    assert any("Gemini" in w and "401" in w for w in tg.warnings)
