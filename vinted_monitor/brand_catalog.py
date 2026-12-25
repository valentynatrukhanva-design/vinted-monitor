"""Curated brand groups for the «Бренды» tab (resale market knowledge; not live data)."""
from __future__ import annotations

GROUPS: dict[str, list[str]] = {
    "Топ продаж": [
        "Lululemon", "Nike", "Free People", "Madewell", "Patagonia", "The North Face", "Ralph Lauren", "Levi's",
        "Coach", "Kate Spade", "Michael Kors", "Anthropologie", "J.Crew", "Zara", "Adidas", "Arc'teryx", "Carhartt",
        "Vineyard Vines", "Tory Burch", "Alo Yoga", "Aritzia", "Abercrombie & Fitch", "American Eagle", "Tommy Hilfiger",
        "Columbia", "Under Armour", "Athleta", "Banana Republic", "Lilly Pulitzer", "Ugg", "Dr. Martens", "Birkenstock",
    ],
    "Набирают популярность": [
        "Salomon", "Hoka", "On Running", "Asics", "New Balance", "Vuori", "Alo Yoga", "Skims", "Ganni", "Sézane",
        "Carhartt WIP", "Stüssy", "Barbour", "Miu Miu", "Loewe", "The Frankie Shop", "Toteme", "Reformation",
        "Golden Goose", "Veja", "Arc'teryx", "Aimé Leon Dore", "Represent", "Fear of God Essentials", "Rotate Birger Christensen",
        "Jacquemus", "Kith", "Onitsuka Tiger", "Our Legacy", "Lemaire", "Rhude", "Abercrombie & Fitch",
    ],
    "Классика": [
        "Levi's", "Ralph Lauren", "Polo Ralph Lauren", "Burberry", "Barbour", "Lacoste", "Tommy Hilfiger", "Brooks Brothers",
        "L.L.Bean", "Pendleton", "Gant", "Fred Perry", "Dr. Martens", "Converse", "Timberland", "Wrangler", "Lee",
        "Champion", "Fila", "Gap", "Calvin Klein", "Hugo Boss", "Lands' End", "Eddie Bauer", "Filson", "Woolrich",
        "Diesel", "Guess", "Benetton", "Esprit",
    ],
    "Новые и нишевые": [
        "Vuori", "Rhone", "Ten Thousand", "Girlfriend Collective", "Outdoor Voices", "Varley", "Beyond Yoga", "Good American",
        "Agolde", "Rouje", "Holzweiler", "Axel Arigato", "Autry", "Casablanca", "Nanushka", "Faherty", "Tuckernuck",
        "Doen", "Babaton", "Wilfred", "Tna", "Everlane", "Re/Done", "Frame", "Mother", "Citizens of Humanity",
    ],
    "Люкс": [
        "Gucci", "Prada", "Louis Vuitton", "Chanel", "Dior", "Fendi", "Saint Laurent", "Balenciaga", "Bottega Veneta",
        "Celine", "Loewe", "Miu Miu", "Burberry", "Moncler", "Valentino", "Givenchy", "Versace", "Max Mara",
        "Brunello Cucinelli", "Loro Piana", "Acne Studios", "Isabel Marant", "Chloé", "Alexander McQueen",
    ],
    "Outdoor": [
        "Arc'teryx", "Patagonia", "The North Face", "Salomon", "Columbia", "Fjällräven", "Mammut", "Helly Hansen",
        "Canada Goose", "Haglöfs", "Norrøna", "Peak Performance", "Rab", "Marmot", "Mountain Hardwear", "Icebreaker",
        "Smartwool", "Jack Wolfskin", "Berghaus", "Montane", "Napapijri", "Woolrich", "Filson",
    ],
    "Спорт": [
        "Lululemon", "Nike", "Adidas", "Alo Yoga", "Vuori", "Gymshark", "Under Armour", "Puma", "New Balance", "Asics",
        "Hoka", "On Running", "Reebok", "Sweaty Betty", "Varley", "Beyond Yoga", "Athleta", "Fabletics", "Champion",
        "Salomon", "Saucony", "Brooks",
    ],
    "Деним": [
        "Levi's", "Agolde", "Mother", "Frame", "Citizens of Humanity", "Re/Done", "7 For All Mankind", "AG Jeans", "Paige",
        "True Religion", "Diesel", "G-Star Raw", "Nudie Jeans", "Wrangler", "Lee", "Acne Studios", "Good American",
        "Madewell", "Abercrombie & Fitch", "Edwin",
    ],
    "Скандинавия": [
        "Ganni", "Acne Studios", "Samsøe Samsøe", "Norse Projects", "Holzweiler", "Rotate Birger Christensen", "Stine Goya",
        "Baum und Pferdgarten", "Filippa K", "Tiger of Sweden", "Our Legacy", "Arket", "COS", "Hope", "Wood Wood",
        "Mads Nørgaard", "By Malene Birger", "Fjällräven", "Haglöfs", "Norrøna", "Peak Performance", "Rains",
    ],
}


def catalog_brands() -> list[str]:
    seen, out = set(), []
    for names in GROUPS.values():
        for n in names:
            if n not in seen:
                seen.add(n)
                out.append(n)
    return out
