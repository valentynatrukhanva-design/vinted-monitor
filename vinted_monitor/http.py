"""HTTP helpers: a Chrome-shaped session, retry with backoff, captcha verdict."""
from __future__ import annotations

import logging
import time
from urllib.parse import urlencode

log = logging.getLogger("vinted_monitor")

try:
    from curl_cffi import requests as _cffi
except ImportError:                       # без curl_cffi работаем как раньше
    _cffi = None

CHROME = ("chrome131", "chrome124", "chrome120")
UA_FALLBACK = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")

BROWSER_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-GB,en;q=0.9",
}
HTML_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}
RETRY_STATUS = {403, 429, 500, 502, 503, 504}
BACKOFF = (5, 15, 45, 90)


def make_session(proxy: str | None = None):
    """A session whose TLS, HTTP/2 and header order are Chrome's."""
    if _cffi is None:
        import requests
        s = requests.Session()
        s.headers.update({"User-Agent": UA_FALLBACK, **BROWSER_HEADERS})
    else:
        s = None
        for name in CHROME:
            try:
                s = _cffi.Session(impersonate=name)
                break
            except Exception:
                continue
        if s is None:
            raise RuntimeError("curl_cffi knows none of: " + ", ".join(CHROME))
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    return s


def url_with(url: str, params) -> str:
    """Build the address keeping repeated keys: attribute_ids[brand]=1&attribute_ids[brand]=2."""
    pairs = [(k, v) for k, v in (params or []) if v is not None]
    if not pairs:
        return url
    return url + ("&" if "?" in url else "?") + urlencode(pairs, doseq=True)


def hget(r, name: str) -> str:
    h = getattr(r, "headers", None) or {}
    try:
        v = h.get(name)
        if v is not None:
            return v
    except Exception:
        pass
    low = name.casefold()
    try:
        for k, v in h.items():
            if k.casefold() == low:
                return v
    except Exception:
        pass
    return ""


def is_challenge(r) -> bool:
    """The answer is not data but «prove you are human»: Cloudflare or DataDome."""
    if hget(r, "cf-mitigated") == "challenge":
        return True
    status = int(getattr(r, "status_code", 0) or 0)
    if status not in (403, 429):
        return False
    ctype = hget(r, "content-type").casefold()
    head = (getattr(r, "text", "") or "")[:6000].casefold()
    if not ("html" in ctype or head.lstrip().startswith(("<!doctype", "<html"))):
        return False
    return ("captcha-delivery.com" in head or "cf-chl-" in head
            or "dd_cookie_test" in head or "captcha" in head)


def verdict(r) -> str:
    if is_challenge(r):
        return "challenge"
    status = int(getattr(r, "status_code", 0) or 0)
    if status == 429:
        return "ratelimit"
    if status >= 400:
        return "error"
    return "ok"


class NoResponse(ConnectionError):
    """No answer after all tries; .reason says what really happened, in the user's words."""

    def __init__(self, url: str, cause: BaseException | None) -> None:
        self.reason = network_reason(cause)
        super().__init__(f"no response from {url} ({type(cause).__name__}: {str(cause)[:300]})" if cause
                         else f"no response from {url}")


def network_reason(exc: BaseException | None) -> str:
    text = f"{type(exc).__name__} {exc}".casefold()
    if "nameresolution" in text or "getaddrinfo" in text or "failed to resolve" in text:
        return "не находится адрес сайта (DNS)"
    if "ssl" in text or "certificate" in text:
        return "не устанавливается защищённое соединение (SSL)"
    if "connecttimeout" in text or "connect timeout" in text:
        return "не удаётся соединиться, сайт молчит"
    if "timeout" in text or "timed out" in text:
        return "соединение есть, но ответа нет"
    if any(w in text for w in ("10054", "10053", "reset", "aborted", "remotedisconnected")):
        return "соединение обрывается"
    if "10061" in text or "refused" in text:
        return "в соединении отказано"
    if "proxy" in text:
        return "прокси не отвечает"
    return "нет ответа"


def status_reason(status: int) -> str:
    if status in (403, 429):
        return f"Vinted временно ограничил запросы (код {status})"
    if status >= 500:
        return f"сбой на стороне Vinted (код {status})"
    return f"Vinted ответил ошибкой (код {status})"


def get_with_retry(session, url, *, params=None, headers=None, tries=4, sleep=time.sleep, timeout=20,
                   retry=RETRY_STATUS):
    response, cause = None, None
    for attempt in range(tries):
        try:
            kw = {"headers": headers} if headers else {}
            response = session.get(url, params=params, timeout=timeout, **kw)
        except Exception as exc:  # network error: treat like a retryable status
            response, cause = None, exc
        if response is not None and response.status_code not in retry:
            return response
        if attempt < tries - 1:
            if sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)]):
                break  # an interruptible sleep returns True: «Стоп» was pressed
    if response is None:
        raise NoResponse(url, cause)
    return response
