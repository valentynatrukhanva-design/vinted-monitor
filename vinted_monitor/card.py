"""Build the brand-free English card (title, description, condition, price)."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, replace

from .listing import Listing
from .pricing import listing_price
from .sizes import us_size

MAX_TITLE = 70

COLORS_IT = {
    "nero": "Black", "bianco": "White", "grigio": "Gray", "blu": "Blue", "azzurro": "Light Blue",
    "blu marino": "Navy", "rosso": "Red", "rosa": "Pink", "verde": "Green", "giallo": "Yellow",
    "arancione": "Orange", "viola": "Purple", "lilla": "Lilac", "marrone": "Brown", "beige": "Beige",
    "crema": "Cream", "argento": "Silver", "oro": "Gold", "kaki": "Khaki", "cachi": "Khaki",
    "bordeaux": "Burgundy", "turchese": "Turquoise", "menta": "Mint", "senape": "Mustard",
    "corallo": "Coral", "albicocca": "Apricot", "multicolore": "Multicolor",
}
EN_COLORS = {c.casefold() for c in COLORS_IT.values()} | {"grey", "navy", "tan", "olive", "ivory", "charcoal"}

WOMEN_WORDS = ("women", "woman", "womens", "ladies", "lady", "donna", "femme", "femmes", "mujer", "damen")
MEN_WORDS = ("men", "man", "mens", "uomo", "homme", "hommes", "hombre", "herren")
GIRLS_WORDS = ("girls", "girl", "bambina", "bambine", "fille", "filles", "niña", "niñas", "mädchen", "meisjes")
BOYS_WORDS = ("boys", "boy", "bambino", "bambini", "garçon", "garçons", "niño", "niños", "jungen", "jongens")
KIDS_WORDS = ("kids", "kid", "children", "child", "enfants", "enfant", "bambini", "niños", "kinder", "baby")
PREFIX = {"women": "Women's ", "men": "Men's ", "girls": "Girls' ", "boys": "Boys' ", "kids": "Kids' "}
SHOE_WORDS = ("shoe", "sneaker", "boot", "sandal", "heel", "loafer", "trainer", "scarpe", "stivali",
              "sandali", "mocassini", "sneakers", "décolleté", "chaussures")

CHATTER = re.compile(
    r"\b(ship|shipping|shipped|postage|spedizion\w*|bundle|discount|sconto|offers?|message me|dm\b|"
    r"swap|scambi|vinted|payment|paypal|negotiable|trattabil\w*|smoke[- ]free|pet[- ]free|"
    r"check my (other )?items|feel free to ask)",
    re.I,
)


@dataclass
class Card:
    title: str
    body: str
    price: str
    footer: str                 # Vinted price and link, sent as a separate short message
    note: str | None = None     # e.g. «Валюта PLN — проверь цену.», shown under the listing

    def text(self) -> str:
        """The listing exactly as it goes into the code block («Основы» cards have no price)."""
        return "\n\n".join(x for x in (self.title, self.body, self.price) if x)

    def caption(self) -> str:
        """The whole card as ONE Telegram message: listing block, currency note, Vinted link."""
        parts = [self.text()] + [x for x in (self.note, self.footer) if x]
        return "\n\n".join(parts)


_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def fit_caption(card: Card, limit: int) -> Card:
    """Shorten paragraph 1 (drop sentences from the middle, keep the first and the last)
    until the whole card fits into one Telegram caption."""
    if len(card.caption()) <= limit:
        return card
    first, _, rest = card.body.partition("\n\n")
    sentences = _SENTENCE.split(first.strip())
    while len(sentences) > 2:
        sentences.pop(-2)
        candidate = replace(card, body=" ".join(sentences) + ("\n\n" + rest if rest else ""))
        if len(candidate.caption()) <= limit:
            return candidate
    candidate = replace(card, body=" ".join(sentences) + ("\n\n" + rest if rest else ""))
    overflow = len(candidate.caption()) - limit
    if overflow > 0:  # still too long: cut paragraph 1 at a word boundary
        short = " ".join(sentences)
        short = short[: max(40, len(short) - overflow - 1)].rsplit(" ", 1)[0].rstrip(",;: ") + "."
        candidate = replace(card, body=short + ("\n\n" + rest if rest else ""))
    return candidate


SEP = r"[\s\-_.&'’‘]"
# Brand words that are also ordinary English words: matched only as Title Case / UPPER CASE
# when the brand is a single word, and never stripped on their own from multi-word brands.
COMMON_WORDS = set("""
gap only guess next boss vans fresh mango replay champion hunter coach express reserved
the north face new balance sport sports jeans design company collection club america american
original originals free people urban polo pull bear under stone island canada goose eagle banana
republic old navy and of by for kids girl boy home city line style
""".split())


CONNECTORS = {"et", "and", "und", "y", "e", "n", "&", "+"}
BRAND_WORD = r"(?:brand|marque|marca|marke|merk|marka)"


def _brand_patterns(brand: str) -> list[re.Pattern]:
    words = [w for w in re.split(SEP + "+", brand.strip()) if w and w.casefold() not in CONNECTORS]
    if not words:
        return []
    poss = "(?:['’]s)?"
    join = rf"{SEP}*(?:(?:&|and|et|und|y|e|n|\+){SEP}*)?"   # "Tartine et Chocolat" = "TARTINE & CHOCOLAT"
    core = join.join(re.escape(w) for w in words)
    patterns = []
    if len(words) == 1 and words[0].casefold() in COMMON_WORDS:
        w = words[0]
        forms = "|".join(re.escape(f) for f in {w[:1].upper() + w[1:].lower(), w.upper(), w})
        patterns.append(re.compile(rf"(?:\b(?:by|from)\s+)?\b(?:{forms})\b[®™©]?{poss}"))
    else:
        patterns.append(re.compile(rf"(?:\b(?:by|from|{BRAND_WORD})\s*:?\s+)?\b{core}\b[®™©]?{poss}"
                                   rf"(?:\s+{BRAND_WORD}\b)?", re.I))
    if len(words) > 1:
        for w in {words[0], words[-1]}:
            if len(w) >= 4 and w.casefold() not in COMMON_WORDS:
                patterns.append(re.compile(rf"\b{re.escape(w)}\b[®™©]?{poss}", re.I))
    return patterns


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"(?<!\.)\.(\s*\.)+(?!\.)", ".", text)   # "pockets. ." left after removing the brand
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    text = re.sub(r"([,;:])(?=[,.!?;:])", "", text)
    text = re.sub(r"^[ \t,.;:\-]+", "", text, flags=re.M)
    return text.strip()


def strip_brand(text: str, brand: str) -> str:
    if not text:
        return text
    for pattern in _brand_patterns(brand):
        text = pattern.sub("", text)
    return _tidy(text)


def _gender(l: Listing, *texts: str) -> str | None:
    if l.gender:
        return l.gender
    category = set(re.findall(r"[a-zà-ü]+", (l.category or "").casefold()))
    if category & set(GIRLS_WORDS):
        return "girls"
    if category & set(BOYS_WORDS):
        return "boys"
    if category & set(KIDS_WORDS):
        return "kids"
    blob = " ".join([l.title, l.category or "", *texts]).casefold()
    tokens = set(re.findall(r"[a-zà-ü]+", blob.replace("'s", "")))
    if tokens & set(WOMEN_WORDS):
        return "women"
    if tokens & set(MEN_WORDS):
        return "men"
    return None


def _kind(l: Listing, title_en: str) -> str:
    blob = f"{l.title} {title_en} {l.category or ''}".casefold()
    if any(w in blob for w in SHOE_WORDS):
        return "shoes"
    return "clothing"


def _color(l: Listing) -> str | None:
    c = (l.color or "").strip().casefold()
    if not c:
        return None
    if c in COLORS_IT:
        return COLORS_IT[c]
    return c.title() if c in EN_COLORS else None


def _item_words(title_en: str, l: Listing) -> str:
    t = strip_brand(title_en, l.brand) if l.brand else title_en
    t = re.sub(r"\b(size|sz|tg|taglia)\.?\s*[\w./]+", " ", t, flags=re.I)
    t = re.sub(r"\b(for\s+)?\d{1,2}[- ]?(years?|yrs?|year-olds?|y\.?o\.?|ans|anni|años|jahre|jaar|lat)\b(-olds?)?",
               " ", t, flags=re.I)
    t = re.sub(r"\b\d{2,3}\s?cm\b", " ", t, flags=re.I)
    words = [w for w in re.split(r"\s+", t) if w]
    gender = (set(WOMEN_WORDS) | set(MEN_WORDS) | set(GIRLS_WORDS) | set(BOYS_WORDS)
              | {"women's", "men's", "womens'", "mens'", "girls'", "boys'", "kids'"})
    words = [w for w in words if w.casefold().strip(",.-") not in gender]
    if l.size:
        words = [w for w in words if w.casefold() != l.size.casefold()]
    cleaned = " ".join(words).strip(" ,.-")
    return " ".join(w if any(ch.isdigit() for ch in w) else w[:1].upper() + w[1:].lower()
                    for w in cleaned.split())


def build_title(l: Listing, title_en: str) -> str:
    gender = _gender(l, title_en)
    item = _item_words(title_en, l)
    color = _color(l)
    if color and color.casefold() not in item.casefold():
        item = f"{color} {item}".strip()
    prefix = PREFIX.get(gender, "")
    size = us_size(l.size, _kind(l, title_en), gender) if l.size else ""
    tail = f", Size {size}" if size else ""
    head = f"{prefix}{item}".strip()
    if len(head) + len(tail) > MAX_TITLE:
        head = head[: MAX_TITLE - len(tail)].rsplit(" ", 1)[0]
    return head + tail


# Said elsewhere in the card (price line, title size, condition paragraph) or a brand leftover.
COVERED = re.compile(
    r"€\s?\d|\d\s?(€|eur\b|euro)|£\s?\d|\b(size|taglia|taille|talla|größe|grösse|maat|rozmiar)\b|\b\d{2,3}\s?cm\b"
    r"|\b(condition|état|etat|stato|estado|zustand|staat|stan)\b|\b(brand|marque|marca|marke|merk)\b",
    re.I)


def _clean_description(text: str, brand: str) -> str:
    text = re.sub(r"#\w+", "", text or "")
    if brand:
        text = strip_brand(text, brand)
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    kept = [s.strip() for s in sentences
            if s.strip() and not CHATTER.search(s) and not COVERED.search(s)
            and len(re.findall(r"[^\W\d_]{2,}", s)) >= 2]
    out = " ".join(kept)
    if out and out[-1] not in ".!?":
        out += "."
    return _tidy(out)


INTROS = [
    "{A} {thing} that is easy to style and comfortable to wear.",
    "This {thing} is a versatile piece that works for everyday outfits.",
    "A great {thing} with a clean look that pairs with almost anything.",
    "Here is a {thing} that is ready to become a go-to in your wardrobe.",
    "{A} {thing} with a classic shape and a comfortable fit.",
]

PLURAL_WORDS = ("shoe", "sneaker", "boot", "sandal", "heel", "loafer", "trainer", "jeans", "pants", "trousers",
                "shorts", "leggings", "joggers", "chinos", "tights", "scarpe", "stivali", "pantaloni")
LIKE_NEW = ("like new", "barely worn", "come nuov", "comme neuf", "als nieuw", "parfait état", "wie neu",
            "como nuevo", "jak nowe", "like-new")
OPENERS = {   # the user's rule: never call an item new — new items read as very good condition
    "very_good": ["{It_s} in very good condition.", "Very good pre-owned condition.", "{It_s} in great shape overall."],
    "good": ["{It_s} in good condition.", "{It_s} in good pre-owned condition."],
    "satisfactory": ["{It_s} in fair pre-owned condition."],
}
POSITIVES = [
    "The color is still rich with no fading",
    "there are no holes, stains or pilling",
    "the fabric keeps its shape and stretch",
    "the seams and stitching are all intact",
    "the fabric is clean and soft",
]
WEAR = {
    "good": ["with light signs of wash and wear", "showing only light wear from washing"],
    "satisfactory": ["with visible signs of wear, reflected in the price", "with noticeable wear from use"],
}


def _is_plural(l: Listing, title_en: str) -> bool:
    blob = f"{title_en} {l.title} {l.category or ''}".casefold()
    return any(w in blob for w in PLURAL_WORDS)


def _condition_key(l: Listing, description: str) -> str:
    c = l.condition or "very_good"
    return "very_good" if c in ("new_with_tags", "new_without_tags") else c


NEW_CLAIM = re.compile(
    r"\b(brand[- ]new|never (been )?worn|unworn|new with(out)? (the )?(original )?tags?|tags? (are )?(still )?"
    r"(attached|on)|(original|price) tags?|with(out)? (the )?tags|like[- ]new|nwt|nwot|new condition|"
    r"(is|are|it's|they're|its) (completely |still |totally )?new)\b", re.I)
_NEW_WORDS = re.compile(r"\b(brand[- ]new|never[- ]worn|unworn|like[- ]new|nwt|nwot)\b[,]?\s*", re.I)


def scrub_new_claims(paragraph: str, plural: bool = False) -> str:
    """Condition paragraph without any claim that the item is new (user rule)."""
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", paragraph.strip()) if x]
    kept = [x for x in sentences if not NEW_CLAIM.search(x)]
    if len(kept) == len(sentences):
        return paragraph.strip()
    opener = "They're in very good condition." if plural else "It's in very good condition."
    if not kept or not re.search(r"\bcondition|\bshape\b", kept[0], re.I):
        kept.insert(0, opener)
    return " ".join(kept)


def drop_new_words(text: str) -> str:
    """'Brand new sleek dress …' → 'Sleek dress …' (for titles and paragraph 1)."""
    out = _NEW_WORDS.sub("", text).strip()
    return out[:1].upper() + out[1:] if out else out


def _condition_paragraph(l: Listing, title_en: str, description: str, rng: random.Random) -> str:
    """RULE 4: reseller voice, no numeric score, positives (+ soft wear for good/fair)."""
    plural = _is_plural(l, title_en)
    words = ({"It": "They", "it": "they", "It_s": "They're", "it_is": "they're", "its": "their"} if plural
             else {"It": "It", "it": "it", "It_s": "It's", "it_is": "it's", "its": "its"})
    key = _condition_key(l, description)
    opener = rng.choice(OPENERS.get(key, OPENERS["very_good"])).format(**words)
    a, b = (x[0].lower() + x[1:] for x in rng.sample(POSITIVES, 2))
    detail = f"{a}, and {b}."
    if key in WEAR:
        detail = f"{a[0].upper() + a[1:]} {rng.choice(WEAR[key])}, and {b}." if rng.random() < 0.5 else \
            f"{(words['It_s'])} {rng.choice(WEAR[key])}, but {a}."
    return f"{opener} {detail[0].upper() + detail[1:]}"


def build_card(l: Listing, title_en: str, description_en: str, rng: random.Random) -> Card:
    """Template card (used when the AI writer is not available)."""
    title = build_title(l, title_en)
    desc = _clean_description(description_en, l.brand)
    if len(desc) < 40:
        thing = _item_words(title_en, l).lower() or "piece"
        intro = rng.choice(INTROS).format(A="An" if thing[:1] in "aeiou" else "A", thing=thing)
        desc = f"{intro} {desc}".strip()
    body = f"{desc}\n\n{_condition_paragraph(l, title_en, description_en, rng)}"
    return finish_card(l, title, body)


def finish_card(l: Listing, title: str, body: str, style: str = "progrev") -> Card:
    """Price, warning and the Vinted link are always computed here, never by the AI.
    «Основы» cards carry no price at all (the user sets it by hand)."""
    symbol = {"EUR": "€", "GBP": "£", "USD": "$"}.get(l.currency)
    shown = f"{symbol}{l.price_eur:.2f}" if symbol else f"{l.price_eur:.2f} {l.currency}"
    footer = f"Vinted: {shown} · https://{l.domain}/items/{l.id}"
    if style == "osnovy":
        return Card(title=title, body=body, price="", footer=footer, note=None)
    price, note = listing_price(l.price_eur, l.currency)
    return Card(title=title, body=body, price=f"${price}", footer=footer, note=note)


SCORES = {"new_with_tags": ["10"], "new_without_tags": ["10"], "very_good": ["9"], "good": ["8"],
          "satisfactory": ["7"], None: ["8", "8.5", "9"]}
SCORE_LINES = [
    "Condition is {s}/10: {a}, and {b}.", "It's a solid {s}/10 — {a}, and {b}.",
    "I'd put the condition at {s}/10, since {a} and {b}.", "Condition sits at {s}/10; {a}, and {b}.",
]


def build_card_osnovy(l: Listing, title_en: str, description_en: str, rng: random.Random) -> Card:
    """Template card for «Основы»: brand in the title, one paragraph with an X/10 score, size at the end."""
    title = build_title(l, title_en)
    if l.brand and l.brand.casefold() not in title.casefold():
        title = f"{l.brand} {title}"
    desc = _clean_description(description_en, "")
    if len(desc) < 40:
        thing = _item_words(title_en, l).lower() or "piece"
        intro = rng.choice(INTROS).format(A="An" if thing[:1] in "aeiou" else "A", thing=thing)
        desc = f"{intro} {desc}".strip()
    a, b = (x[0].lower() + x[1:] for x in rng.sample(POSITIVES, 2))
    score = rng.choice(SCORES.get(l.condition, SCORES[None]))
    condition = rng.choice(SCORE_LINES).format(s=score, a=a, b=b)
    size = title.rsplit(", Size ", 1)[1] if ", Size " in title else ""
    body = f"{desc} {condition}" + (f" Size {size}." if size else "")
    return finish_card(l, title, body, style="osnovy")
