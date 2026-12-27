"""Talks to Vinted's internal JSON API (the same one the website uses)."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path

from . import http, pause
from .http import BROWSER_HEADERS, HTML_HEADERS, RETRY_STATUS, get_with_retry, status_reason
from .listing import Listing
from .vinted_parse import merge_details, parse_catalog, parse_item_page

log = logging.getLogger("vinted_monitor")
REFUSED = {403, 429}
RETRY = RETRY_STATUS - REFUSED      # repeating a refused request at once only makes the refusal last longer


def _default_solver():
    """Клиент создали без решателя (фид статистики, боты и т.п.) — берём окно сами."""
    try:
        from . import solver as _solver
        fn = getattr(_solver, "solve", None)
        return fn if callable(fn) else None
    except Exception:
        log.debug("solver module not available", exc_info=True)
        return None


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
        self.solver = solver if solver is not None else _default_solver()
        self.jar = Path(jar) if jar else None
        self.lane = None
        self._lane_ready = False
        self._ua = ""                 # UA из окна проверки: им подписывается каждый запрос
        self._jar_seen = 0.0          # время последней версии файла кук, которую мы уже забрали
        self._catalog_page = hasattr(session, "proxies")   # real session only: tests must see one request
        try:
            session.headers.update(BROWSER_HEADERS)
        except AttributeError:
            pass
        if pool is not None:
            self._use_lane(pool.for_domain(domain))

    # --- headers that match the browser that solved the check ----------------
    def _apply_ua(self, ua: str) -> None:
        """Запомнить UA из окна и подогнать под него sec-ch-ua."""
        if not ua:
            return
        self._ua = ua
        try:
            self.session.headers["User-Agent"] = ua
            chrome = "131"
            if "Chrome/" in ua:
                chrome = ua.split("Chrome/", 1)[1].split(".", 1)[0]
            if "Edg/" in ua:
                self.session.headers["sec-ch-ua"] = (
                    f'"Chromium";v="{chrome}", "Microsoft Edge";v="{chrome}", '
                    '"Not-A.Brand";v="24"'
                )
            elif "Chrome/" in ua:
                self.session.headers["sec-ch-ua"] = (
                    f'"Chromium";v="{chrome}", "Google Chrome";v="{chrome}", '
                    '"Not-A.Brand";v="24"'
                )
            self.session.headers["sec-ch-ua-mobile"] = "?0"
            self.session.headers["sec-ch-ua-platform"] = '"Windows"'
        except Exception:
            log.debug("ua not applied", exc_info=True)

    # --- where the requests go out from -------------------------------------
    def _use_lane(self, lane) -> None:
        if lane is None:
            return
        self.lane = lane
        self.session = http.make_session(lane.proxy)
        try:
            self.session.headers.update(BROWSER_HEADERS)
        except AttributeError:
            pass
        self._warm, self.anon_id, self._lane_ready = False, None, True
        self._load_jar()
        if self._ua:
            self._apply_ua(self._ua)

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
            items = []
            jar = getattr(self.session.cookies, "jar", None)
            if jar is not None:
                for c in jar:
                    items.append({"name": str(c.name), "value": str(getattr(c, "value", c)), "domain": str(c.domain or "")})
            if not items:
                for name in list(self.session.cookies):
                    value = self.session.cookies.get(name) or ""
                    items.append({"name": str(name), "value": str(getattr(value, "value", value)), "domain": self.cookie_domain})
            if not items:
                log.warning("%s: cookies not saved, jar is empty", self.domain)
                return
            ua = self._ua
            if not ua:
                try:
                    ua = self.session.headers.get("User-Agent") or ""
                except Exception:
                    ua = ""
            path.write_text(json.dumps({"cookies": items, "ua": ua}), encoding="utf-8")
            self._jar_seen = path.stat().st_mtime
            log.info("%s: cookies saved, %d -> %s", self.domain, len(items), path.name)
        except Exception:
            log.warning("%s: cookies not saved", self.domain, exc_info=True)

    def _load_jar(self) -> None:
        path = self._jar_path()
        if path is None or not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        items = data if isinstance(data, list) else (data.get("cookies") or [])
        ua = "" if isinstance(data, list) else str(data.get("ua") or "")
        try:
            for item in items:
                self.session.cookies.set(item["name"], item["value"],
                                         domain=item.get("domain") or self.cookie_domain, path="/")
        except Exception:
            log.debug("cookies not loaded", exc_info=True)
        if ua:
            self._apply_ua(ua)
        try:
            self._jar_seen = path.stat().st_mtime
        except OSError:
            pass

    def _try_shared_jar(self, url: str, kw: dict):
        """Другой клиент этого же домена (поиск или статистика) мог уже решить проверку.

        У каждого клиента своя сессия, поэтому куки из окна другого клиента
        подхватываем из файла — второго окна и второго 403 не будет.
        """
        path = self._jar_path()
        if path is None:
            return None
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        if mtime <= self._jar_seen:
            log.info('%s: shared jar older than seen, skip', self.domain)
            return None
        self._load_jar()
        self._warm = True
        try:
            r = self._send(url, **kw)
            log.info('%s: shared jar -> HTTP %s challenge=%s', self.domain, r.status_code, http.is_challenge(r))
            return r
        except Exception:
            log.debug("shared jar request failed", exc_info=True)
            return None

    # --- one request + healing ----------------------------------------------
    def _send(self, url: str, **kw):
        """Единственное место, где запрос уходит в сеть.

        UA из окна проверки ставится поверх любых переданных заголовков:
        cf_clearance выдан именно этому браузеру, и с чужим UA он не работает.
        """
        if self._ua:
            h = dict(kw.get("headers") or {})
            h["User-Agent"] = self._ua
            kw["headers"] = h
        r = get_with_retry(self.session, url, sleep=self.sleep, tries=self.tries, retry=RETRY, **kw)
        if getattr(r, "status_code", 0) == 200:
            self._save_jar()
        return r

    # --- lock: одно окно на домен -------------------------------------------
    def _lock_path(self) -> str:
        return os.path.join(tempfile.gettempdir(), "vinted_solve_%s.lock" % self.domain)

    def _take_lock(self, wait: float = 120.0) -> bool:
        path = self._lock_path()
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return True
            except FileExistsError:
                try:
                    age = time.time() - os.path.getmtime(path)
                except OSError:
                    age = 0
                if age > 200:                      # замок от упавшего процесса
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                    continue
                time.sleep(2.0)
            except OSError:
                return False
        return False

    def _drop_lock(self) -> None:
        try:
            os.remove(self._lock_path())
        except OSError:
            pass

    def _solve(self) -> bool:
        if self.solver is None:
            log.warning("%s: no solver attached, cannot open the check window", self.domain)
            return False
        if not self._take_lock():
            log.warning("%s: another window for this site is still open, skipping", self.domain)
            return False
        try:
            # пока ждали замок, другой клиент мог решить проверку и положить куки в файл
            path = self._jar_path()
            if path is not None and path.exists():
                try:
                    if path.stat().st_mtime > self._jar_seen:
                        self._load_jar()
                        self._warm = True
                        log.info("%s: took cookies solved by another client", self.domain)
                        return True
                except OSError:
                    pass

            try:
                got = self.solver(self.base + "/catalog", self.lane.proxy if self.lane else None) or {}
            except Exception:
                log.warning("%s: challenge window failed", self.domain, exc_info=True)
                return False
            got = dict(got)
            ua = got.pop("_ua", None)
            if not got:
                log.warning("%s: challenge window gave no cookie", self.domain)
                return False
            if ua:
                self._apply_ua(ua)              # cf_clearance belongs to that very browser
            for name, value in got.items():
                try:
                    self.session.cookies.set(name, value, domain=self.cookie_domain, path="/")
                except Exception:
                    log.debug("cookie %s not set", name, exc_info=True)
            self._warm = True
            self._save_jar()
            log.info("%s: challenge solved, %d cookies kept (ua=%s, cf_clearance=%s)",
                     self.domain, len(got), bool(ua), bool(got.get("cf_clearance")))
            return True
        finally:
            self._drop_lock()

    def _retry_after_solve(self, url: str, kw: dict, attempts: int = 3):
        """Куки из окна начинают работать не мгновенно: пробуем несколько раз с паузой."""
        r = None
        for i in range(attempts):
            if i:
                self.sleep(3.0 + i * 2)
            try:
                r = self._send(url, **kw)
            except Exception:
                log.debug("retry after solve failed", exc_info=True)
                continue
            if not http.is_challenge(r):
                if i:
                    log.info("%s: check passed on retry %d", self.domain, i + 1)
                return r
            # как браузер: сначала главная, потом нужный адрес
            try:
                self._send(self.base + "/", headers=HTML_HEADERS)
            except Exception:
                log.debug("warm after solve failed", exc_info=True)
        return r if r is not None else self._send(url, **kw)

    def _get(self, url: str, **kw):
        """Every request to Vinted goes through here: shared jar → solve → another exit → rest."""
        r = self._send(url, **kw)
        if not http.is_challenge(r):
            return r
        log.warning("%s: human check (HTTP %s, server=%s, cf-mitigated=%s, x-datadome=%s)", self.domain,
                    r.status_code, http.hget(r, "server") or "-", http.hget(r, "cf-mitigated") or "-",
                    http.hget(r, "x-datadome") or "-")

        shared = self._try_shared_jar(url, kw)
        if shared is not None and not http.is_challenge(shared):
            log.info("%s: check passed with cookies from another client", self.domain)
            return shared

        if self._solve():
            r = self._retry_after_solve(url, kw)
            if not http.is_challenge(r):
                return r
        if self._next_lane():
            r = self._send(url, **kw)
            if not http.is_challenge(r):
                return r
        # Пауза только на этот сайт: остальные домены продолжают работать.
        pause.blocked(self.domain)
        log.warning("%s: human check not solved, pause until %s", self.domain, pause.words(self.domain))
        raise VintedError(f"Vinted {self.domain} asked for a human check", r.status_code,
                          pause.words(self.domain), challenge=True)

    # --- warm up -------------------------------------------------------------
    def _refresh_cookies(self) -> None:
        r = self._get(self.base + "/", headers=HTML_HEADERS)
        self.anon_id = http.hget(r, "x-anon-id") or self._cookie("anon_id") or self.anon_id
        if self._catalog_page:                    # the page the API calls come from, once per session
            self._get(self.base + "/catalog", headers=HTML_HEADERS)
            self._catalog_page = False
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
        if not self._warm:
            self._refresh_cookies()
        r = self._get(self.api_host + "/svc-catalogue/items", params=params, headers=self._headers())
        if r.status_code in (401, 403) and not http.is_challenge(r):
            self._refresh_cookies()
            r = self._get(self.api_host + "/svc-catalogue/items", params=params, headers=self._headers())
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
        """Vinted can call the brand shorter: "Lululemon" for "lululemon athletica"."""
        self._respect_pause()
        want = " ".join(name.split()).casefold()
        words = [w for w in want.split() if w]
        head = words[0] if words else ""
        tries = [name] + ([head] if len(words) > 1 else [])
        for keyword in tries:
            r = self._api("/api/v2/brands", [("keyword", keyword)])
            if r.status_code != 200:
                continue
            try:
                brands = r.json().get("brands") or []
            except ValueError:
                continue
            titles = [(" ".join(str(b.get("title", "")).split()).casefold(), b) for b in brands]
            for title, b in titles:
                if title == want:
                    return int(b["id"])
            for title, b in titles:
                if head and (title == head or title.startswith(head + " ")):
                    return int(b["id"])
        return None
