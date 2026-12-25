"""Price rule (RULE 5 of the listing prompt).

EUR and GBP: price × 1.35 × 0.67 · USD: price × 0.67 ·
any other currency: the number × 1.35 × 0.67 plus a Russian warning line.
Rounded to the nearest whole dollar, .50 rounds up.
"""
from decimal import ROUND_HALF_UP, Decimal

EUR_TO_USD = Decimal("1.35")
FACTOR = Decimal("0.67")


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def usd_price(eur: float) -> int:
    return _round(Decimal(str(eur)) * EUR_TO_USD * FACTOR)


def listing_price(amount: float, currency: str) -> tuple[int, str | None]:
    """Dollar price for the card and an optional warning line (in Russian)."""
    currency = (currency or "EUR").upper()
    if currency == "USD":
        return _round(Decimal(str(amount)) * FACTOR), None
    price = usd_price(amount)
    if currency in ("EUR", "GBP"):
        return price, None
    return price, f"Валюта {currency} — проверь цену."
