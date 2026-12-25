"""Offline English detector based on common function words (no dependencies)."""
from __future__ import annotations

import re

STOPWORDS = {
    "en": set("the and with for in is it this of a an to are was very great good size worn condition fits "
              "has have on from as but no not perfect like new one only".split()),
    "it": set("il lo la le gli di da con per un una che è non molto come nuova nuovo usata usato taglia "
              "colore poche volte mai perfette ottime condizioni del della e in".split()),
    "fr": set("le la les des du de un une avec pour et est très bon état porté taille pas en sur "
              "neuf jamais".split()),
    "es": set("el la los las de del con para y es muy buen estado talla una un sin nuevo usado".split()),
    "de": set("der die das und mit für ist sehr gut zustand größe nicht ein eine neu getragen".split()),
    "nl": set("de het een met voor en is zeer goed maat niet nieuw gedragen".split()),
    "pt": set("o os as de do da com para e é muito bom estado tamanho um uma novo usado".split()),
}
_WORD = re.compile(r"[a-zàâäéèêëïîôöùûüçñßóíúå]+", re.I)


def is_english(text: str) -> bool:
    words = [w.casefold() for w in _WORD.findall(text or "")]
    if not words:
        return False
    scores = {lang: sum(w in sw for w in words) for lang, sw in STOPWORDS.items()}
    en = scores.pop("en")
    return en >= 2 and en > 1.5 * max(scores.values())
