import random
import re

import pytest

from test_ai_writer import lst
from vinted_monitor.ai_writer import item_text, parse_listing
from vinted_monitor.card import build_card, scrub_new_claims
from vinted_monitor.prompt import DEFAULT_PROMPT

NEW = re.compile(r"\b(brand[- ]new|never (been )?worn|unworn|new with|new without|tags?|like[- ]new|nwt|nwot)\b", re.I)

AI_NEW = """```
Women's Black Square-Neck Ruched Mini Dress, Size S

Brand new sleek black mini dress with a square neckline and side ruching for a fitted look.

New without tags. It has never been worn. The seams are neat and the fabric has no snags.

$5
```"""


def test_prompt_forbids_new_claims():
    assert "Never say the item is new" in DEFAULT_PROMPT
    assert "New with tags →" not in DEFAULT_PROMPT


@pytest.mark.parametrize("cond", ["new_with_tags", "new_without_tags"])
def test_gemini_is_told_very_good(cond):
    assert "Condition: Very good" in item_text(lst(condition=cond))


def test_new_claims_removed_from_ai_text():
    card = parse_listing(AI_NEW, lst(condition="new_without_tags"))
    assert not NEW.search(card.text()), card.text()
    cond = card.body.split("\n\n")[1]
    assert "very good condition" in cond.casefold() and "seams are neat" in cond


@pytest.mark.parametrize("cond", ["new_with_tags", "new_without_tags", "very_good"])
def test_template_never_says_new(cond):
    for seed in range(20):
        card = build_card(lst(condition=cond, brand="X"), "black dress",
                          "Come nuovo, mai indossato, con cartellino.", random.Random(seed))
        assert not NEW.search(card.body), card.body


def test_scrub_keeps_other_sentences():
    out = scrub_new_claims("Never worn, tags still on. The color is rich.")
    assert out.startswith("It's in very good condition.") and out.endswith("The color is rich.")
