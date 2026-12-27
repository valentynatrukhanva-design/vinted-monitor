# vinted_monitor/solver.py
"""Окно WebView2: пройти проверку Cloudflare, ответить «Where do you live?», забрать все куки.

Руками:
    python -m vinted_monitor.solver "https://www.vinted.it/catalog" ""
    python -m vinted_monitor.solver "https://www.vinted.it/catalog" "http://user:pass@1.2.3.4:8080"
    python -m vinted_monitor.solver "https://www.vinted.it/catalog" "" "Italia"

Из программы: solver.solve(url, proxy) -> {"cf_clearance": ..., "_ua": ...}
Хук в exe: VintedMonitor.pyw зовёт solver.cli() при --solve-challenge.

Диагностика идёт в консоль (если она есть) и в %APPDATA%\\VintedMonitor\\solver.log.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.cookies import BaseCookie, Morsel
from urllib.parse import urlsplit

TIMEOUT = 240      # потолок: сколько секунд ждём проверку и вопрос о стране
POLL = 1.5         # как часто смотрим, что на экране
PICK_TRIES = 8     # сколько раз пробуем выбрать страну сами, потом ждём человека
RELOADS = 2        # сколько раз перезагрузить страницу, если cf_clearance не пришёл
NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW для Windows

_LOG_FILE = None   # путь к файлу лога

# Домен -> название страны так, как оно написано на странице Vinted
COUNTRIES = {
    "it": "Italia",
    "fr": "France",
    "de": "Deutschland",
    "es": "España",
    "pl": "Polska",
    "pt": "Portugal",
    "nl": "Nederland",
    "be": "België",
    "at": "Österreich",
    "lt": "Lietuva",
    "lv": "Latvija",
    "ee": "Eesti",
    "cz": "Česko",
    "sk": "Slovensko",
    "hu": "Magyarország",
    "ro": "România",
    "se": "Sverige",
    "fi": "Suomi",
    "dk": "Danmark",
    "gr": "Ελλάδα",
    "lu": "Luxembourg",
    "ie": "Ireland",
    "gb": "United Kingdom",
    "uk": "United Kingdom",
    "us": "United States",
    "ca": "Canada",
    "hr": "Hrvatska",
    "si": "Slovenija",
}

# Как ещё эта же страна может называться в списке
ALIASES = {
    "België": ("Belgique", "Belgium"),
    "United Kingdom": ("Great Britain", "UK"),
    "Česko": ("Czech Republic", "Czechia"),
    "Ελλάδα": ("Greece", "Ellada"),
    "Luxembourg": ("Lëtzebuerg",),
}


def _known_names() -> list[str]:
    names = set(COUNTRIES.values())
    for main, extra in ALIASES.items():
        names.add(main)
        names.update(extra)
    return sorted(names)


_KNOWN_JSON = json.dumps(_known_names(), ensure_ascii=False)


# --- JavaScript -------------------------------------------------------------

# Что сейчас на экране: 'challenge' | 'dialog' | 'ready' | 'loading'
JS_STATE = r"""
(known) => {
  const norm = (s) => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/\s+/g, ' ').trim().toLowerCase();

  const title = (document.title || '').toLowerCase();
  const body = document.body;
  const text = ((body && body.innerText) || '').trim();
  const low = text.toLowerCase();

  const chTitle = ['just a moment', 'подождите', 'attention required'];
  const chText = ['verify you are human', 'checking your browser',
                  'checking if the site connection is secure', 'проверка браузера',
                  'подтвердите, что вы человек', 'проверяем ваш браузер', 'проверка соединения'];
  const chSel = '#challenge-form, #challenge-running, #challenge-stage, #cf-please-wait, ' +
                '[id^="cf-chl-widget"], iframe[src*="challenges.cloudflare.com"]';

  if (chTitle.some(h => title.includes(h)) || chText.some(h => low.includes(h))) return 'challenge';
  try { if (document.querySelector(chSel)) return 'challenge'; } catch (e) {}

  if (document.readyState !== 'complete' || text.length < 20) return 'loading';

  const dlgText = ['where do you live', 'wo wohnst du', 'où habitez-vous', 'ou habitez-vous',
                   'dove vivi', 'где вы живёте', 'donde vives', 'waar woon je', 'var bor du',
                   'missä asut', 'kde žijete', 'kde zijete', 'gdzie mieszkasz', 'unde locuiești',
                   'hol laksz', 'kje živite', 'gdje živite', 'hvor bor du', 'πού μένετε',
                   'select your country', 'choose your country', 'выберите страну'];
  if (dlgText.some(h => low.includes(h))) return 'dialog';

  // список стран: в тексте сразу много известных названий
  let hits = 0;
  for (const n of (known || [])) {
    const k = norm(n);
    if (k && low.includes(k)) hits++;
    if (hits >= 4) return 'dialog';
  }

  return 'ready';
}
"""

# Выбрать страну: сначала в выпадающем списке, потом среди кнопок/строк.
# Возвращает текст выбранного пункта или пустую строку.
JS_PICK = r"""
(name, known) => {
  const norm = (s) => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/\s+/g, ' ').trim().toLowerCase();
  const want = norm(name);
  const knownSet = new Set((known || []).map(norm));

  const select = document.querySelector('select');
  if (select && want) {
    for (const opt of Array.from(select.options)) {
      const t = norm(opt.textContent);
      if (t === want || t.includes(want)) {
        select.value = opt.value;
        select.dispatchEvent(new Event('change', {bubbles: true}));
        return (opt.textContent || '').trim();
      }
    }
  }

  const nodes = Array.from(document.querySelectorAll(
    'button, a, li, label, [role="option"], [role="radio"], [role="button"], [role="listbox"] div, div[tabindex]'
  ));
  const items = nodes.filter((el) => {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const t = norm(el.innerText || el.textContent);
    return t.length > 0 && t.length <= 40;
  });

  let hit = null;
  if (want) {
    hit = items.find((el) => norm(el.innerText || el.textContent) === want) || null;
    if (!hit) hit = items.find((el) => norm(el.innerText || el.textContent).includes(want)) || null;
  }
  if (!hit && knownSet.size) {
    hit = items.find((el) => knownSet.has(norm(el.innerText || el.textContent))) || null;
  }
  if (!hit) return '';

  const text = (hit.innerText || hit.textContent || '').trim();
  hit.click();
  return text;
}
"""

# Нажать Continue / Weiter / Continua / Продолжить
JS_CONTINUE = r"""
(() => {
  const words = ['continue', 'continua', 'continuer', 'weiter', 'продолжить',
                 'doorgaan', 'fortsätt', 'fortsæt', 'jatka', 'pokračovat',
                 'kontynuuj', 'continuă', 'folytatás', 'nastavi', 'συνέχεια'];
  const els = Array.from(document.querySelectorAll(
    'button, [role="button"], input[type="submit"], a'
  ));
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0 || el.disabled) continue;
    const t = ((el.innerText || el.value || '') + '').trim().toLowerCase();
    if (words.includes(t)) { el.click(); return t; }
  }
  return '';
})()
"""

# Закрыть баннер про куки, если он перекрывает кнопки
JS_CONSENT = r"""
(() => {
  const words = ['accept all', 'accept all cookies', 'allow all', 'accetta tutti',
                 'alle akzeptieren', 'tout accepter', 'aceptar todo',
                 'aceitar tudo', 'alles accepteren', 'принять все', 'godta alle',
                 'acceptera alla', 'hyväksy kaikki', 'přijmout vše', 'zaakceptuj wszystkie'];
  const els = Array.from(document.querySelectorAll('button, [role="button"], a'));
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    const t = ((el.innerText || '') + '').trim().toLowerCase();
    if (words.includes(t)) { el.click(); return t; }
  }
  return '';
})()
"""


# --- Мелкие помощники -------------------------------------------------------

def _set_log_file() -> None:
    """Один раз вычислить путь к solver.log в %APPDATA%\\VintedMonitor."""
    global _LOG_FILE
    if _LOG_FILE:
        return
    try:
        base = os.path.join(os.environ.get("APPDATA", ""), "VintedMonitor")
        if os.path.isdir(base):
            _LOG_FILE = os.path.join(base, "solver.log")
    except Exception:
        _LOG_FILE = None


def _log(text: str) -> None:
    line = str(text).rstrip()
    stream = sys.stderr or sys.stdout
    if stream is not None:
        try:
            stream.write(line + "\n")
            stream.flush()
        except Exception:
            pass
    _set_log_file()
    if _LOG_FILE:
        try:
            with open(_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
        except Exception:
            pass


def _emit(text: str) -> None:
    """Напечатать строку JSON в stdout, если stdout вообще есть."""
    out = sys.stdout
    if out is None:
        return
    try:
        out.write(text + "\n")
        out.flush()
    except Exception:
        pass


def _js(window, script: str, default=None):
    try:
        return window.evaluate_js(script)
    except Exception:
        return default


def _add(out: dict, name, value) -> None:
    if name is None:
        return
    name = str(name).strip()
    if not name:
        return
    out[name] = "" if value is None else str(value)


def _eat(item, out: dict, depth: int = 0) -> None:
    """Разобрать любой вид куки и положить в out.

    Встречалось на практике:
      http.cookies.SimpleCookie  — словарь имя -> Morsel (так отдаёт pywebview)
      Morsel                     — одна кука
      dict {"name":..,"value":..} или {имя: значение} — старые версии
      CoreWebView2Cookie         — объект с Name / Value
      (имя, значение)            — пара
    """
    if item is None or depth > 4:
        return

    if isinstance(item, BaseCookie):
        for name, morsel in item.items():
            _add(out, name, getattr(morsel, "value", morsel))
        return

    if isinstance(item, Morsel):
        _add(out, getattr(item, "key", None), getattr(item, "value", None))
        return

    if isinstance(item, dict):
        low = {str(k).lower(): k for k in item.keys()}
        if "name" in low and "value" in low and not isinstance(
            item[low["value"]], (dict, list, tuple)
        ):
            _add(out, item[low["name"]], item[low["value"]])
            return
        for k, v in item.items():
            if isinstance(v, Morsel):
                _add(out, k, v.value)
            elif isinstance(v, (dict, list, tuple, BaseCookie)):
                _eat(v, out, depth + 1)
            else:
                _add(out, k, v)
        return

    if isinstance(item, (tuple, list)) and len(item) == 2:
        if isinstance(item[0], str) and not isinstance(
            item[1], (dict, list, tuple, BaseCookie)
        ):
            _add(out, item[0], item[1])
            return

    name = getattr(item, "Name", None) or getattr(item, "name", None) or getattr(item, "key", None)
    if name is not None:
        value = getattr(item, "Value", None)
        if value is None:
            value = getattr(item, "value", None)
        _add(out, name, value)
        return

    if isinstance(item, (list, tuple, set)):
        for sub in item:
            _eat(sub, out, depth + 1)


def _cookies_of(window, verbose: bool = False) -> dict:
    """Все куки окна как словарь имя -> значение, включая HttpOnly."""
    try:
        raw = window.get_cookies()
    except Exception as exc:
        _log(f"куки не читаются: {type(exc).__name__}: {exc}")
        raw = None

    out: dict[str, str] = {}
    if raw is not None:
        _eat(raw, out)

    if verbose:
        kinds = ""
        if isinstance(raw, (list, tuple)) and raw:
            kinds = ", ".join(sorted({type(x).__name__ for x in raw}))
        _log(f"куки: {type(raw).__name__}, прочитано {len(out)}, элементы: {kinds or '-'}")

    # добить тем, что видно самой странице (там нет HttpOnly, зато есть остальное)
    js = _js(window, "document.cookie", "") or ""
    extra = 0
    for part in str(js).split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k and k not in out:
            out[k] = v.strip()
            extra += 1
    if verbose and extra:
        _log(f"добрано со страницы: {extra}")

    return out


def _ua_of(window) -> str:
    return str(_js(window, "navigator.userAgent", "") or "").strip()


def _state(window) -> str:
    """'challenge' | 'dialog' | 'ready' | 'loading'"""
    script = "({})({})".format(JS_STATE.strip(), _KNOWN_JSON)
    res = _js(window, script, "")
    return str(res or "").strip().lower()


def _pick_country(window, country: str) -> str:
    script = "({})({}, {})".format(
        JS_PICK.strip(),
        json.dumps(country or "", ensure_ascii=False),
        _KNOWN_JSON,
    )
    res = _js(window, script, "")
    return str(res or "").strip()


def _country_for(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if "." not in host:
        return ""
    return COUNTRIES.get(host.rsplit(".", 1)[-1], "")


def _mask(proxy: str) -> str:
    p = proxy.strip()
    if "@" in p and ":" in p.rsplit("@", 1)[0]:
        head, tail = p.rsplit("@", 1)
        return head.rsplit(":", 1)[0] + ":***@" + tail
    return p


def _proxy_arg(proxy: str) -> str:
    p = proxy.strip()
    if not p:
        return ""
    if "://" not in p:
        p = "http://" + p
    return f'--proxy-server="{p}"'


# --- Главный цикл окна ------------------------------------------------------

def _run(window, country: str, timeout: int, closed: dict) -> dict:
    started = time.time()
    deadline = started + timeout

    picked = ""
    had_dialog = False
    solved = False
    quiet = 0          # сколько опросов подряд страница спокойная
    tries = 0
    reloads = 0
    last = ""

    while time.time() < deadline and not closed.get("yes"):
        state = _state(window)
        if state != last:
            _log(f"экран: {state or 'непонятно'}")
            last = state

        # 1. Вопрос про страну — отвечаем сами, сколько получится
        if state == "dialog":
            had_dialog = True
            quiet = 0
            tries += 1
            if tries <= PICK_TRIES:
                got = _pick_country(window, country if not picked else "")
                if got:
                    picked = got
                    _log(f"picked: {got}")
                time.sleep(1.5)
                _js(window, JS_CONSENT)
                hit = _js(window, JS_CONTINUE, "")
                if hit:
                    _log(f"нажал: {hit}")
                time.sleep(2.5)
                continue
            time.sleep(POLL)
            continue

        # 2. Проверка Cloudflare — её проходит человек, просто ждём
        if state == "challenge":
            quiet = 0
            time.sleep(POLL)
            continue

        # 3. Обычная страница
        if state == "ready":
            if "cf_clearance" in _cookies_of(window):
                solved = True
            quiet += 1
            if solved and quiet >= 2:
                break                      # проверка пройдена, страница открылась
            # cf_clearance не пришёл: перезагружаем страницу, иногда его дают на втором заходе
            if not solved and reloads < RELOADS and quiet >= 2 and time.time() - started >= 4:
                reloads += 1
                quiet = 0
                _log(f"cf_clearance нет — перезагружаю страницу ({reloads}/{RELOADS})")
                _js(window, "location.reload(); true")
                time.sleep(POLL)
                continue
            if had_dialog and quiet >= 3:
                break                      # страна выбрана, куки уже есть
            if quiet >= 5 and time.time() - started >= 12:
                break                      # проверки не было вовсе
        else:
            quiet = 0                      # страница ещё грузится

        time.sleep(POLL)

    if not closed.get("yes"):
        time.sleep(2.0)

    cookies = _cookies_of(window, verbose=True) if not closed.get("yes") else _cookies_of(window)
    if not closed.get("yes"):
        # куки могли прийти чуть позже — пробуем ещё раз и берём, где больше
        time.sleep(2.0)
        again = _cookies_of(window, verbose=False)
        if len(again) > len(cookies):
            cookies = again
        ua = _ua_of(window)
        if ua:
            cookies["_ua"] = ua

    return {"solved": solved, "picked": picked, "had_dialog": had_dialog, "cookies": cookies}


def solve_in_window(url: str, proxy: str = "", country: str = "",
                    timeout: int = TIMEOUT) -> dict:
    """Открыть окно, дождаться проверки, ответить про страну, вернуть куки."""
    import webview  # импорт здесь: модуль остаётся импортируемым без pywebview

    box: dict = {}
    done = threading.Event()
    closed = {"yes": False}

    # WebView2 читает этот параметр в момент создания, поэтому ставим до start()
    arg = _proxy_arg(proxy)
    if arg:
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = arg

    window = webview.create_window("Vinted — проверка", url, width=1024, height=800)

    def _on_closed(*_a):
        closed["yes"] = True

    try:
        window.events.closed += _on_closed
    except Exception:
        pass

    def worker():
        try:
            box.update(_run(window, country, timeout, closed))
        except Exception as exc:
            box["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            done.set()
            try:
                window.destroy()
            except Exception:
                pass

    webview.start(worker, gui="edgechromium")
    done.wait(3)
    return box


# --- То, что зовёт программа ------------------------------------------------

def solve(url: str, proxy: str = "", country: str = "",
          timeout: int = TIMEOUT, **_ignored) -> dict:
    """Точка входа для vinted_client: окно открывается в отдельном процессе."""
    _set_log_file()
    country = country or _country_for(url)
    stamp = "{}".format(int(time.time() * 1000))
    out_path = os.path.join(tempfile.gettempdir(), f"vinted_solve_{os.getpid()}_{stamp}.json")
    err_path = os.path.join(tempfile.gettempdir(), f"vinted_solve_{os.getpid()}_{stamp}.log")
    for p in (out_path, err_path):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--solve-challenge"]
    else:
        cmd = [sys.executable, "-m", "vinted_monitor.solver"]
    cmd += [url, proxy or "", country, "--out", out_path]

    _log(f"решатель: запускаю окно ({country or '-'})")

    rc = None
    try:
        with open(err_path, "wb") as errf:
            proc = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=errf,
                stderr=errf,
                close_fds=True,
                timeout=timeout + 90,
                creationflags=NO_WINDOW if os.name == "nt" else 0,
            )
        rc = proc.returncode
    except Exception as exc:
        _log(f"решатель: не запустился: {type(exc).__name__}: {exc}")

    try:
        with open(err_path, "r", encoding="utf-8", errors="replace") as f:
            tail = [l.rstrip() for l in f.read().splitlines() if l.strip()][-12:]
    except Exception:
        tail = []
    for line in tail:
        if line.startswith("{"):
            continue                    # сам JSON с куками в лог не нужен
        _log("решатель | " + line)
    if rc is not None:
        _log(f"решатель: процесс завершился с кодом {rc}")

    cookies: dict = {}
    try:
        with open(out_path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cookies = data
    except Exception:
        cookies = {}

    for p in (out_path, err_path):
        try:
            os.remove(p)
        except OSError:
            pass

    _log(
        "решатель: кук={} cf_clearance={}".format(
            len(cookies), "да" if cookies.get("cf_clearance") else "нет"
        )
    )
    return cookies


# --- Разбор аргументов ------------------------------------------------------

def _parse(args: list[str]) -> tuple[str, str, str, str]:
    """Вернуть (url, proxy, country, out_path) из аргументов командной строки."""
    args = list(args)
    out_path = ""
    if "--out" in args:
        i = args.index("--out")
        if i + 1 < len(args):
            out_path = args[i + 1]
        del args[i:i + 2]

    args = [a for a in args if a != "--solve-challenge"]

    url = args[0] if len(args) > 0 and args[0] else "https://www.vinted.com/"
    proxy = args[1] if len(args) > 1 else ""
    country = (args[2] if len(args) > 2 else "") or _country_for(url)
    return url, proxy, country, out_path


def cli(argv=None) -> int:
    """Точка входа для хука --solve-challenge в VintedMonitor.pyw."""
    _set_log_file()
    url, proxy, country, out_path = _parse(list(sys.argv[1:] if argv is None else argv))

    _log("--- запуск решателя ---")
    _log(f"открываю: {url}")
    if proxy:
        _log(f"выход: {_mask(proxy)}")
    _log(f"страна: {country or 'не задана'}")

    try:
        box = solve_in_window(url, proxy, country)
    except Exception as exc:
        _log(f"окно не открылось: {type(exc).__name__}: {exc}")
        box = {}

    cookies = box.get("cookies") or {}
    picked = box.get("picked") or ""
    if box.get("error"):
        _log(f"сбой: {box['error']}")

    marks = [n for n in ("cf_clearance", "datadome", "anon_id", "domain_selected") if n in cookies]
    _log(
        "итог: picked={} cf_clearance={} кук={} есть: {}".format(
            picked or "-",
            "да" if cookies.get("cf_clearance") else "нет",
            len(cookies),
            ", ".join(marks) or "-",
        )
    )

    payload = json.dumps(cookies, ensure_ascii=False)
    if out_path:
        try:
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(payload)
        except OSError as exc:
            _log(f"не смог записать {out_path}: {exc}")
    _emit(payload)
    return 0


def main(argv=None) -> int:
    return cli(argv)


if __name__ == "__main__":
    sys.exit(main())
