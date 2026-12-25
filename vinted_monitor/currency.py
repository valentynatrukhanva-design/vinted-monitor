"""Convert listing prices to euro (the price formula is in euro). ECB daily rates, no key."""
from __future__ import annotations

import logging
import re
import time

ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
# Used when the ECB file can't be loaded (units of currency per 1 euro, late 2026, approximate).
FALLBACK = {"GBP": 0.85, "PLN": 4.25, "CZK": 25.0, "HUF": 395.0, "RON": 5.0, "SEK": 11.2, "DKK": 7.46}
_CUBE = re.compile(r'currency=["\']([A-Z]{3})["\']\s+rate=["\']([0-9.]+)["\']')
log = logging.getLogger("vinted_monitor")


def parse_ecb(xml: str) -> dict[str, float]:
    return {cur: float(rate) for cur, rate in _CUBE.findall(xml)}


class Rates:
    def __init__(self, session, clock=time.time, max_age: float = 12 * 3600) -> None:
        self.session = session
        self.clock = clock
        self.max_age = max_age
        self.rates: dict[str, float] = {}
        self.loaded_at: float | None = None

    def _refresh(self) -> None:
        if self.loaded_at is not None and self.clock() - self.loaded_at < self.max_age:
            return
        self.loaded_at = self.clock()
        try:
            r = self.session.get(ECB_URL, timeout=20)
            rates = parse_ecb(r.content.decode("utf-8", "replace")) if r.status_code == 200 else {}
        except Exception:
            rates = {}
        if rates:
            self.rates = rates
        else:
            log.warning("ECB rates unavailable, using built-in rates")

    def to_eur(self, amount: float, currency: str) -> float:
        currency = (currency or "EUR").upper()
        if currency == "EUR":
            return amount
        self._refresh()
        rate = self.rates.get(currency) or FALLBACK.get(currency)
        if not rate:
            raise ValueError(f"неизвестная валюта {currency}")
        return round(amount / rate, 2)

    def from_eur(self, amount: float, currency: str) -> float:
        currency = (currency or "EUR").upper()
        if currency == "EUR":
            return amount
        self._refresh()
        rate = self.rates.get(currency) or FALLBACK.get(currency)
        if not rate:
            raise ValueError(f"неизвестная валюта {currency}")
        return round(amount * rate, 2)
