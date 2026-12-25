"""One Vinted listing, as the rest of the program sees it."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Listing:
    id: int
    domain: str
    url: str
    title: str
    brand: str
    size: str
    price_eur: float
    condition: str | None = None   # new_with_tags | new_without_tags | very_good | good | satisfactory
    color: str | None = None
    category: str | None = None
    gender: str | None = None      # women | men | None
    description: str = ""
    photo_urls: list[str] = field(default_factory=list)
    created_ts: int | None = None
    currency: str = "EUR"                 # currency of price_eur until the app converts it
    original_price: str | None = None     # e.g. "127.50 PLN" when the site isn't in euro
