"""Children's items are never posted (user rule)."""
from __future__ import annotations

import re

from .listing import Listing

# First level of Vinted's category tree for kids, in the languages of the Vinted sites.
KIDS_ROOTS = {
    "kids", "children", "bambini", "enfants", "enfant", "niños", "ninos", "kinder", "kinderen", "dzieci",
    "děti", "deti", "detské", "gyerek", "gyerekek", "copii", "barn", "børn", "lapset", "vaikai", "vaikams",
    "bērni", "bērniem", "lapsed", "djeca", "dječje", "otroci", "παιδιά", "crianças", "criança", "baby",
}
KIDS_CATEGORY_WORDS = KIDS_ROOTS | {
    "boys", "girls", "ragazzo", "ragazza", "bambino", "bambina", "garçons", "garçon", "filles", "niño", "niña",
    "jungen", "mädchen", "jongens", "meisjes", "chłopcy", "dziewczynki",
}
KIDS_TITLE_WORDS = {
    "kids", "kid", "bambino", "bambina", "bambini", "enfant", "enfants", "niño", "niña", "niños", "kinder",
    "kinderen", "dziecięcy", "dziecięca", "baby", "bébé", "neonato", "neonata", "toddler", "junior",
}
AGE_SIZE = re.compile(
    r"\b\d{1,2}\s*(?:-\s*\d{1,2}\s*)?(years?|yrs?|ans|an|anni|anno|años|año|jahre|jahr|jaar|lat|let|"
    r"months?|mois|mesi|meses|monate|maanden|miesięcy)\b", re.I)


def _words(text: str | None) -> set[str]:
    return set(re.findall(r"[^\W\d_]+", (text or "").casefold()))


def is_kids(l: Listing) -> bool:
    if l.category:
        first = l.category.split(">")[0].strip().casefold()
        if first in KIDS_ROOTS or _words(l.category) & KIDS_CATEGORY_WORDS:
            return True
    if l.size and AGE_SIZE.search(l.size):
        return True
    return bool(_words(l.title) & KIDS_TITLE_WORDS)
