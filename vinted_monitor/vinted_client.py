"""Talks to Vinted's internal JSON API (the same one the website uses)."""
from __future__ import annotations

import logging
import time

from . import pause
from .http import BROWSER_HEADERS, RETRY_STATUS, get_with_retry, status_reason
from .listing import Listing
from .vinted_parse import merge_details, parse_catalog, parse_item_page

log = logging.getLogger("vinted_monitor")
REFUSED = {403, 429}
RETRY = RETRY_STATUS - REFUSED      # repeating a refused request at once only makes the refusal last longer


class VintedError(RuntimeError):
    def __init__(self, text: str, status: int | None = None, reason: str = "") -> None:
        super().__init__(text)
        self.reason = reason or (status_reason(status) if status else "")


class VintedClient:
    def __init__(self, domain: str, session, sleep=time.sleep) -> None:
        self.domain = domain
        self.base = f"https://{domain}"
        self.session = session
        self.sleep = sleep
        self.tries = 4                # the monitor lowers it for a site that is already failing
        self._warm = False
        self.anon_id: str | None = None
        self.api_host = "https://api." + domain.removeprefix("www.")
        try:
            session.headers.update(BROWSER_HEADERS)
        except AttributeError:
            pass

    def _get(self, url: str, **kw):
        """Every request to Vinted goes through here. A human check ends it at once: no second try."""
        r = get_with_retry(self.session, url, sleep=self.sleep, tries=self.tries, retry=RETRY, **kw)
        if (getattr(r, "headers", None) or {}).get("cf-mitigated") == "challenge":
            pause.challenged()
            log.warning("%s asked for a human check (HTTP %s): no requests to any site for a day",
                        self.domain, r.status_code)
            raise VintedError(f"Vinted {self.domain} asked for a human check", r.status_code, pause.words(self.domain))
        return r

    def _refresh_cookies(self) -> None:
        r = self._get(self.base + "/")
        self.anon_id = (getattr(r, "headers", {}) or {}).get("x-anon-id") or self._cookie("anon_id") or self.anon_id
        self._warm = True

    def _cookie(self, name: str) -> str | None:
        try:
            return self.session.cookies.get(name)
        except Exception:  # several cookies with one name, or no cookie jar
            return None

    def _headers(self) -> dict:
        h = {"Accept": "application/json, text/plain, */*", "Origin": self.base, "Referer": self.base + "/"}
        token = self._cookie("access_token_web")
        if token:
            h["Authorization"] = f"Bearer {token}"
        if self.anon_id:
            h["X-Anon-Id"] = self.anon_id
        return h

    def _svc_search(self, brand_ids, catalog_ids, page, search_text, price_from=None, price_to=None):
        params = [("page", page), ("per_page", 96), ("order", "newest_first"),
                  ("price_from", price_from), ("price_to", price_to)]
        params += [("attribute_ids[brand]", b) for b in brand_ids]
        params += [("attribute_ids[catalog]", c) for c in catalog_ids]
        if search_text:
            params.append(("search_text", search_text))
        params = [(k, v) for k, v in params if v not in ("", None)]  # svc-catalogue: 400 on blank filters
        url = self.api_host + "/svc-catalogue/items"
        if not self._warm:
            self._refresh_cookies()
        r = self._get(url, params=params, headers=self._headers())
        if r.status_code in (401, 403):
            self._refresh_cookies()
            r = self._get(url, params=params, headers=self._headers())
        return r

    def _api(self, path: str, params=None):
        if not self._warm:
            self._refresh_cookies()
        r = self._get(self.base + path, params=params, headers=self._headers())
        if r.status_code == 401:
            self._refresh_cookies()
            r = self._get(self.base + path, params=params, headers=self._headers())
        return r

    def _respect_pause(self) -> None:
        if pause.left(self.domain):
            raise VintedError(f"{self.domain} is paused after a refusal", reason=pause.words(self.domain))

    def search(self, brand_ids: list[int], catalog_ids: list[int], page: int = 1,
               search_text: str | None = None, price_from: float | None = None,
               price_to: float | None = None) -> list[Listing]:
        self._respect_pause()
        r = self._svc_search(brand_ids, catalog_ids, page, search_text, price_from, price_to)
        if r.status_code in REFUSED:
            pause.refused(self.domain)
            h = getattr(r, "headers", None) or {}
            log.warning("%s refused the search: HTTP %s, server=%s, cf-mitigated=%s, x-datadome=%s, retry-after=%s, body=%r",
                        self.domain, r.status_code, h.get("server"), h.get("cf-mitigated"), h.get("x-datadome"),
                        h.get("retry-after"), (getattr(r, "text", "") or "")[:200])
            raise VintedError(f"Vinted {self.domain} search failed: HTTP {r.status_code}", r.status_code,
                              f"{pause.words(self.domain)} (код {r.status_code})")
        if r.status_code == 200:
            pause.answered(self.domain)
            return parse_catalog(r.json(), self.domain)
        if r.status_code in RETRY_STATUS:    # limited or broken: asking the old address too only adds requests
            raise VintedError(f"Vinted {self.domain} search failed: HTTP {r.status_code}", r.status_code)
        # legacy endpoint (before Sept 2026), kept as a fallback
        params = [("page", page), ("per_page", 96), ("order", "newest_first")]
        params += [("brand_ids[]", b) for b in brand_ids]
        params += [("catalog_ids[]", c) for c in catalog_ids]
        params += [(k, v) for k, v in (("price_from", price_from), ("price_to", price_to)) if v is not None]
        if search_text:
            params.append(("search_text", search_text))
        r = self._api("/api/v2/catalog/items", params)
        if r.status_code != 200:
            raise VintedError(f"Vinted {self.domain} search failed: HTTP {r.status_code}", r.status_code)
        return parse_catalog(r.json(), self.domain)

    def details(self, listing: Listing) -> Listing:
        self._respect_pause()
        r = self._api(f"/api/v2/items/{listing.id}")
        if r.status_code == 200:
            try:
                data = r.json()
            except ValueError:
                data = None
            if data and (data.get("item") or {}).get("description") is not None:
                return merge_details(listing, data)
        page = self._get(listing.url)
        if page.status_code in REFUSED:
            pause.refused(self.domain)
        if page.status_code != 200:
            raise VintedError(f"details for {listing.url} unavailable: HTTP {r.status_code}/{page.status_code}")
        found = parse_item_page(page.text, item_id=listing.id)
        return merge_details(listing, {"item": {
            "description": found["description"],
            "photos": [{"url": u} for u in found["photo_urls"]],
            "catalog_title": found["category"],
            "created_at_ts": found.get("created_ts"),
        }})

    def brand_id(self, name: str) -> int | None:
        self._respect_pause()
        r = self._api("/api/v2/brands", [("keyword", name)])
        if r.status_code != 200:
            return None
        try:
            brands = r.json().get("brands") or []
        except ValueError:
            return None
        want = " ".join(name.split()).casefold()
        for b in brands:
            if " ".join(str(b.get("title", "")).split()).casefold() == want:
                return int(b["id"])
        return None
