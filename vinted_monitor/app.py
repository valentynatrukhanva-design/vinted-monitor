"""Main loop: search → filter → details → translate → card → photos → Telegram."""
from __future__ import annotations

import hashlib
import logging
import random
import re
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import pause
from .ai_writer import WriterError
from .card import build_card, build_card_osnovy
from .config import Config, load_config, load_env
from .kids import is_kids
from .lang import is_english
from .listing import Listing
from .photos import image_hash, similar
from .photos import save_photos as _save_photos
from .telegram import PartialPost, TelegramError, brand_key

log = logging.getLogger("vinted_monitor")


@dataclass
class Deps:
    vinted: dict            # domain -> VintedClient
    telegram: object
    store: object
    deepl: object | None
    session: object
    save_photos: Callable = _save_photos
    rng: random.Random = field(default_factory=random.Random)
    sleep: Callable = time.sleep
    brand_ids: dict = field(default_factory=dict)   # (domain, brand) -> id | None
    on_posted: Callable | None = None                # called with a short info dict per posted card
    should_stop: Callable = lambda: False            # True once the user pressed «Стоп»
    rates: object | None = None                      # currency.Rates for non-euro sites (price filter)
    writer: object | None = None                     # ai_writer.GeminiWriter
    group: str = "Прогревы"                          # which Telegram group these parts post to
    last_reject: str | None = None                   # why the last listing was skipped (diagnostics)
    ai_failures: dict = field(default_factory=dict)  # listing id -> failed AI attempts
    site_failures: dict = field(default_factory=dict)  # domain -> failed searches in a row
    site_reasons: dict = field(default_factory=dict)   # domain -> why its last search failed
    report: dict = field(default_factory=dict)         # last check: reason -> count (see REPORT_WORDS)
    report_sites: dict = field(default_factory=dict)   # last check: domain -> {reason: count}
    last_post_ts: float | None = None                  # when this group last posted a card (this run)
    on_report: Callable | None = None                  # called with the report after each site (live line)


# what happened to the listings of one check, in the user's words (order = order of the checks)
REPORT_WORDS = {"found": "найдено", "posted": "отправлено", "sent": "уже были", "old": "старше периода",
                "brand": "другой бренд", "category": "не та категория", "price": "не та цена",
                "kids": "детские", "duplicate": "дубли", "photos": "фото не скачались",
                "ai": "Gemini не ответил, повторю", "error": "ошибка", "site_down": "сайт не ответил",
                "challenge": "просят проверку"}
NO_CARDS_REPORT_AFTER = 6 * 3600      # «⚙️ System» report when a running group posted nothing this long
SITE_GAP = (3.0, 7.0)                 # seconds between sites: an even step is a bot's signature


def report_line(report: dict) -> str:
    """«найдено 480 · отправлено 0 · уже были 410 · не та категория 52» — zeros left out."""
    parts = [f"{REPORT_WORDS[k]} {report[k]}" for k in REPORT_WORDS if report.get(k)]
    if not report.get("posted") and report.get("found"):
        parts.insert(1, "отправлено 0")
    line = " · ".join(parts) or "пока ничего не найдено"
    if report.get("_why"):
        line += f" ({report['_why']})"
    if report.get("_now"):                     # the check is still going
        line = f"проверяю {report['_now']} (сайт {report['_sites'].replace('/', ' из ')}) · {line}"
    return line


def report_text(reports: dict, build: int, running: bool, when: str) -> str:
    """The «Отчёт» window: every group, every site, in plain words."""
    lines = [f"Vinted Monitor, версия {build}. Отчёт на {when}.",
             "Мониторинг: " + ("работает" if running else "остановлен")]
    if not reports:
        lines += ["", "Проверок после запуска ещё не было. Нажмите «Старт», подождите минуту и откройте отчёт снова."]
    for group, r in reports.items():
        lines += ["", f"«{group}», последняя проверка", f"Всего: {report_line({**r, '_why': '', '_now': ''})}"]
        why = r.get("_site_why", {})
        for domain, site in r.get("_by_site", {}).items():
            text = why.get(domain) if site.get("site_down") else report_line(site)
            lines.append(f"• {domain.removeprefix('www.')}: {text or 'сайт не ответил'}")
        if r.get("_now"):
            lines.append(f"• сейчас проверяется {r['_now']} (сайт {r['_sites'].replace('/', ' из ')})")
        hint = "" if r.get("site_down") else _hint({k: v for k, v in r.items() if k in REPORT_WORDS})
        if hint and not r.get("_now"):
            lines.append(hint)
    return "\n".join(lines)


SITES_DOWN_EVERY = 6 * 3600
SITE_FAILS_BEFORE_WARNING = 3   # a single network hiccup is normal: say something only if it lasts


def _month(now: float) -> str:
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")


def _warn_once(deps: Deps, key: str, text: str) -> None:
    if not deps.store.flag(key):
        deps.store.set_flag(key)
        try:
            deps.telegram.warn(text)
        except Exception:
            log.exception("could not send warning")


def _catalog_filters(cfg: Config):
    ids = [int(c) for c in cfg.include_catalogs if str(c).isdigit()]
    words = [str(c).casefold() for c in cfg.include_catalogs if not str(c).isdigit()]
    return ids, words


def _passes_category(cfg: Config, l: Listing, include_words: list[str]) -> bool:
    blob = f"{l.title} {l.category or ''}".casefold()
    if any(str(w).casefold() in blob for w in cfg.exclude_catalogs):
        return False
    if include_words and not any(w in blob for w in include_words):
        return False
    return True


def _too_old(cfg: Config, l: Listing, now: float) -> bool:
    return l.created_ts is not None and now - l.created_ts > cfg.max_age_hours * 3600


def _eur(deps: Deps, l: Listing) -> float | None:
    if l.currency == "EUR":
        return l.price_eur
    if deps.rates is None:
        return None
    return deps.rates.to_eur(l.price_eur, l.currency)


def _price_ok(cfg: Config, deps: Deps, l: Listing) -> bool:
    if cfg.price_min is None and cfg.price_max is None:
        return True
    eur = _eur(deps, l)
    if eur is None:
        return True  # can't tell yet; checked again after conversion
    return (cfg.price_min is None or eur >= cfg.price_min) and (cfg.price_max is None or eur <= cfg.price_max)


def _price_params(cfg: Config, deps: Deps, domain: str) -> dict:
    """Price bounds in the site's own currency (Vinted filters before sending results)."""
    from .sites import SITES
    currency = SITES[domain].currency if domain in SITES else "EUR"
    out = {}
    for key, value in (("price_from", cfg.price_min), ("price_to", cfg.price_max)):
        if value is None:
            continue
        if currency == "EUR":
            out[key] = value
        elif deps.rates is not None:
            out[key] = deps.rates.from_eur(value, currency)
    return out


def _paged(cfg: Config, deps: Deps, now: float, call) -> list[Listing]:
    """Read up to cfg.pages result pages (newest first); stop at an empty page or one that is all too old."""
    found: list[Listing] = []
    for page in range(1, max(1, cfg.pages) + 1):
        if page > 1:
            if deps.should_stop():
                break
            deps.sleep(deps.rng.uniform(1.2, 2.6))    # a page turn costs a request: keep it slow
        batch = call(page)
        if not batch:
            break
        found += batch
        dated = [x for x in batch if x.created_ts is not None]
        if dated and len(dated) == len(batch) and all(_too_old(cfg, x, now) for x in batch):
            break
    return found


def _search(cfg: Config, deps: Deps, domain: str, client, catalog_ids: list[int], now: float = 0.0) -> list[Listing]:
    price = _price_params(cfg, deps, domain)
    if not cfg.brands:
        return _paged(cfg, deps, now, lambda page: client.search([], catalog_ids, page=page, **price))
    ids, unresolved = [], []
    for brand in cfg.brands:
        key = (domain, brand)
        if key not in deps.brand_ids:
            deps.brand_ids[key] = client.brand_id(brand)
        (ids.append(deps.brand_ids[key]) if deps.brand_ids[key] else unresolved.append(brand))
    found = _paged(cfg, deps, now, lambda page: client.search(ids, catalog_ids, page=page, **price)) if ids else []
    for brand in unresolved:
        if deps.should_stop():
            break
        deps.sleep(deps.rng.uniform(1.2, 2.6))  # gentle with Vinted: many sites × brands
        found += _paged(cfg, deps, now,
                        lambda page, b=brand: client.search([], catalog_ids, page=page, search_text=b, **price))
    return found


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:50] or "item"


def _notify(deps: Deps, l: Listing, card, folder: Path) -> None:
    if deps.on_posted:
        deps.on_posted({"brand": l.brand, "title": card.title, "price": card.price, "group": deps.group,
                        "url": f"https://{l.domain}/items/{l.id}", "folder": str(folder)})


def _norm(text: str) -> str:
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def text_fingerprint(l: Listing) -> str:
    """Same seller relisting the same thing gets a new id but keeps this."""
    raw = "|".join([brand_key(l.brand), _norm(l.title), _norm(l.size), f"{l.price_eur:.2f}", _norm(l.description)[:300]])
    return "t:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _duplicate(deps: Deps, l: Listing, fp: str, why: str) -> bool:
    if deps.store.has_fingerprint(fp):
        deps.store.mark_sent(l.id)
        log.info("duplicate (%s) skipped: %s", why, l.url)
        return True
    return False


AI_ATTEMPTS = 3


def _template_card(deps: Deps, l: Listing, now: float, style: str = "progrev"):
    if is_english(f"{l.title} {l.description}"):
        title_en, desc_en = l.title, l.description
    else:
        translated = deps.deepl.translate([l.title, l.description]) if deps.deepl else None
        if translated is None:
            reason = ("Лимит DeepL на этот месяц исчерпан — неанглийские объявления пропускаются."
                      if deps.deepl else "Нет ключа DeepL — неанглийские объявления по шаблону не собрать.")
            _warn_once(deps, f"deepl:{_month(now)}", reason)
            return None
        title_en, desc_en = translated
    build = build_card_osnovy if style == "osnovy" else build_card
    card = build(l, title_en, desc_en, deps.rng)
    return replace(card, footer=f"{card.footer} · шаблон")


def _write_card(deps: Deps, l: Listing, photos: list, now: float, style: str = "progrev"):
    """Gemini first; the template only when Gemini can't help today (or failed this item 3 times)."""
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    if deps.writer is None:
        _warn_once(deps, f"no-gemini:{day}", "Ключ Gemini не указан — карточки собираются по шаблону. "
                                             "⚙ Настройки → Подключения → Ключ Gemini.")
        return _template_card(deps, l, now, style)
    if getattr(deps.writer, "prompt_custom", False):
        _warn_once(deps, "prompt-custom-v2", "Ваш prompt.txt изменён вручную, поэтому новые правила о разных "
                                             "формулировках в него не добавлены. Чтобы взять новую версию, удалите "
                                             "prompt.txt (⚙ Настройки → Подключения → Изменить промт) и сохраните настройки.")
    try:
        card = deps.writer.write(l, photos)
    except WriterError as exc:
        _warn_once(deps, f"gemini-key:{day}", str(exc))
        return _template_card(deps, l, now, style)
    if card is not None:
        deps.ai_failures.pop(l.id, None)
        return card
    if deps.writer.quota_used_up():
        _warn_once(deps, f"gemini-quota:{day}", "Бесплатный лимит Gemini на сегодня исчерпан — до завтра "
                                               "карточки собираются по шаблону.")
        return _template_card(deps, l, now, style)
    deps.ai_failures[l.id] = deps.ai_failures.get(l.id, 0) + 1
    if deps.ai_failures[l.id] >= AI_ATTEMPTS:
        deps.ai_failures.pop(l.id, None)
        reason = getattr(deps.writer, "last_error", None) or "нет ответа"
        _warn_once(deps, f"gemini-fail:{day}:{reason[:40]}",
                   f"Gemini не смог написать карточку, она собрана по шаблону. Причина: {reason}")
        return _template_card(deps, l, now, style)
    return None  # Gemini hiccup: try this item again on the next check


def _brand_name(brand: str | None, wanted: list[str]) -> str:
    """The name from settings wins: Vinted may print the brand shorter (Lululemon vs lululemon athletica)."""
    name = " ".join((brand or "").split())
    if not name:
        return brand or ""
    k = name.casefold()
    for w in wanted:
        wk = " ".join(w.split()).casefold()
        if wk and (wk == k or wk.startswith(k + " ") or k.startswith(wk + " ")):
            return " ".join(w.split())
    return name


def _process(cfg: Config, deps: Deps, client, l: Listing, now: float, include_words: list[str]) -> bool:
    l = client.details(l)
    if _too_old(cfg, l, now):
        deps.last_reject = "old"
        return False
    if not _passes_category(cfg, l, include_words):
        deps.last_reject = "category"
        return False
    if is_kids(l):  # the category path is only known from the item page
        deps.store.mark_sent(l.id)
        deps.last_reject = "kids"
        return False
    fps = [text_fingerprint(l)]
    if _duplicate(deps, l, fps[0], "same text"):
        deps.last_reject = "duplicate"
        return False
    if not _price_ok(cfg, deps, l):
        deps.last_reject = "price"
        return False
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    folder = cfg.output_dir / f"{day}_{l.id}_{_slug(l.title)}"
    photos = deps.save_photos(l.photo_urls, folder, deps.session, sleep=deps.sleep)
    if l.photo_urls and not photos:
        log.warning("photos for %s could not be downloaded, will retry", l.url)
        deps.last_reject = "photos"
        return False
    first_photo = image_hash(photos[0]) if photos else None
    if first_photo:
        fps.append("p:" + first_photo)
        if any(similar(first_photo, h) for h in deps.store.photo_hashes()):
            deps.store.mark_sent(l.id)
            log.info("duplicate (same photo) skipped: %s", l.url)
            deps.last_reject = "duplicate"
            return False
    if deps.should_stop():
        return False
    card = _write_card(deps, l, photos, now, cfg.style)
    if card is None:
        deps.last_reject = deps.last_reject or "ai"
        return False
    if deps.should_stop():
        return False  # «Стоп» pressed: post nothing new, the card comes after the next start
    folder.mkdir(parents=True, exist_ok=True)
    note = f"\n\n{card.note}" if card.note else ""
    (folder / "listing.txt").write_text(f"{card.text()}{note}\n\n{card.footer}\n", encoding="utf-8")
    # Mark as sent BEFORE posting: if the result is unknown we would rather miss a card than send it twice.
    deps.store.mark_sent(l.id)
    for fp in fps:
        deps.store.add_fingerprint(fp, l.id)
    try:
        brand_topic = _brand_name(l.brand, cfg.brands)
        deps.telegram.post(brand_topic, card, photos)
    except PartialPost as exc:
        _warn_once(deps, f"partial:{l.id}", f"Фото отправлены, а текст карточки нет ({exc}). Текст: {folder / 'listing.txt'}")
        _notify(deps, l, card, folder)
        return True
    except TelegramError:
        deps.store.unmark_sent(l.id)       # Telegram refused: nothing was posted, safe to retry
        deps.store.remove_fingerprints(l.id)
        raise
    except Exception as exc:
        _warn_once(deps, f"unknown:{l.id}", f"Связь прервалась при отправке, не знаю, дошло ли объявление — "
                                            f"повторно не отправляю, чтобы не было дубля: {l.url} ({exc})")
        return False
    _notify(deps, l, card, folder)
    log.info("posted %s → %s", l.url, brand_topic)
    return True


def _brand_wanted(brand: str | None, wanted: set[str]) -> bool:
    """Vinted may print the brand shorter than the user wrote: Lululemon vs lululemon athletica."""
    k = brand_key(brand or "")
    if not k:
        return False
    if k in wanted:
        return True
    return any(w and (w.startswith(k) or k.startswith(w)) for w in wanted)


def run_once(cfg: Config, deps: Deps, now: float) -> int:
    catalog_ids, include_words = _catalog_filters(cfg)
    wanted = {brand_key(b) for b in cfg.brands}
    posted = 0
    deps.report, deps.report_sites = {}, {}
    if deps.last_post_ts is None:
        deps.last_post_ts = now

    def count(domain: str, reason: str, n: int = 1) -> None:
        deps.report[reason] = deps.report.get(reason, 0) + n
        site = deps.report_sites.setdefault(domain, {})
        site[reason] = site.get(reason, 0) + n

    def live(done: int, current: str | None) -> None:
        if deps.on_report:
            why = ", ".join(dict.fromkeys(r for r in deps.site_reasons.values() if r))
            deps.on_report({**deps.report, "_why": why,
                            "_by_site": {d: dict(r) for d, r in deps.report_sites.items()},
                            "_site_why": dict(deps.site_reasons), "_sites": f"{done}/{len(cfg.domains)}",
                            "_now": (current or "").removeprefix("www.")})

    for n, domain in enumerate(cfg.domains):
        if deps.should_stop():
            break
        live(n + 1, domain)
        client = deps.vinted[domain]
        # a site that did not answer last time gets one quick try: full retries took ~2.5 minutes per site
        client.tries = 1 if deps.site_failures.get(domain) else 4
        try:
            found = _search(cfg, deps, domain, client, catalog_ids, now)
        except Exception as exc:
            log.warning("search on %s failed: %s", domain, exc)
            if deps.should_stop():
                break          # «Стоп» interrupted the request: not a Vinted problem
            count(domain, "challenge" if getattr(exc, "challenge", False) else "site_down")
            deps.site_failures[domain] = deps.site_failures.get(domain, 0) + 1
            deps.site_reasons[domain] = getattr(exc, "reason", "") or "нет ответа"
            continue
        client.tries = 4
        deps.site_failures.pop(domain, None)
        deps.site_reasons.pop(domain, None)
        seen: set[int] = set()
        checked = rejected_by_category = 0
        count(domain, "found", len(found))
        for l in found:
            if deps.should_stop() or pause.left(domain):     # refused in the middle: the rest waits for next time
                break
            if l.brand:
                deps.store.add_brand(l.brand)   # grows the brand autocomplete in ⚙ Настройки
                deps.store.observe(l, now)      # statistics for the «Бренды» tab
            if l.id in seen:
                continue
            seen.add(l.id)
            if deps.store.is_sent(l.id):
                count(domain, "sent")
                continue
            if _too_old(cfg, l, now):
                count(domain, "old")
                continue
            if wanted and not _brand_wanted(l.brand, wanted):
                count(domain, "brand")
                continue
            if not _passes_category(cfg, l, []):
                count(domain, "category")
                continue
            if not _price_ok(cfg, deps, l):
                count(domain, "price")
                continue
            if is_kids(l):
                deps.store.mark_sent(l.id)  # children's items are never posted; don't look at it again
                count(domain, "kids")
                continue
            deps.last_reject = None
            checked += 1
            try:
                ok = _process(cfg, deps, client, l, now, include_words)
            except Exception as exc:
                if getattr(exc, "challenge", False):
                    log.warning("human check in the middle of %s: the rest of this site waits", domain)
                    count(domain, "challenge")
                    break
                log.exception("listing %s failed", l.url)
                ok, deps.last_reject = False, "error"
            posted += ok
            if ok:
                count(domain, "posted")
            elif deps.last_reject:
                count(domain, deps.last_reject)
            if deps.last_reject == "category":
                rejected_by_category += 1
            deps.sleep(deps.rng.uniform(1.0, 2.5))
        log.info("%s %s: found %d, checked %d, category-filtered %d", cfg.group, domain, len(found), checked,
                 rejected_by_category)
        if checked >= 2 and rejected_by_category == checked:
            day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
            _warn_once(deps, f"category-filter:{domain}:{day}",
                       f"{domain}: найдено {checked} объявлений, но все отсеяны фильтром категорий. "
                       "Если на этом сайте должны быть подходящие вещи — пришлите скриншот разработчику.")
        if n + 1 < len(cfg.domains) and not deps.should_stop():
            deps.sleep(deps.rng.uniform(*SITE_GAP))       # a pause between sites, not a metronome
    log.info("round %s: %s", cfg.group, report_line(deps.report))
    live(len(cfg.domains), None)
    _warn_silent_sites(cfg, deps, now)
    _report_if_quiet(cfg, deps, posted, now)
    return posted


def _warn_silent_sites(cfg: Config, deps: Deps, now: float) -> None:
    """One message for all sites that keep failing, with the real reason; at most once in 6 hours."""
    down = [d for d in cfg.domains if deps.site_failures.get(d, 0) >= SITE_FAILS_BEFORE_WARNING]
    if not down or deps.should_stop():
        return
    by_reason: dict[str, list[str]] = {}
    for d in down:
        by_reason.setdefault(deps.site_reasons.get(d, "нет ответа"), []).append(d.removeprefix("www."))
    lines = [f"Vinted не отвечает {SITE_FAILS_BEFORE_WARNING} проверки подряд или дольше: "
             f"{len(down)} из {len(cfg.domains)} сайтов."]
    lines += [f"• {reason}: {', '.join(sites)}" for reason, sites in by_reason.items()]
    lines.append("Программа продолжает пробовать сама.")
    _warn_once(deps, f"sites-down:{int(now // SITES_DOWN_EVERY)}", "\n".join(lines))


def _report_if_quiet(cfg: Config, deps: Deps, posted: int, now: float) -> None:
    """No card for hours while running: say in «⚙️ System» where the listings were filtered out."""
    if posted:
        deps.last_post_ts = now
        return
    if deps.should_stop() or now - (deps.last_post_ts or now) < NO_CARDS_REPORT_AFTER:
        return
    hours = round((now - deps.last_post_ts) / 3600)
    lines = [f"Отчёт «{cfg.group}»: {hours} ч без новых карточек. Последняя проверка:"]
    lines += [f"• {domain.removeprefix('www.')}: {report_line(r)}" for domain, r in deps.report_sites.items()]
    hint = _hint(deps.report)
    if hint:
        lines.append(hint)
    _warn_once(deps, f"no-cards:{cfg.group}:{int(now // NO_CARDS_REPORT_AFTER)}", "\n".join(lines))
    deps.last_post_ts = now          # the next report comes after another quiet stretch


def _hint(r: dict) -> str:
    """One plain sentence about the biggest reason, when there is an obvious one."""
    if not r.get("found"):
        return "Vinted ничего не вернул: проверьте бренды и сайты в настройках."
    reasons = {k: v for k, v in r.items() if k not in ("found", "posted")}
    if not reasons:
        return ""
    top = max(reasons, key=reasons.get)
    return {
        "sent": "Почти всё уже было отправлено раньше — новых объявлений просто не появилось.",
        "old": "Большинство объявлений старше периода поиска — его можно увеличить в настройках.",
        "brand": "Большинство объявлений других брендов: Vinted ищет и по упоминанию в тексте.",
        "category": "Большинство отсеяно фильтром категорий — проверьте выбранные категории.",
        "price": "Большинство отсеяно ценой — проверьте «Цена от/до».",
        "ai": "Gemini не отвечает — карточки ждут повтора.",
        "site_down": "Сайты Vinted не отвечали — проверьте интернет.",
        "challenge": "Vinted просит подтвердить, что вы человек — откройте окно проверки, когда оно появится.",
    }.get(top, "")


def main() -> None:
    import requests

    from . import http, solver
    from .proxy_pool import ProxyPool, read_file
    from .single_instance import acquire
    from .store import Store
    from .telegram import Telegram
    from .translate import DeepL
    from .vinted_client import VintedClient

    lock = acquire()  # noqa: F841 - held until the process exits
    if lock is None:
        sys.exit("Vinted Monitor уже запущен — вторая копия отправляла бы дубли.")
    root = Path.cwd()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(root / "monitor.log", encoding="utf-8")],
    )
    try:
        cfg = load_config(root / "config.yaml")
    except FileNotFoundError as exc:
        sys.exit(str(exc))
    env = load_env(root / ".env")
    token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        sys.exit("В файле .env нет TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID (см. .env.example)")
    store = Store(root / "state.db")
    pool = ProxyPool(read_file(root / "proxies.txt"), path=root / "proxies.json")
    session = requests.Session()
    from .currency import Rates
    deps = Deps(
        rates=Rates(requests.Session()),
        vinted={d: VintedClient(d, http.make_session(), pool=pool, solver=solver.solve, jar=root / "cookies")
                for d in cfg.domains},
        telegram=Telegram(token, chat, store, requests.Session()),
        store=store,
        deepl=DeepL(env["DEEPL_API_KEY"], store, requests.Session()) if env.get("DEEPL_API_KEY") else None,
        session=session,
    )
    log.info("Монитор запущен: %s, бренды: %s", ", ".join(cfg.domains), ", ".join(cfg.brands) or "все")
    while True:
        try:
            n = run_once(cfg, deps, time.time())
            log.info("проверка завершена, отправлено: %d", n)
        except Exception:
            log.exception("ошибка проверки")
        time.sleep(cfg.interval_seconds * random.uniform(0.8, 1.2))
