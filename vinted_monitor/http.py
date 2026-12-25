"""HTTP helpers: browser-like headers and retry with backoff."""
from __future__ import annotations

import time

BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,it;q=0.8",
}
RETRY_STATUS = {403, 429, 500, 502, 503, 504}
BACKOFF = (5, 15, 45, 90)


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
