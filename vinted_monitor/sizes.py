"""EU → US size conversion. Letter sizes (S, M, L…) are never changed."""
from __future__ import annotations

import re

WOMEN_SHOES = {
    "35": "5", "35.5": "5.5", "36": "6", "36.5": "6.5", "37": "6.5", "37.5": "7",
    "38": "7.5", "38.5": "8", "39": "8.5", "39.5": "8.5", "40": "9", "40.5": "9.5",
    "41": "10", "41.5": "10", "42": "10.5", "42.5": "11", "43": "11.5",
}
MEN_SHOES = {
    "39": "6.5", "40": "7", "40.5": "7.5", "41": "8", "41.5": "8.5", "42": "8.5",
    "42.5": "9", "43": "9.5", "43.5": "10", "44": "10", "44.5": "10.5", "45": "11",
    "45.5": "11.5", "46": "12", "46.5": "12.5", "47": "12.5", "48": "13.5",
}
WOMEN_CLOTHING = {
    "32": "0", "34": "2", "36": "4", "38": "6", "40": "8", "42": "10",
    "44": "12", "46": "14", "48": "16",
}
MEN_CLOTHING = {
    "44": "34", "46": "36", "48": "38", "50": "40", "52": "42", "54": "44", "56": "46",
}

_AGE = re.compile(r"^(\d{1,2})\s*(years?|yrs?|y|ans|an|anni|anno|años|año|jahre|jahr|jaar|lat|let)\b", re.I)
_LETTER = re.compile(r"^(X{0,4}S|M|X{0,4}L|\d?XL|XXS|XXXL)$", re.IGNORECASE)


def us_size(size_title: str, kind: str, gender: str | None) -> str:
    """Return a US size for EU numeric sizes; anything else unchanged.

    Vinted size titles look like "M", "38", "M / 38 / 10" or "One size".
    """
    raw = (size_title or "").strip()
    first = raw.split("/")[0].strip()
    if _LETTER.match(first):
        return first.upper()
    age = _AGE.match(first)
    if age:  # kids: 2–4 years → 2T–4T, 5 years and up → "5", "6" …
        n = int(age.group(1))
        return f"{n}T" if n <= 4 else str(n)
    if gender in ("boys", "girls", "kids"):
        return raw
    number = first.replace(",", ".")
    if not re.fullmatch(r"\d{2}(\.5)?", number):
        return raw
    if kind in ("shoes", "clothing") and gender is None:
        return f"EU {number}"  # men's and women's tables differ; don't guess
    if kind == "shoes":
        table = MEN_SHOES if gender == "men" else WOMEN_SHOES
    elif kind == "clothing":
        table = MEN_CLOTHING if gender == "men" else WOMEN_CLOTHING
    else:
        return raw
    us = table.get(number)
    return f"US {us}" if us else raw
