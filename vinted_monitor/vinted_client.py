"""Talks to Vinted's internal JSON API (the same one the website uses)."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from . import http, pause
from .http import BROWSER_HEADERS, HTML_HEADERS, RETRY_STATUS, get_with_retry, status_reason, url_with
from .listing import Listing
from .vinted_parse import merge_details, parse_catalog, parse_item_page

log = logging.getLogger("vinted_monitor")
REFUSED = {403, 429}
RETRY = RETRY_STATUS - REFUSED      # repeating a refused request at once only makes the refusal last longer


class VintedError(RuntimeError):
    def __init__(self, text: str, status: int | None = None, reason: str = "",
                 challenge: bool = False) -> None:
        super().__init__(text)
        self.reason = reason or (status_reason(status) if status else "")
        self.challenge = challenge      # True: Vinted wants a human check, not a rest


class VintedClient:
    def __init__(self, domain: str, session, sleep=time.sleep, pool=None, solver=None, jar=None) -> None:
        self.domain = domain
        self.base = f"https://{domain}"
        self.cookie_domain = "." + domain.removeprefix("www.")
        self.api_host = "https://api." + domain.removeprefix("www.")
        self.session = session
        self.sleep = sleep
        self.tries = 4                # the monitor lowers it for a site that is already failing
        self._warm = False
        self.anon_id: str | None = None
        self.pool = pool
        self.solver = solver
        self.jar = Path(jar) if jar else None
        self.lane = None
        try:
            session.headers.update(BROWSER_HEADERS)
        except AttributeError:
            pass
        if pool is not None:
            self.lane = pool.for_domain(domain)
            self._use_lane(self.lane, keep_session=False)

    # --- where the requests go out from -------------------------------------
    def _use_lane(self, lane, keep_session: bool = True) -> None:
        if lane is None:
            return
        if keep_session and lane is self.lane and getattr(self, "_lane_ready", False):
            return
        self.lane = lane
        self.session = http.make_session(lane.proxy)
        try:
            self.session.headers.update(BROWSER_HEADERS)
        except AttributeError:
            pass
        self._warm, self.anon_id, self._lane_ready = False, None, True
        self._load_jar()

    def _next_lane(self) -> bool:
        if self.pool is None:
            return False
        lane = self.pool.other(self.domain)
        if lane is None or lane is self.lane:
            return False
        self._use_lane(lane)
        log.info("%s: switching exit to %s", self.domain, lane.id)
        return True

    def _can_move(self) -> bool:
        return bool(self.pool is not None and any(l.ready and l is not self.lane for l in self.pool.lanes))

    # --- cookie jar ----------------------------------------------------------
    def _jar_path(self) -> Path | None:
        if self.jar is None:
            return None
        safe = "".join(ch if ch.isalnum() else "_" for ch in (self.lane.id if self.lane else "direct"))[:60]
        return self.jar / f"{self.domain}_{safe}.json"

    def _save_jar(self) -> None:
        path = self._jar_path()
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            items = [{"name": c.name, "value": c.value, "domain": c.domain or ""}
                     for c in self.session.cookies]
            path.write_text(json.dumps(items), encoding="utf-8")
        except Exception:
            log.debug("cookies not saved", exc_info=True)

    def _load_jar(self) -> None:
        path = self._jar_path()
        if path is None or not path.exists():
            return
        try:
            for item in json.loads(path.read_text(encoding="utf-8")):
                self.session.cookies.set(item["name"], item["value"],
                                         domain=item.get("domain") or self.cookie_domain, path="/")
        except Exception:
            log.debug("cookies not loaded", exc_info=True)

    # --- one request + healing ----------------------------------------------
    def _send(self, url: str, **kw):
        r = get_with_retry(self.session, url, sleep=self.sleep, tries=self.tries, retry=RETRY, **kw)
        if getattr(r, "status_code", 0) == 200:
            self._save_jar()
        return r

    def _solve(self) -> bool:
        if self.solver is None:
            return False
        try:
            cookies = self.solver(self.base + "/catalog", self.lane.proxy if self.lane else None) or {}
        except Exception:
            log.warning("%s: challenge window failed", self.domain, exc_info=True)
            return False
        if not cookies:
            return False
        for name, value in cookies.items():
            try:
                self.session.cookies.set(name, value, domain=self.cookie_domain, path="/")
            except Exception:
                log.debug("cookie %s not set", name, exc_info=True)
        self._warm = True
        self._save_jar()
        log.info("%s: challenge solved, %d cookies kept", self.domain, len(cookies))
        return True

    def _get(self, url: str, **kw):
        """Every request to Vinted goes through here: solve → move to another exit → rest."""
        r = self._send(url, **kw)
        if not http.is_challenge(r):
            return r
        log.warning("%s: human check (HTTP %s, x-datadome=%s, server=%s)", self.domain, r.status_code,
                    http.hget(r, "x-datadome") or "-", http.hget(r, "server") or "-")
        if self._solve():
            r = self._send(url, **kw)
            if not http.is_challenge(r):
                return r
        if self._next_lane():
            r = self._send(url, **kw)
            if not http.is_challenge(r):
                return r
        if self._can_move():
            pause.blocked(self.domain)          # there is somewhere else to go: this site rests alone
        else:
            pause.challenged()                  # nowhere to go: a quiet day for every site
        log.warning("%s: human check not solved, pause until %s", self.domain, pause.words(self.domain))
        raise VintedError(f"Vinted {self.domain} asked for a human check", r.status_code,
                          pause.words(self.domain), challenge=True)

    # --- warm up -------------------------------------------------------------
    def _refresh_cookies(self) -> None:
        r = self._get(self.base + "/", headers=HTML_HEADERS)
        self.anon_id = http.hget(r, "x-anon-id") or self._cookie("anon_id") or self.anon_id
        self._get(self.base + "/catalog", headers=HTML_HEADERS)   # the page the API calls come from
        self._warm = True
        self._save_jar()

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
        url = url_with(self.api_host + "/svc-catalogue/items", params)
        if not self._warm:
            self._refresh_cookies()
        r = self._get(url, headers=self._headers())
        if r.status_code in (401, 403) and not http.is_challenge(r):
            self._refresh_cookies()
            r = self._get(url, headers=self._headers())
        return r

    def _api(self, path: str, params=None):
        if not self._warm:
            self._refresh_cookies()
        url = url_with(self.base + path, params)
        r = self._get(url, headers=self._headers())
        if r.status_code == 401:
            self._refresh_cookies()
            r = self._get(url, headers=self._headers())
        return r

    def _respect_pause(self) -> None:
        if pause.left(self.domain):
            raise VintedError(f"{self.domain} is paused after a refusal", reason=pause.words(self.domain))

    def search(self, brand_ids: list[int], catalog_ids: list[int], page: int = 1,
               search_text: str | None = None, price_from: float | None = None,
               price_to: float | None = None) -> list[Listing]:
        self._respect_pause()
        r = self._svc_search(brand_ids, catalog_ids, page, search_text, price_from, price_to)
        if r.status_code == 200:
            pause.answered(self.domain)
            if self.pool:
                self.pool.good(self.lane)
            return parse_catalog(r.json(), self.domain)
        if r.status_code in REFUSED:
            pause.refused(self.domain)
            if self.pool:
                self.pool.bad(self.lane)
            h = getattr(r, "headers", None) or {}
            log.warning("%s refused the search: HTTP %s, server=%s, cf-mitigated=%s, x-datadome=%s, retry-after=%s, body=%r",
                        self.domain, r.status_code, h.get("server"), h.get("cf-mitigated"), h.get("x-datadome"),
                        h.get("retry-after"), (getattr(r, "text", "") or "")[:200])
            raise VintedError(f"Vinted {self.domain} search failed: HTTP {r.status_code}", r.status_code,
                              f"{pause.words(self.domain)} (код {r.status_code})")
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
