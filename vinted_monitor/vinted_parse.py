"""Turn Vinted JSON / HTML into Listing objects. Pure functions, no network.

Vinted has no public API; field names follow the site's internal JSON and
every field is treated as optional.
"""
from __future__ import annotations

import html as html_lib
import json
import re
from dataclasses import replace
from datetime import datetime

from .listing import Listing

STATUS_BY_ID = {6: "new_with_tags", 1: "new_without_tags", 2: "very_good", 3: "good", 4: "satisfactory"}
STATUS_WORDS = [
    ("new_with_tags", ("con cartellino", "with tags", "avec étiquette", "con etiqueta")),
    ("new_without_tags", ("senza cartellino", "without tags", "sans étiquette", "sin etiqueta")),
    ("very_good", ("ottime", "very good", "très bon", "muy bueno")),
    ("good", ("buone", "good", "bon état", "bueno")),
    ("satisfactory", ("discrete", "satisfactory", "satisfaisant", "satisfactorio")),
]


def _condition(status_id, status) -> str | None:
    try:
        if status_id is not None and int(status_id) in STATUS_BY_ID:
            return STATUS_BY_ID[int(status_id)]
    except (TypeError, ValueError):
        pass
    text = str(status or "").casefold()
    if not text:
        return None
    for key, words in STATUS_WORDS:
        if any(w in text for w in words):
            return key
    return None


def _price(raw) -> float:
    if isinstance(raw, dict):
        raw = raw.get("amount")
    try:
        return float(str(raw).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def _currency(raw, fallback: str = "EUR") -> str:
    if isinstance(raw, dict) and raw.get("currency_code"):
        return str(raw["currency_code"]).upper()
    return fallback


def _ts(raw) -> int | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    try:
        return int(datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return int(raw) if str(raw).isdigit() else None


def _photo_url(photo: dict | None) -> str | None:
    if not photo:
        return None
    return photo.get("full_size_url") or photo.get("url")


def _abs_url(url: str, domain: str) -> str:
    if url.startswith("http"):
        return url
    return f"https://{domain}{url if url.startswith('/') else '/' + url}"


def parse_catalog(data: dict, domain: str) -> list[Listing]:
    out = []
    for it in data.get("items") or []:
        if not isinstance(it, dict) or "id" not in it:
            continue
        photo = it.get("photo") or {}
        url = _photo_url(photo)
        title = str(it.get("title") or "")
        # svc-catalogue (from Sept 2026) puts brand / "size · condition" into item_box
        box = it.get("item_box") or {}
        first = str(box.get("first_line") or "").strip()
        second = [p.strip() for p in str(box.get("second_line") or "").split("·")]
        brand = it.get("brand_title") or (first if first and first != title else "")
        size = it.get("size_title") or (second[0] if second and second[0] else "")
        status = it.get("status") or (second[1] if len(second) > 1 else None)
        out.append(Listing(
            id=int(it["id"]),
            domain=domain,
            url=_abs_url(str(it.get("url") or f"/items/{it['id']}"), domain),
            title=title,
            brand=str(brand),
            size=str(size),
            price_eur=_price(it.get("price")),
            currency=_currency(it.get("price"), str(it.get("currency") or "EUR").upper()),
            condition=_condition(it.get("status_id"), status),
            photo_urls=[url] if url else [],
            created_ts=_ts((photo.get("high_resolution") or {}).get("timestamp")),
        ))
    return out


def merge_details(listing: Listing, data: dict) -> Listing:
    it = data.get("item") or data
    photos = [u for u in (_photo_url(p) for p in it.get("photos") or []) if u]
    brand = it.get("brand_title") or (it.get("brand_dto") or {}).get("title")
    return replace(
        listing,
        title=it.get("title") or listing.title,
        brand=brand or listing.brand,
        size=it.get("size_title") or listing.size,
        price_eur=_price(it["price"]) if it.get("price") else listing.price_eur,
        currency=_currency(it.get("price"), listing.currency),
        description=str(it.get("description") or listing.description),
        condition=_condition(it.get("status_id"), it.get("status")) or listing.condition,
        color=it.get("color1") or listing.color,
        category=it.get("catalog_branch_title") or it.get("catalog_title") or listing.category,
        photo_urls=photos or listing.photo_urls,
        created_ts=_ts(it.get("created_at_ts")) or listing.created_ts,
    )


_LDJSON = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
_OG_DESC = re.compile(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"', re.I)
_FLIGHT = re.compile(r'<script\b[^>]*>self\.__next_f\.push\((.*?)\)</script>', re.S)
_ROW = re.compile(r"^[0-9a-f]+:(.*)$", re.S)
_GALLERY_IMG = re.compile(r'<img\b[^>]*data-testid="item-photo-\d+[^"]*"[^>]*>', re.I)
_SRC = re.compile(r'\ssrc="([^"]+)"', re.I)


def _flight_objects(html: str):
    """JSON rows of the Next.js "Flight" payload (self.__next_f.push chunks)."""
    text = []
    for arg in _FLIGHT.findall(html):
        try:
            parts = json.loads(arg)
        except json.JSONDecodeError:
            continue
        text += [p for p in parts if isinstance(p, str)] if isinstance(parts, list) else []
    for line in "".join(text).split("\n"):  # rows may be split across pushes
        m = _ROW.match(line)
        body = m.group(1) if m else ""
        if body[:1] in ("[", "{"):
            try:
                yield json.loads(body)
            except json.JSONDecodeError:
                continue


def _photo_dicts(obj):
    if isinstance(obj, dict):
        photos = obj.get("photos")
        if isinstance(photos, list) and photos and all(isinstance(p, dict) and p.get("url") for p in photos):
            yield obj
        for v in obj.values():
            yield from _photo_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _photo_dicts(v)


def _unique(urls) -> list[str]:
    out: list[str] = []
    for u in urls:
        if u and u not in out:
            out.append(u)
    return out


def _flight_item(html: str, item_id: int | None) -> dict | None:
    found = [d for obj in _flight_objects(html) for d in _photo_dicts(obj)]
    if not found:
        return None
    if item_id is not None:
        exact = [d for d in found if str(d.get("id")) == str(item_id)]
        if exact:
            return max(exact, key=lambda d: len(d["photos"]))
    described = [d for d in found if d.get("description")]
    return max(described or found, key=lambda d: len(d["photos"]))


HOME_WORDS = {"home", "vinted", "accueil", "startseite", "inicio", "start", "strona główna", "domů", "főoldal"}


def _breadcrumbs(html: str) -> str | None:
    """Category path from the page's JSON-LD BreadcrumbList, e.g. "Kids > Boys clothing > Coats"."""
    for block in _LDJSON.findall(html):
        try:
            obj = json.loads(block)
        except json.JSONDecodeError:
            continue
        for node in obj if isinstance(obj, list) else [obj]:
            if isinstance(node, dict) and node.get("@type") == "BreadcrumbList":
                items = sorted(node.get("itemListElement") or [], key=lambda i: i.get("position", 0))
                names = [str(i.get("name") or (i.get("item") or {}).get("name") or "").strip() for i in items]
                names = [n for n in names if n and n.casefold() not in HOME_WORDS]
                if names:
                    return " > ".join(names)
    return None


def parse_item_page(html: str, item_id: int | None = None) -> dict:
    """Read a public item page: every photo (in order), description, category."""
    result = {"description": "", "photo_urls": [], "category": None, "created_ts": None}
    candidates: list[list[str]] = []

    item = _flight_item(html, item_id)
    if item:
        candidates.append(_unique(p.get("full_size_url") or p.get("url") for p in item["photos"]))
        result["description"] = str(item.get("description") or "")
        first = item["photos"][0] if item["photos"] else {}
        result["created_ts"] = (_ts(item.get("created_at_ts")) or _ts(item.get("created_at"))
                                or _ts((first.get("high_resolution") or {}).get("timestamp")))

    gallery = [_SRC.search(tag) for tag in _GALLERY_IMG.findall(html)]
    candidates.append(_unique(html_lib.unescape(m.group(1)) for m in gallery if m))

    for block in _LDJSON.findall(html):
        try:
            obj = json.loads(block)
        except json.JSONDecodeError:
            continue
        for node in obj if isinstance(obj, list) else [obj]:
            if isinstance(node, dict) and node.get("@type") == "Product":
                result["description"] = result["description"] or str(node.get("description") or "")
                images = node.get("image") or []
                candidates.append(_unique([images] if isinstance(images, str) else images))
                result["category"] = node.get("category")
    crumbs = _breadcrumbs(html)
    if crumbs:
        result["category"] = crumbs
    if not result["description"]:
        m = _OG_DESC.search(html)
        if m:
            result["description"] = html_lib.unescape(m.group(1))
    result["photo_urls"] = max(candidates, key=len) if candidates else []
    return result
