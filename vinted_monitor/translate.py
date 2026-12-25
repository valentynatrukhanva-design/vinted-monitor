"""DeepL API Free translator with a monthly character budget."""
from __future__ import annotations

from datetime import datetime, timezone

MONTHLY_LIMIT = 500_000


def _this_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


class DeepL:
    def __init__(self, api_key: str, store, session, monthly_limit: int = MONTHLY_LIMIT, month=_this_month):
        self.api_key = api_key
        self.store = store
        self.session = session
        self.limit = monthly_limit
        self.month = month
        host = "api-free.deepl.com" if api_key.endswith(":fx") else "api.deepl.com"
        self.url = f"https://{host}/v2/translate"

    def translate(self, texts: list[str]) -> list[str] | None:
        """Translate to US English. None when the monthly budget is used up."""
        if not any(t.strip() for t in texts):
            return list(texts)
        chars = sum(len(t) for t in texts)
        month = self.month()
        if self.store.deepl_chars(month) + chars > self.limit:
            return None
        r = self.session.post(
            self.url, timeout=30,
            headers={"Authorization": f"DeepL-Auth-Key {self.api_key}"},
            json={"text": texts, "target_lang": "EN-US"},
        )
        if r.status_code == 456:
            self.store.add_deepl_chars(month, self.limit)  # quota hit on DeepL's side
            return None
        if r.status_code != 200:
            raise RuntimeError(f"DeepL error HTTP {r.status_code}")
        self.store.add_deepl_chars(month, chars)
        return [t["text"] for t in r.json()["translations"]]
