"""Every Vinted country site, with the currency its prices are in."""
from __future__ import annotations

from typing import NamedTuple


class Site(NamedTuple):
    label: str
    currency: str


SITES: dict[str, Site] = {
    "www.vinted.it": Site("Италия", "EUR"),
    "www.vinted.ie": Site("Ирландия", "EUR"),
    "www.vinted.co.uk": Site("Великобритания", "GBP"),
    "www.vinted.fr": Site("Франция", "EUR"),
    "www.vinted.de": Site("Германия", "EUR"),
    "www.vinted.es": Site("Испания", "EUR"),
    "www.vinted.nl": Site("Нидерланды", "EUR"),
    "www.vinted.be": Site("Бельгия", "EUR"),
    "www.vinted.at": Site("Австрия", "EUR"),
    "www.vinted.lu": Site("Люксембург", "EUR"),
    "www.vinted.pt": Site("Португалия", "EUR"),
    "www.vinted.pl": Site("Польша", "PLN"),
    "www.vinted.cz": Site("Чехия", "CZK"),
    "www.vinted.sk": Site("Словакия", "EUR"),
    "www.vinted.hu": Site("Венгрия", "HUF"),
    "www.vinted.ro": Site("Румыния", "RON"),
    "www.vinted.hr": Site("Хорватия", "EUR"),
    "www.vinted.si": Site("Словения", "EUR"),
    "www.vinted.gr": Site("Греция", "EUR"),
    "www.vinted.lt": Site("Литва", "EUR"),
    "www.vinted.lv": Site("Латвия", "EUR"),
    "www.vinted.ee": Site("Эстония", "EUR"),
    "www.vinted.fi": Site("Финляндия", "EUR"),
    "www.vinted.se": Site("Швеция", "SEK"),
    "www.vinted.dk": Site("Дания", "DKK"),
}


def site_labels() -> dict[str, str]:
    return {d: f"{s.label} (.{d.split('vinted.', 1)[1]})" for d, s in SITES.items()}
