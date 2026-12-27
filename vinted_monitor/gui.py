"""Desktop window: first-run setup wizard, main window, settings, tray icon."""
from __future__ import annotations

import logging
import re
import os
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import ttk

import customtkinter as ctk
import requests
from PIL import Image, ImageDraw

from . import autostart as autostart_mod
from . import pause, updater
from .autostart import set_autostart
from .brand_catalog import GROUPS, catalog_brands
from .cache import cache_size, clear_cache, human_size
from .stats import StatsCollector, StatsStore, columns
from .http import make_session
from .vinted_client import VintedClient
from .brands import all_brands, canonical, norm, suggest
from .categories import PRESETS
from .factory import build_all
from .sites import site_labels
from .settings import Settings, active_brands, app_dir, load_settings, photos_dir, save_settings
from .prompt import load_prompt, prompt_path
from .setup_checks import SetupError, check_admin, check_deepl, check_gemini, check_token, find_groups
from .store import Store
from .telegram import Telegram
from .worker import Worker

log = logging.getLogger("vinted_monitor")


KEYS = re.compile(r"(?<!\d)\d{6,}:[A-Za-z0-9_-]{30,}|\bAIza[A-Za-z0-9_-]{20,}")   # bot token, Gemini key


class SafeFormatter(logging.Formatter):
    """monitor.log gets sent around when something breaks: keep the bot token and Gemini key out of it."""

    def format(self, record):
        return KEYS.sub("***", super().format(record))


def clean_old_log(path: Path) -> int:
    """Hide keys written by versions before 50. Same length, in place: safe even if a second copy is writing."""
    try:
        with open(path, "r+b") as f:
            found = list(re.finditer(KEYS.pattern.encode(), f.read()))
            for m in found:
                f.seek(m.start())
                f.write(b"*" * (m.end() - m.start()))
        return len(found)
    except OSError:
        return 0


SITES = site_labels()
BIG_SITES = ["www.vinted.fr", "www.vinted.de", "www.vinted.it", "www.vinted.es", "www.vinted.co.uk", "www.vinted.pl",
             "www.vinted.nl", "www.vinted.be", "www.vinted.pt", "www.vinted.cz", "www.vinted.at", "www.vinted.se",
             "www.vinted.dk", "www.vinted.fi", "www.vinted.ie"]
GEMINI_MODES = {"Авто: основная, потом Lite": "auto", "Основная": "main", "Lite": "lite"}
INTERVALS = {"3 мин": 180, "5 мин": 300, "10 мин": 600, "15 мин": 900}
OK, ERR, MUTED = ("#2e9d58", "#d64545", ("gray40", "gray65"))
PAD = {"padx": 20}


def app_icon(size: int = 64) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, size - 2, size - 2), fill=(9, 119, 130))
    w = size // 8
    d.line([(size * .28, size * .3), (size * .5, size * .72), (size * .72, size * .3)], fill="white", width=w)
    return img


def run_bg(widget, fn, done) -> None:
    """Run fn() off the UI thread, then done(result, error) on it."""
    box: dict = {}

    def work():
        try:
            box["ok"] = fn()
        except Exception as exc:  # shown to the user
            box["err"] = exc

    t = threading.Thread(target=work, daemon=True)
    t.start()

    def poll():
        if t.is_alive():
            widget.after(100, poll)
        else:
            done(box.get("ok"), box.get("err"))
    poll()


def err_text(exc: Exception) -> str:
    return str(exc) if isinstance(exc, SetupError) else f"Ошибка: {exc}"


# ---------- copy / paste in any keyboard layout ----------

# Windows key codes of the physical keys A, C, V, X: with a Russian layout Tk gets
# Cyrillic keysyms and its built-in Ctrl+V/C/X/A bindings do nothing.
SHORTCUTS = {65: "<<SelectAll>>", 67: "<<Copy>>", 86: "<<Paste>>", 88: "<<Cut>>"}
LATIN = {"a", "c", "v", "x"}


def paste_into(widget) -> None:
    try:
        text = widget.clipboard_get()
    except tk.TclError:
        return
    widget.focus_set()
    owner = widget.master  # CTkEntry: remove its grey placeholder text first
    if getattr(owner, "_placeholder_text_active", False):
        owner._deactivate_placeholder()
    try:
        widget.delete("sel.first", "sel.last")
    except tk.TclError:
        pass
    widget.insert("insert", text.strip() if isinstance(widget, tk.Entry) else text)


def clipboard_shortcut(event):
    if event.keysym.lower() in LATIN or event.keycode not in SHORTCUTS:
        return None
    if not isinstance(event.widget, (tk.Entry, tk.Text)):
        return None
    action = SHORTCUTS[event.keycode]
    if action == "<<Paste>>":
        paste_into(event.widget)
    elif action == "<<SelectAll>>" and isinstance(event.widget, tk.Entry):
        event.widget.select_range(0, "end")
        event.widget.icursor("end")
    else:
        event.widget.event_generate(action)
    return "break"


def edit_menu(widget) -> tk.Menu:
    menu = tk.Menu(widget, tearoff=0)
    menu.add_command(label="Вырезать", command=lambda: widget.event_generate("<<Cut>>"))
    menu.add_command(label="Копировать", command=lambda: widget.event_generate("<<Copy>>"))
    menu.add_command(label="Вставить", command=lambda: paste_into(widget))
    menu.add_command(label="Выделить всё", command=lambda: (widget.focus_set(), widget.select_range(0, "end")))
    return menu


def show_edit_menu(event) -> None:
    if isinstance(event.widget, tk.Entry):
        event.widget.focus_set()
        edit_menu(event.widget).tk_popup(event.x_root, event.y_root)


def copy_text(widget, text: str) -> None:
    """Put text on the clipboard and say so in the window's status line if it has one."""
    widget.clipboard_clear()
    widget.clipboard_append(text)
    top = widget.winfo_toplevel()
    if hasattr(top, "say"):
        top.say(f"Скопировано: {text}", OK)


# ---------- reusable pieces ----------

class BrandEditor(ctk.CTkFrame):
    """Brand list with autocomplete: typing «Le» offers Levi's, Lee, Lemaire…"""

    def __init__(self, master, brands: list[str], known=None, off: list[str] | None = None):
        super().__init__(master, fg_color="transparent")
        self.switches: dict[str, ctk.BooleanVar] = {}
        self.copy_buttons: dict[str, ctk.CTkButton] = {}
        self._off = set(off or [])
        self.known = known or (lambda: all_brands())
        self._known_cache: list[str] | None = None
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x")
        self.entry = ctk.CTkEntry(row, placeholder_text="Начните писать бренд, например Le…")
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.add())
        self.entry.bind("<KeyRelease>", lambda e: e.keysym in ("Return", "Escape") or self.update_suggestions())
        self.entry.bind("<Escape>", lambda e: self.clear_suggestions())
        ctk.CTkButton(row, text="+", width=36, command=self.add).pack(side="left", padx=(6, 0))
        self.sugg = ctk.CTkFrame(self, fg_color="transparent", height=1)
        self.sugg.pack(fill="x")
        self.box = ctk.CTkFrame(self, corner_radius=6)
        self.box.pack(fill="x", pady=(6, 0))
        self.brands: list[str] = []
        for b in brands:
            self._add(b)
        self.empty = ctk.CTkLabel(self.box, text="Пусто = все бренды", text_color=MUTED)
        self._refresh()

    def _brands(self) -> list[str]:
        if self._known_cache is None:
            try:
                self._known_cache = list(self.known())
            except Exception:
                self._known_cache = all_brands()
        return self._known_cache

    def suggestion_buttons(self) -> list:
        return [w for w in self.sugg.winfo_children() if isinstance(w, ctk.CTkButton)]

    def clear_suggestions(self) -> None:
        for w in self.sugg.winfo_children():
            w.destroy()
        self.sugg.configure(height=1)

    def update_suggestions(self) -> None:
        self.clear_suggestions()
        taken = {norm(b) for b in self.brands}
        for name in suggest(self.entry.get(), self._brands()):
            if norm(name) in taken:
                continue
            ctk.CTkButton(self.sugg, text=name, anchor="w", height=26, fg_color=("gray88", "gray22"),
                          hover_color=("gray80", "gray30"), text_color=("gray10", "gray90"),
                          command=lambda n=name: self.pick(n)).pack(fill="x", pady=1)

    def pick(self, name: str) -> None:
        self.entry.delete(0, "end")
        self.entry.insert(0, name)
        self.add()

    def add(self) -> None:
        name = canonical(self.entry.get(), self._brands())   # 'levis' → "Levi's"
        if name and norm(name) not in {norm(b) for b in self.brands}:
            self._add(name)
        self.entry.delete(0, "end")
        self.clear_suggestions()
        self._refresh()

    def _add(self, name: str) -> None:
        self.brands.append(name)
        row = ctk.CTkFrame(self.box, fg_color="transparent")
        row.pack(fill="x", padx=8)
        var = ctk.BooleanVar(value=name not in self._off)   # on = this brand is searched
        self.switches[name] = var
        ctk.CTkSwitch(row, text=name, variable=var, switch_width=34, switch_height=16).pack(
            side="left", fill="x", expand=True, pady=2)
        ctk.CTkButton(row, text="✕", width=28, height=24, fg_color="transparent",
                      text_color=MUTED, hover_color=("gray85", "gray25"),
                      command=lambda: self._remove(name, row)).pack(side="right")
        self.copy_buttons[name] = ctk.CTkButton(row, text="⧉", width=28, height=24, fg_color="transparent",
                                                text_color=MUTED, hover_color=("gray85", "gray25"),
                                                command=lambda: copy_text(self, name))
        self.copy_buttons[name].pack(side="right")

    def _remove(self, name: str, row) -> None:
        self.brands.remove(name)
        self.switches.pop(name, None)
        self.copy_buttons.pop(name, None)
        row.destroy()
        self._refresh()

    def _refresh(self) -> None:
        if self.brands:
            self.empty.pack_forget()
        else:
            self.empty.pack(anchor="w", padx=8)

    def get(self) -> list[str]:
        return list(self.brands)

    def get_off(self) -> list[str]:
        """Brands kept in the list but switched off (not searched)."""
        return [b for b in self.brands if not self.switches[b].get()]


class CheckGroup(ctk.CTkFrame):
    def __init__(self, master, options: dict[str, str], selected: list[str], columns: int = 2,
                 select_all: bool = False):
        super().__init__(master, fg_color="transparent")
        self.vars = {}
        offset = 0
        if select_all:
            self.all_btn = ctk.CTkButton(self, text="", width=120, height=26, fg_color="transparent",
                                         border_width=1, text_color=("gray10", "gray90"), command=self.toggle_all)
            self.all_btn.grid(row=0, column=0, sticky="w", pady=(0, 6))
            offset = columns
        for i, (key, label) in enumerate(options.items(), start=offset):
            var = ctk.BooleanVar(value=key in selected)
            ctk.CTkCheckBox(self, text=label, variable=var, command=self._update_all).grid(
                row=i // columns, column=i % columns, sticky="w", padx=(0, 16), pady=3)
            self.vars[key] = var
        self._update_all()

    def toggle_all(self) -> None:
        value = not all(v.get() for v in self.vars.values())
        for v in self.vars.values():
            v.set(value)
        self._update_all()

    def _update_all(self) -> None:
        if hasattr(self, "all_btn"):
            done = all(v.get() for v in self.vars.values())
            self.all_btn.configure(text="Снять все" if done else "Выбрать все")

    def get(self) -> list[str]:
        return [k for k, v in self.vars.items() if v.get()]


def paste_entry(master, placeholder: str = "", value: str = "") -> ctk.CTkEntry:
    """An entry with a «Вставить» button next to it."""
    row = ctk.CTkFrame(master, fg_color="transparent")
    row.pack(fill="x")
    entry = ctk.CTkEntry(row, placeholder_text=placeholder)
    entry.pack(side="left", fill="x", expand=True)
    if value:
        entry.insert(0, value)
    ctk.CTkButton(row, text="Вставить", width=90, fg_color="transparent", border_width=1,
                  text_color=("gray10", "gray90"),
                  command=lambda: (entry.delete(0, "end"), paste_into(entry._entry))).pack(side="left", padx=(6, 0))
    return entry


class PriceRange(ctk.CTkFrame):
    """«от … до … €». Empty = no limit."""

    def __init__(self, master, low: float | None, high: float | None):
        super().__init__(master, fg_color="transparent")
        ctk.CTkLabel(self, text="от").pack(side="left")
        self.low = ctk.CTkEntry(self, width=80)
        self.low.pack(side="left", padx=6)
        ctk.CTkLabel(self, text="до").pack(side="left")
        self.high = ctk.CTkEntry(self, width=80)
        self.high.pack(side="left", padx=6)
        ctk.CTkLabel(self, text="€", text_color=MUTED).pack(side="left")
        for entry, value in ((self.low, low), (self.high, high)):
            if value is not None:
                entry.insert(0, f"{value:g}")

    @staticmethod
    def _num(text: str) -> float | None:
        text = text.strip().replace(",", ".").replace("€", "")
        if not text:
            return None
        value = float(text)
        if value < 0:
            raise ValueError
        return value

    def get(self) -> tuple[float | None, float | None]:
        """Raises ValueError with a short message on bad input."""
        try:
            low, high = self._num(self.low.get()), self._num(self.high.get())
        except ValueError:
            raise ValueError("Цена: введите число, например 15 или 39.90.") from None
        if low is not None and high is not None and low > high:
            raise ValueError("Цена «от» больше, чем «до».")
        return low, high


class PeriodField(ctk.CTkFrame):
    """«за последние N часов/дней» → hours."""
    UNITS = {"часов": 1, "дней": 24}

    def __init__(self, master, hours: int):
        super().__init__(master, fg_color="transparent")
        ctk.CTkLabel(self, text="за последние").pack(side="left")
        self.value = ctk.CTkEntry(self, width=70)
        self.value.pack(side="left", padx=6)
        self.unit = ctk.CTkOptionMenu(self, values=list(self.UNITS), width=90)
        self.unit.pack(side="left")
        if hours % 24 == 0:
            self.value.insert(0, str(hours // 24))
            self.unit.set("дней")
        else:
            self.value.insert(0, str(hours))
            self.unit.set("часов")

    def get(self) -> int:
        try:
            n = float(self.value.get().strip().replace(",", "."))
        except ValueError:
            raise ValueError("Период: введите число, например 3 (дня) или 72 (часа).") from None
        hours = int(round(n * self.UNITS[self.unit.get()]))
        if not 1 <= hours <= 24 * 60:
            raise ValueError("Период: от 1 часа до 60 дней.")
        return hours


def section(master, text: str):
    ctk.CTkLabel(master, text=text, font=ctk.CTkFont(weight="bold"), anchor="w").pack(fill="x", pady=(10, 4))


# ---------- setup wizard ----------

class Wizard(ctk.CTkFrame):
    STEPS = 5

    def __init__(self, app: "App"):
        super().__init__(app, fg_color="transparent")
        self.app = app
        self.s = replace(app.settings)
        self.bot_id: int | None = None
        self.step = 0
        self.valid = False

        self.counter = ctk.CTkLabel(self, text="", text_color=MUTED, anchor="w")
        self.counter.pack(fill="x", pady=(18, 2), **PAD)
        self.bar = ctk.CTkProgressBar(self)
        self.bar.pack(fill="x", **PAD)
        self.title = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=20, weight="bold"), anchor="w")
        self.title.pack(fill="x", pady=(16, 4), **PAD)
        self.hint = ctk.CTkLabel(self, text="", justify="left", anchor="w", wraplength=480, text_color=MUTED)
        self.hint.pack(fill="x", **PAD)
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, pady=10, **PAD)
        self.status = ctk.CTkLabel(self, text="", anchor="w", wraplength=480, justify="left")
        self.status.pack(fill="x", **PAD)
        nav = ctk.CTkFrame(self, fg_color="transparent")
        nav.pack(fill="x", pady=16, **PAD)
        self.back = ctk.CTkButton(nav, text="Назад", width=100, fg_color="transparent", border_width=1,
                                  text_color=("gray10", "gray90"), command=self.prev)
        self.back.pack(side="left")
        self.next = ctk.CTkButton(nav, text="Далее", width=140, command=self.forward)
        self.next.pack(side="right")
        self.show(0)

    # navigation
    def show(self, step: int) -> None:
        self.step = step
        for w in self.body.winfo_children():
            w.destroy()
        self.counter.configure(text=f"Шаг {step + 1} из {self.STEPS}")
        self.bar.set((step + 1) / self.STEPS)
        self.back.configure(state="normal" if step else "disabled")
        self.set_status("")
        [self.step_bot, self.step_group, self.step_ai, self.step_search, self.step_finish][step]()

    def prev(self) -> None:
        self.show(self.step - 1)

    def forward(self) -> None:
        if self.step == 3:
            self.s.brands, self.s.categories = self.brands.get(), self.cats.get()
            self.s.brands_off = self.brands.get_off()
            if self.s.brands and not active_brands(self.s.brands, self.s.brands_off):
                return self.set_status("Все бренды выключены — включите хотя бы один.", ERR)
            self.s.domains = self.sites.get()
            if not self.s.domains:
                return self.set_status("Выберите хотя бы один сайт.", ERR)
            try:
                self.s.price_min, self.s.price_max = self.price.get()
            except ValueError as exc:
                return self.set_status(str(exc), ERR)
        if self.step == 2 and self.key.get().strip() and not self.valid:
            return self.check_ai_key()
        if self.step == 2 and not self.key.get().strip():
            self.s.gemini_key = ""
        if self.step == self.STEPS - 1:
            return self.finish()
        self.show(self.step + 1)

    def set_status(self, text: str, color=None) -> None:
        self.status.configure(text=text, text_color=color or ("gray10", "gray90"))

    def set_valid(self, valid: bool) -> None:
        self.valid = valid
        self.next.configure(state="normal" if valid else "disabled")

    def page(self, title: str, hint: str) -> None:
        self.title.configure(text=title)
        self.hint.configure(text=hint)

    def busy(self, text: str = "Проверяю…") -> None:
        self.set_status(text, MUTED)

    # step 1
    def step_bot(self) -> None:
        self.page("Бот Telegram", "В @BotFather: /newbot (или /mybots → API Token).\nВставьте токен бота:")
        self.token = paste_entry(self.body, "123456789:AA…", self.s.bot_token)
        ctk.CTkButton(self.body, text="Проверить", width=120, command=self.check_bot).pack(anchor="w", pady=10)
        self.set_valid(False)

    def check_bot(self) -> None:
        token = self.token.get().strip()
        self.busy()

        def done(res, err):
            if err:
                self.set_valid(False)
                return self.set_status(err_text(err), ERR)
            self.bot_id, name = res
            self.s.bot_token, self.s.bot_name = token, name
            self.set_status(f"✓ Бот @{name} найден", OK)
            self.set_valid(True)
        run_bg(self, lambda: check_token(self.app.http(), token), done)

    # step 2
    def step_group(self) -> None:
        bot = f"@{self.s.bot_name}" if self.s.bot_name else "бота"
        self.page("Группа", f"1. Добавьте {bot} в группу и сделайте админом\n    с правом «Управление темами».\n"
                            f"2. Включите в группе «Темы».\n3. Напишите в группе /start@{self.s.bot_name}")
        ctk.CTkButton(self.body, text="Найти группу", width=140, command=self.find_group).pack(anchor="w")
        self.choice_box = ctk.CTkFrame(self.body, fg_color="transparent")
        self.choice_box.pack(fill="x", pady=8)
        self.set_valid(False)

    def find_group(self) -> None:
        self.busy("Ищу…")
        token = self.s.bot_token

        def done(groups, err):
            if err:
                return self.set_status(err_text(err), ERR)
            for w in self.choice_box.winfo_children():
                w.destroy()
            if not groups:
                return self.set_status(f"Не нашёл. Напишите /start@{self.s.bot_name} в группе и нажмите снова.", ERR)
            groups.sort(key=lambda g: not g.is_forum)
            if len(groups) == 1:
                return self.verify_group(groups[0])
            names = {g.title: g for g in groups}
            menu = ctk.CTkOptionMenu(self.choice_box, values=list(names),
                                     command=lambda t: self.verify_group(names[t]))
            menu.pack(anchor="w")
            self.set_status("Выберите группу:")
        run_bg(self, lambda: find_groups(self.app.http(), token), done)

    def verify_group(self, group) -> None:
        self.busy()
        bot_id = self.bot_id or int(self.s.bot_token.split(":")[0])

        def done(_, err):
            if err:
                self.set_valid(False)
                return self.set_status(f"«{group.title}»: {err_text(err)}", ERR)
            self.s.chat_id, self.s.chat_title = group.id, group.title
            self.set_status(f"✓ Группа «{group.title}» готова", OK)
            self.set_valid(True)
        run_bg(self, lambda: check_admin(self.app.http(), self.s.bot_token, group.id, bot_id), done)

    # step 3
    def step_ai(self) -> None:
        self.page("Описание карточек (Gemini)", "Бесплатно: aistudio.google.com → Get API key → Create API key.\n"
                                                "Без ключа карточки собираются по шаблону.")
        self.key = paste_entry(self.body, "ключ вида AQ.… (или AIza…)", self.s.gemini_key)
        self.key.bind("<KeyRelease>", lambda e: self._key_changed())
        ctk.CTkButton(self.body, text="Проверить", width=120, command=self.check_ai_key).pack(anchor="w", pady=10)
        self.valid = False
        self._key_changed()

    def _key_changed(self) -> None:
        self.valid = False
        self.next.configure(state="normal", text="Далее" if self.key.get().strip() else "Пропустить")

    def check_ai_key(self) -> None:
        key = self.key.get().strip()
        if not key:
            return
        self.busy()

        def done(model, err):
            if err:
                self.valid = False
                return self.set_status(err_text(err), ERR)
            self.s.gemini_key, self.valid = key, True
            self.set_status(f"✓ Ключ работает. Модель: {model}", OK)
        run_bg(self, lambda: check_gemini(self.app.http(), key), done)

    # step 4
    def step_search(self) -> None:
        self.next.configure(text="Далее")
        self.page("Что искать", "Бренды — как на Vinted. Нет брендов = все.\nНет галочек в категориях = все категории. "
                                "Цены в фунтах, злотых и др. переводятся в евро.")
        scroll = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        section(scroll, "Бренды")
        self.brands = BrandEditor(scroll, self.s.brands, known=self.app.known_brands, off=self.s.brands_off)
        self.brands.pack(fill="x")
        section(scroll, "Категории")
        self.cats = CheckGroup(scroll, {k: k for k in PRESETS}, self.s.categories)
        self.cats.pack(fill="x")
        section(scroll, "Цена на Vinted")
        self.price = PriceRange(scroll, self.s.price_min, self.s.price_max)
        self.price.pack(anchor="w")
        section(scroll, "Сайты")
        self.sites = CheckGroup(scroll, SITES, self.s.domains, select_all=True)
        self.sites.pack(fill="x")
        self.set_valid(True)

    # step 5
    def step_finish(self) -> None:
        self.page("Проверка", "Отправлю тестовое сообщение в группу.")
        ctk.CTkButton(self.body, text="Отправить тест", width=150, command=self.send_test).pack(anchor="w")
        self.next.configure(text="Запустить")
        self.set_valid(False)

    def send_test(self) -> None:
        self.busy("Отправляю…")
        s = self.s

        def send():
            store = Store(self.app.data / "state.db")
            Telegram(s.bot_token, s.chat_id, store, self.app.http()).notice(
                "✅ Vinted Monitor подключён. Карточки будут приходить в темы брендов.")

        def done(_, err):
            if err:
                return self.set_status(err_text(err), ERR)
            self.set_status("✓ Сообщение пришло в тему «⚙️ System»", OK)
            self.set_valid(True)
        run_bg(self, send, done)

    def finish(self) -> None:
        self.s.setup_done = True
        self.app.apply_settings(self.s)
        self.app.show_main(start=True)


# ---------- main window ----------

class MainView(ctk.CTkFrame):
    MAX_ROWS = 60

    def __init__(self, app: "App"):
        super().__init__(app, fg_color="transparent")
        self.app = app
        self.brand_tab = None
        self.tabs = ctk.CTkTabview(self, command=self._tab_changed)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.tabs.add("Мониторинг")
        self.tabs.add("Бренды")
        page = self.tabs.tab("Мониторинг")
        head = ctk.CTkFrame(page, fg_color="transparent")
        head.pack(fill="x", pady=(8, 4), **PAD)
        self.state_lbl = ctk.CTkLabel(head, text="● Остановлено", font=ctk.CTkFont(size=18, weight="bold"))
        self.state_lbl.pack(side="left")
        self.toggle = ctk.CTkButton(head, text="Старт", width=100, command=self.app.toggle)
        self.toggle.pack(side="right")
        info = ctk.CTkFrame(page, fg_color="transparent")
        info.pack(fill="x", **PAD)
        self.last = ctk.CTkLabel(info, text="Проверка: —", text_color=MUTED)
        self.last.pack(side="left")
        self.today = ctk.CTkLabel(info, text="Сегодня: 0", text_color=MUTED)
        self.today.pack(side="right")
        self.report = ctk.CTkLabel(page, text="", text_color=MUTED, anchor="w", wraplength=640, justify="left",
                                   font=ctk.CTkFont(size=12))
        self.report.pack(fill="x", **PAD)
        self.reports: dict = {}
        self.error = ctk.CTkLabel(page, text="", text_color=ERR, anchor="w", wraplength=640, justify="left")
        self.error.pack(fill="x", **PAD)
        self.list = ctk.CTkScrollableFrame(page, label_text="Последние карточки")
        self.list.pack(fill="both", expand=True, pady=8, **PAD)
        self.placeholder = ctk.CTkLabel(self.list, text="Новые карточки появятся здесь", text_color=MUTED)
        self.placeholder.pack(pady=20)
        self.auto = ctk.BooleanVar(value=app.settings.autostart)
        foot = ctk.CTkFrame(self, fg_color="transparent")
        # below the tabs and always visible, however tall the table gets
        foot.pack(side="bottom", fill="x", pady=(0, 16), before=self.tabs, **PAD)
        auto_row = ctk.CTkFrame(self, fg_color="transparent")
        auto_row.pack(side="bottom", fill="x", pady=(0, 8), before=self.tabs, **PAD)
        self.auto_box = ctk.CTkCheckBox(auto_row, text="Запускать вместе с Windows", variable=self.auto,
                                        command=self.app.set_autostart)
        self.auto_box.pack(side="left")
        self.update_btn = ctk.CTkButton(auto_row, text="Проверить обновления", width=160,
                                        command=lambda: self.app.check_update(manual=True))
        self.update_btn.pack(side="right")
        self.version = ctk.CTkLabel(auto_row, text=f"Версия {updater.current_build()}", text_color=MUTED)
        self.version.pack(side="right", padx=(0, 10))
        ctk.CTkButton(foot, text="⚙ Настройки", width=120, command=self.app.open_settings).pack(side="left")
        ctk.CTkButton(foot, text="📁 Фото", width=90, command=self.app.open_photos).pack(side="left", padx=8)
        self.report_btn = ctk.CTkButton(foot, text="Отчёт", width=90, command=self.open_report)
        self.report_btn.pack(side="left")
        self.exit_btn = ctk.CTkButton(foot, text="Выход", width=90, fg_color="transparent", border_width=1,
                                      text_color=("gray10", "gray90"), command=self.app.quit_app)
        self.exit_btn.pack(side="right")
        self.rows: list = []

    def _tab_changed(self) -> None:
        if self.tabs.get() == "Бренды":
            self.ensure_brands()

    def ensure_brands(self) -> "BrandTab":
        """The table is built the first time the tab is opened, so the window starts fast."""
        if self.brand_tab is None:
            self.brand_tab = BrandTab(self.tabs.tab("Бренды"), self.app)
            self.brand_tab.pack(fill="both", expand=True)
        return self.brand_tab

    def show_brands(self) -> "BrandTab":
        self.tabs.set("Бренды")
        return self.ensure_brands()

    def set_running(self, running: bool) -> None:
        self.state_lbl.configure(text="● Работает" if running else "● Остановлено",
                                 text_color=OK if running else MUTED)
        self.toggle.configure(text="Стоп" if running else "Старт", state="normal")

    def set_stopping(self) -> None:
        self.state_lbl.configure(text="● Останавливаю…", text_color=MUTED)
        self.toggle.configure(text="Останавливаю…", state="disabled")

    def set_report(self, group: str, report: dict) -> None:
        """What happened to the listings of the last check, per group."""
        from .app import report_line
        self.reports[group] = report
        self.report.configure(text="\n".join(f"{g}: {report_line(r)}" if g else report_line(r)
                                             for g, r in self.reports.items()))

    def open_report(self) -> "ReportWindow":
        from .app import report_text
        return ReportWindow(self.app, "Отчёт", report_text(self.reports, updater.current_build(),
                                                           self.app.worker.running, datetime.now().strftime("%d.%m %H:%M")))

    def set_error(self, text: str) -> None:
        self.error.configure(text=f"⚠ {text}" if text else "")

    def add_post(self, info: dict) -> None:
        self.placeholder.pack_forget()
        row = ctk.CTkFrame(self.list, fg_color="transparent")
        stamp = datetime.now().strftime("%H:%M")
        tag = "Осн" if info.get("group") == "Основы" else "Прог"
        for text, width, anchor in ((stamp, 44, "w"), (tag, 40, "w"), (info.get("brand", "")[:14], 110, "w"),
                                    (info.get("title", ""), 0, "w"), (info.get("price", ""), 50, "e")):
            lbl = ctk.CTkLabel(row, text=text, width=width, anchor=anchor, cursor="hand2")
            lbl.pack(side="left", fill="x", expand=width == 0, padx=2)
            lbl.bind("<Button-1>", lambda e, u=info.get("url"): u and webbrowser.open(u))
        if self.rows:
            row.pack(fill="x", before=self.rows[0])
        else:
            row.pack(fill="x")
        self.rows.insert(0, row)
        for old in self.rows[self.MAX_ROWS:]:
            old.destroy()
        del self.rows[self.MAX_ROWS:]


# ---------- «Бренды» tab: curated groups + your own statistics ----------

STATS_VIEW = "Ваша статистика"


class BrandTab(ctk.CTkFrame):
    """One light table (ttk.Treeview) instead of hundreds of widgets, so the window stays fast."""
    MAX_ROWS = 300

    COLUMNS = (("day", "За 24 ч", 75, "center"), ("week", "За 7 дней", 145, "center"),
               ("price", "Цена", 50, "center"), ("trend", "Сравнение", 155, "w"), ("checked", "Проверен", 80, "center"),
               ("where", "В поиске", 80, "center"))

    def __init__(self, master, app: "App"):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.stats = app.brand_stats()
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", pady=(4, 2))
        self.group = ctk.CTkOptionMenu(top, values=[STATS_VIEW] + list(GROUPS), width=210,
                                       command=lambda v: self.refresh())
        self.group.pack(side="left")
        self.search = ctk.CTkEntry(top, placeholder_text="Найти бренд…")
        self.search.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        auto_row = ctk.CTkFrame(self, fg_color="transparent")
        auto_row.pack(fill="x", pady=(2, 2))
        self.auto = ctk.BooleanVar(value=app.settings.stats_auto)
        ctk.CTkSwitch(auto_row, text="Собирать статистику автоматически (по 25 брендов в день)", variable=self.auto,
                      command=lambda: app.set_stats_auto(self.auto.get())).pack(side="left")
        self.updated = ctk.CTkLabel(auto_row, text="", text_color=MUTED, font=ctk.CTkFont(size=11))
        self.updated.pack(side="right")
        self._show_updated()
        ctk.CTkLabel(self, text="Сколько новых объявлений бренда появляется на ваших сайтах Vinted. "
                                "«≈» — оценка: объявлений так много, что программа видит только последние часы. "
                                "«Сравнение» — больше или меньше, чем в прошлые проверки. "
                                "Каждый бренд обновляется примерно раз в неделю.",
                     text_color=MUTED, anchor="w", font=ctk.CTkFont(size=11), wraplength=680,
                     justify="left").pack(fill="x", pady=(2, 0))

        dark = ctk.get_appearance_mode() == "Dark"
        bg, fg, sel = ("#2b2b2b", "#e6e6e6", "#1f6aa5") if dark else ("#f7f7f7", "#1f2328", "#3b8ed0")
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Brands.Treeview", background=bg, fieldbackground=bg, foreground=fg, rowheight=24,
                        borderwidth=0, font=("Segoe UI", 10), indent=0)
        style.configure("Brands.Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.map("Brands.Treeview", background=[("selected", sel)], foreground=[("selected", "white")])
        box = ctk.CTkFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, pady=(4, 0))
        self.table = ttk.Treeview(box, columns=[c[0] for c in self.COLUMNS], show="tree headings",
                                  style="Brands.Treeview", selectmode="browse")
        self.table.heading("#0", text="Бренд")
        self.table.column("#0", width=130, minwidth=100, stretch=True)
        for key, title, width, anchor in self.COLUMNS:
            self.table.heading(key, text=title)
            self.table.column(key, width=width, minwidth=50, stretch=False, anchor=anchor)
        bar = ttk.Scrollbar(box, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        self.table.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self.table.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())
        self.table.bind("<Double-1>", lambda e: self.run_check())

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", pady=(6, 0))
        self.check_btn = ctk.CTkButton(actions, text="Проверить", width=100, fg_color="transparent", border_width=1,
                                       text_color=("gray10", "gray90"), command=self.run_check)
        self.check_btn.pack(side="left")
        self.copy_btn = ctk.CTkButton(actions, text="Скопировать", width=100, fg_color="transparent", border_width=1,
                                      text_color=("gray10", "gray90"), command=self.copy)
        self.copy_btn.pack(side="left", padx=(6, 0))
        self.table.bind("<Control-c>", lambda e: self.copy())
        self.table.bind("<Control-C>", lambda e: self.copy())
        self.table.bind("<Button-3>", self._row_menu)
        self.to_osnovy = ctk.CTkButton(actions, text="+ Основы", width=100, command=lambda: self.add("osnovy"))
        self.to_osnovy.pack(side="right")
        self.to_progrev = ctk.CTkButton(actions, text="+ Прогревы", width=110, command=lambda: self.add("progrev"))
        self.to_progrev.pack(side="right", padx=(0, 6))
        ctk.CTkLabel(self, text="Выберите бренд в таблице. «+ Прогревы» / «+ Основы» сразу добавляют его в поиск.",
                     text_color=MUTED, anchor="w", font=ctk.CTkFont(size=11), wraplength=680,
                     justify="left").pack(fill="x", pady=(4, 0))
        self.show_group(STATS_VIEW if self.stats else next(iter(GROUPS)))

    # ---- data ----
    def _names(self) -> list[str]:
        if self.group.get() == STATS_VIEW:
            ranked = sorted(self.stats.values(),
                            key=lambda st: (-(st.get("day") or 0), -(st.get("week") or 0),
                                            -(st.get("feed_day") or 0), st["name"].casefold()))
            return [st["name"] for st in ranked]
        return list(GROUPS.get(self.group.get(), []))

    def names(self) -> list[str]:
        return [self.table.item(i, "text") for i in self.table.get_children()]

    def where(self, name: str) -> str:
        key = norm(name)
        marks = [label for label, brands in (("Прог", self.app.current_brands("progrev")),
                                             ("Осн", self.app.current_brands("osnovy")))
                 if key in {norm(b) for b in brands}]
        return ", ".join(marks)

    def selected(self) -> str | None:
        sel = self.table.selection()
        return self.table.item(sel[0], "text") if sel else None

    # ---- view ----
    def show_group(self, name: str) -> None:
        self.group.set(name)
        self.refresh()

    def _values(self, name: str, st=None) -> tuple:
        st = st if st is not None else self.stats.get(norm(name))
        c = columns(st)
        ts = (st or {}).get("checked_at")
        checked = time.strftime("%d.%m", time.localtime(ts)) if ts else "—"
        return c["day"], c["week"], c["price"], c["trend"], checked, self.where(name)

    def _show_updated(self) -> None:
        last = self.app.stats_store.last_round()
        self.updated.configure(text=f"обновлено {time.strftime('%d.%m %H:%M', time.localtime(last))}"
                               if last else "ещё не обновлялась")

    def reload(self) -> None:
        """New numbers from the background collector; keeps the chosen row."""
        chosen = self.selected()
        self.stats = self.app.brand_stats()
        self._show_updated()
        self.refresh()
        if chosen:
            self.select(chosen)

    def refresh(self) -> None:
        self.table.delete(*self.table.get_children())
        query = norm(self.search.get())
        for name in [n for n in self._names() if not query or query in norm(n)][: self.MAX_ROWS]:
            self.table.insert("", "end", iid=norm(name) or name, text=name, values=self._values(name))
        self.update_buttons()

    def select(self, name: str) -> None:
        iid = norm(name)
        if self.table.exists(iid):
            self.table.selection_set(iid)
            self.table.see(iid)
        self.update_buttons()

    def stats_line(self, name: str) -> str:
        iid = norm(name)
        return " · ".join(self.table.set(iid, key) for key in ("day", "week", "price", "trend"))

    def update_buttons(self) -> None:
        name = self.selected()
        where = self.where(name) if name else ""
        self.check_btn.configure(state="normal" if name else "disabled")
        self.copy_btn.configure(state="normal" if name else "disabled")
        self.to_progrev.configure(state="normal" if name and "Прог" not in where else "disabled")
        self.to_osnovy.configure(state="normal" if name and "Осн" not in where else "disabled")

    # ---- actions ----
    def copy(self) -> None:
        name = self.selected()
        if name:
            copy_text(self, name)

    def _row_menu(self, event) -> None:
        iid = self.table.identify_row(event.y)
        if not iid:
            return
        self.table.selection_set(iid)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Скопировать название", command=self.copy)
        menu.add_command(label="Проверить", command=self.run_check)
        menu.tk_popup(event.x_root, event.y_root)

    def add(self, group: str) -> None:
        name = self.selected()
        if not name:
            return
        self.app.add_brand(name, group)
        self.table.set(norm(name), "where", self.where(name))
        self.update_buttons()

    def run_check(self) -> None:
        name = self.selected()
        if not name:
            return
        iid = norm(name)
        self.check_btn.configure(state="disabled", text="Проверяю…")
        self.table.set(iid, "trend", "проверяю…")

        def done(st, err):
            if not self.winfo_exists():
                return
            self.check_btn.configure(state="normal", text="Проверить")
            if err:
                return self.table.set(iid, "trend", f"ошибка: {err}")
            if not st:
                return self.table.set(iid, "trend", "ничего не найдено")
            self.stats[iid] = st
            for key, value in zip(("day", "week", "price", "trend", "checked"), self._values(name, st)):
                self.table.set(iid, key, value)
        run_bg(self, lambda: self.app.check_brand(name), done)


# ---------- settings window (no hints) ----------

class SettingsWindow(ctk.CTkToplevel):
    """Tabs are built the first time they are opened: the window opens fast and moves smoothly."""
    TAB_OF = {"o_on": "Основы", "o_group": "Основы", "o_choice": "Основы", "o_brands": "Основы", "o_cats": "Основы",
              "o_price": "Основы", "o_period": "Основы", "o_sites": "Основы",
              "token": "Подключения", "group": "Подключения", "gemini": "Подключения", "mode": "Подключения",
              "key": "Подключения", "clear_btn": "Подключения", "diag_btn": "Подключения"}

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.s = replace(app.settings)
        self._built: set[str] = set()
        self.title("Настройки")
        self.geometry("540x680")
        self.transient(app)
        self.tabs = tabs = ctk.CTkTabview(self, command=lambda: self.ensure(self.tabs.get()))
        tabs.pack(fill="both", expand=True, padx=12, pady=(4, 0))
        for name in ("Прогревы", "Основы", "Подключения"):
            tabs.add(name)
        self._build_progrev(tabs.tab("Прогревы"))
        self._built.add("Прогревы")

        self.status = ctk.CTkLabel(self, text="", wraplength=480, justify="left")
        self.status.pack(fill="x", padx=16)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=12)
        ctk.CTkButton(bar, text="Отмена", width=100, fg_color="transparent", border_width=1,
                      text_color=("gray10", "gray90"), command=self.destroy).pack(side="left")
        self.save_btn = ctk.CTkButton(bar, text="Сохранить", width=130, command=self.save)
        self.save_btn.pack(side="right")

    def __getattr__(self, name):
        tab = SettingsWindow.TAB_OF.get(name)
        if tab and tab not in self.__dict__.get("_built", {tab}):
            self.ensure(tab)
            return getattr(self, name)
        raise AttributeError(name)

    def ensure(self, name: str) -> None:
        if name in self._built:
            return
        self._built.add(name)
        tab = self.tabs.tab(name)
        if name == "Основы":
            self._build_osnovy(tab)
        elif name == "Подключения":
            self._build_conn(tab)

    def built(self, name: str) -> bool:
        return name in self._built

    def current_brands(self, group: str) -> list[str]:
        if group == "progrev":
            return self.brands.get()
        return self.o_brands.get() if self.built("Основы") else list(self.s.osnovy.brands)

    def add_brand(self, name: str, group: str) -> None:
        if group == "osnovy":
            self.ensure("Основы")
        (self.brands if group == "progrev" else self.o_brands).pick(name)

    def _build_progrev(self, tab) -> None:
        search = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        search.pack(fill="both", expand=True)
        self.p_on = ctk.BooleanVar(value=self.s.progrev_enabled)
        ctk.CTkSwitch(search, text="Публиковать в «Прогревы»", variable=self.p_on).pack(anchor="w", pady=(6, 0))
        section(search, "Бренды")
        self.brands = BrandEditor(search, self.s.brands, known=self.app.known_brands, off=self.s.brands_off)
        self.brands.pack(fill="x")
        section(search, "Категории")
        self.cats = CheckGroup(search, {k: k for k in PRESETS}, self.s.categories)
        self.cats.pack(fill="x")
        section(search, "Цена на Vinted")
        self.price = PriceRange(search, self.s.price_min, self.s.price_max)
        self.price.pack(anchor="w")
        section(search, "Сайты")
        self.sites = CheckGroup(search, SITES, self.s.domains, select_all=True)
        self.sites.pack(fill="x")
        section(search, "Проверять каждые")
        current = next((k for k, v in INTERVALS.items() if v == self.s.interval_seconds), "5 мин")
        self.interval = ctk.CTkOptionMenu(search, values=list(INTERVALS))
        self.interval.set(current)
        self.interval.pack(anchor="w")

    def _build_conn(self, conn) -> None:
        section(conn, "Токен бота")
        self.token = paste_entry(conn, value=self.s.bot_token)
        section(conn, "Группа")
        row = ctk.CTkFrame(conn, fg_color="transparent")
        row.pack(fill="x")
        self.group = ctk.CTkLabel(row, text=self.s.chat_title or "—", anchor="w")
        self.group.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(row, text="Найти заново", width=120, command=self.find_group).pack(side="right")
        section(conn, "Ключ Gemini (описание карточек)")
        self.gemini = paste_entry(conn, value=self.s.gemini_key)
        section(conn, "Модель Gemini")
        self.mode = ctk.CTkOptionMenu(conn, values=list(GEMINI_MODES), width=240)
        self.mode.set(next((k for k, v in GEMINI_MODES.items() if v == self.s.gemini_mode), "Авто: основная, потом Lite"))
        self.mode.pack(anchor="w")
        ctk.CTkButton(conn, text="Изменить промт", width=140, fg_color="transparent", border_width=1,
                      text_color=("gray10", "gray90"), command=self.app.open_prompt).pack(anchor="w", pady=(6, 0))
        section(conn, "Ключ DeepL (запасной перевод, можно пусто)")
        self.key = paste_entry(conn, value=self.s.deepl_key)
        section(conn, "Обслуживание")
        self.clear_btn = ctk.CTkButton(conn, text="", width=260, fg_color="transparent", border_width=1,
                                       text_color=("gray10", "gray90"), command=self.clear_cache)
        self.clear_btn.pack(anchor="w")
        ctk.CTkLabel(conn, text="Удаляет скачанные фото, папки карточек, журнал и временные файлы. "
                                "Статистика брендов, настройки, промты и память об отправленных "
                                "карточках остаются.",
                     text_color=MUTED, wraplength=460, justify="left", anchor="w",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(4, 0))
        self._update_cache_button()
        self.diag_btn = ctk.CTkButton(conn, text="Проверить автозапуск", width=260, fg_color="transparent",
                                      border_width=1, text_color=("gray10", "gray90"),
                                      command=lambda: self.app.diagnose_autostart(self.diag_btn))
        self.diag_btn.pack(anchor="w", pady=(10, 0))
        ctk.CTkLabel(conn, text="Нужна, только если программа не запускается вместе с Windows: "
                                "собирает факты из журналов Windows для разбора причины.",
                     text_color=MUTED, wraplength=460, justify="left", anchor="w",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(4, 0))

    def _update_cache_button(self) -> None:
        size = cache_size(self.app.photos, self.app.data)
        self.clear_btn.configure(text=f"Очистить кеш — занято {human_size(size)}")

    def confirm(self, text: str) -> bool:
        from tkinter import messagebox
        return messagebox.askyesno("Очистить кеш", text, parent=self)

    def clear_cache(self) -> None:
        size = cache_size(self.app.photos, self.app.data)
        if not self.confirm(f"Удалить скачанные фото и мусор ({human_size(size)})?\n"
                            "Карточки в Telegram останутся."):
            return
        self.clear_btn.configure(state="disabled", text="Очищаю…")

        def done(freed, err):
            if not self.winfo_exists():
                return
            self.clear_btn.configure(state="normal")
            self._update_cache_button()
            if err:
                return self.say(f"Не удалось очистить: {err}", ERR)
            self.say(f"✓ Освобождено {human_size(freed or 0)}", OK)
        run_bg(self, lambda: clear_cache(self.app.photos, self.app.data), done)

    def say(self, text: str, color=None) -> None:
        self.status.configure(text=text, text_color=color or MUTED)

    def _build_osnovy(self, tab) -> None:
        o = self.s.osnovy
        box = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        box.pack(fill="both", expand=True)
        self.o_on = ctk.BooleanVar(value=o.enabled)
        ctk.CTkSwitch(box, text="Публиковать в «Основы»", variable=self.o_on).pack(anchor="w", pady=(6, 0))
        section(box, "Группа «Основы»")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        self.o_group = ctk.CTkLabel(row, text=o.chat_title or "—", anchor="w")
        self.o_group.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(row, text="Найти группу", width=120, command=self.find_osnovy_group).pack(side="right")
        self.o_choice = ctk.CTkFrame(box, fg_color="transparent", height=1)
        self.o_choice.pack(fill="x")
        section(box, "Бренды")
        self.o_brands = BrandEditor(box, o.brands, known=self.app.known_brands, off=o.brands_off)
        self.o_brands.pack(fill="x")
        section(box, "Категории")
        self.o_cats = CheckGroup(box, {k: k for k in PRESETS}, o.categories)
        self.o_cats.pack(fill="x")
        section(box, "Цена на Vinted")
        self.o_price = PriceRange(box, o.price_min, o.price_max)
        self.o_price.pack(anchor="w")
        section(box, "Период поиска")
        self.o_period = PeriodField(box, o.max_age_hours)
        self.o_period.pack(anchor="w")
        section(box, "Сайты")
        self.o_sites = CheckGroup(box, SITES, o.domains, select_all=True)
        self.o_sites.pack(fill="x")
        ctk.CTkButton(box, text="Изменить промт «Основ»", width=180, fg_color="transparent", border_width=1,
                      text_color=("gray10", "gray90"),
                      command=lambda: self.app.open_prompt("osnovy")).pack(anchor="w", pady=(12, 0))

    def find_osnovy_group(self) -> None:
        token = self._conn_values()[0]
        first = self.s.chat_id
        self.say("Ищу…")
        for w in self.o_choice.winfo_children():
            w.destroy()

        def work():
            bot_id, name = check_token(self.app.http(), token)
            groups = [g for g in find_groups(self.app.http(), token) if g.is_forum and g.id != first]
            if not groups:
                raise SetupError(f"Не нашёл вторую группу. Создайте группу с темами, добавьте бота админом "
                                 f"и напишите в ней /start@{name}.")
            return bot_id, groups

        def use(group, bot_id):
            self.say("Проверяю…")

            def done(_, err):
                if err:
                    return self.say(f"«{group.title}»: {err_text(err)}", ERR)
                self.s.osnovy = replace(self.s.osnovy, chat_id=group.id, chat_title=group.title)
                self.o_group.configure(text=group.title)
                self.say(f"✓ Группа «{group.title}» для «Основ» готова", OK)
            run_bg(self, lambda: check_admin(self.app.http(), token, group.id, bot_id), done)

        def found(result, err):
            if err:
                return self.say(err_text(err), ERR)
            bot_id, groups = result
            if len(groups) == 1:
                return use(groups[0], bot_id)
            names = {g.title: g for g in groups}
            ctk.CTkOptionMenu(self.o_choice, values=list(names),
                              command=lambda t: use(names[t], bot_id)).pack(anchor="w", pady=4)
            self.say("Выберите группу для «Основ»:")
        run_bg(self, work, found)

    def find_group(self) -> None:
        token = self.token.get().strip()
        self.say("Ищу…")

        def work():
            bot_id, _ = check_token(self.app.http(), token)
            groups = [g for g in find_groups(self.app.http(), token) if g.is_forum]
            if not groups:
                raise SetupError("Не нашёл группу с темами. Напишите /start@бот в группе и повторите.")
            check_admin(self.app.http(), token, groups[0].id, bot_id)
            return groups[0]

        def done(group, err):
            if err:
                return self.say(err_text(err), ERR)
            self.s.chat_id, self.s.chat_title = group.id, group.title
            self.group.configure(text=group.title)
            self.say(f"✓ Группа «{group.title}» готова", OK)
        run_bg(self, work, done)

    def _osnovy_values(self) -> dict:
        """«Основы» as shown in its tab, or unchanged if the tab was never opened."""
        o = self.s.osnovy
        if not self.built("Основы"):
            return {"enabled": o.enabled, "brands": list(o.brands), "brands_off": list(o.brands_off),
                    "categories": list(o.categories), "domains": list(o.domains), "price_min": o.price_min,
                    "price_max": o.price_max, "max_age_hours": o.max_age_hours}
        price = self.o_price.get()
        return {"enabled": self.o_on.get(), "brands": self.o_brands.get(), "brands_off": self.o_brands.get_off(),
                "categories": self.o_cats.get(), "domains": self.o_sites.get(), "price_min": price[0],
                "price_max": price[1], "max_age_hours": self.o_period.get()}

    def _conn_values(self) -> tuple:
        if not self.built("Подключения"):
            s = self.s
            mode = next((k for k, v in GEMINI_MODES.items() if v == s.gemini_mode), "Авто: основная, потом Lite")
            return s.bot_token, s.deepl_key, s.gemini_key, mode
        return self.token.get().strip(), self.key.get().strip(), self.gemini.get().strip(), self.mode.get()

    def save(self) -> None:
        if not self.sites.get():
            return self.say("Выберите хотя бы один сайт.", ERR)
        try:
            price = self.price.get()
            osn = self._osnovy_values()
        except ValueError as exc:
            return self.say(str(exc), ERR)
        if not self.p_on.get() and not osn["enabled"]:
            return self.say("Включите хотя бы одну группу: «Прогревы» или «Основы».", ERR)
        p_paused = bool(self.brands.get()) and not active_brands(self.brands.get(), self.brands.get_off())
        o_paused = bool(osn["brands"]) and not active_brands(osn["brands"], osn["brands_off"])
        if (not self.p_on.get() or p_paused) and (not osn["enabled"] or o_paused):
            return self.say("Все бренды выключены — включите хотя бы один бренд.", ERR)
        if osn["enabled"] and not self.s.osnovy.chat_id:
            return self.say("«Основы»: нажмите «Найти группу».", ERR)
        if osn["enabled"] and not osn["domains"]:
            return self.say("«Основы»: выберите хотя бы один сайт.", ERR)
        token, key, gkey, mode = self._conn_values()
        self.say("Проверяю…")
        self.save_btn.configure(state="disabled")

        def work():
            name = self.s.bot_name
            if token != self.app.settings.bot_token:
                _, name = check_token(self.app.http(), token)
            if key and key != self.app.settings.deepl_key:
                check_deepl(self.app.http(), key)
            if gkey and gkey != self.app.settings.gemini_key:
                check_gemini(self.app.http(), gkey)
            return name

        def done(name, err):
            self.save_btn.configure(state="normal")
            if err:
                return self.say(err_text(err), ERR)
            self.s.bot_token, self.s.bot_name, self.s.deepl_key, self.s.gemini_key = token, name, key, gkey
            self.s.brands, self.s.categories, self.s.domains = self.brands.get(), self.cats.get(), self.sites.get()
            self.s.brands_off = self.brands.get_off()
            self.s.interval_seconds = INTERVALS[self.interval.get()]
            self.s.price_min, self.s.price_max = price
            self.s.gemini_mode = GEMINI_MODES[mode]
            self.s.progrev_enabled = self.p_on.get()
            self.s.osnovy = replace(self.s.osnovy, **osn)
            self.app.apply_settings(self.s, restart=True)
            self.destroy()
        run_bg(self, work, done)


class ReportWindow(ctk.CTkToplevel):
    """Read-only text the user can copy and send."""

    def __init__(self, app, title: str, text: str):
        super().__init__(app)
        self.title(title)
        self.geometry("640x520")
        self.transient(app)
        ctk.CTkLabel(self, text="Нажмите «Скопировать» и вставьте текст в чат.", anchor="w").pack(
            fill="x", padx=12, pady=(10, 4))
        self.box = ctk.CTkTextbox(self, wrap="word")
        self.box.pack(fill="both", expand=True, padx=12)
        self.box.insert("1.0", text)
        self.box.configure(state="disabled")
        self.text = text
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=10)
        self.copied = ctk.CTkLabel(bar, text="", text_color=OK)
        self.copied.pack(side="left")
        ctk.CTkButton(bar, text="Закрыть", width=100, fg_color="transparent", border_width=1,
                      text_color=("gray10", "gray90"), command=self.destroy).pack(side="right")
        ctk.CTkButton(bar, text="Скопировать", width=120, command=self.copy).pack(side="right", padx=(0, 8))
        self.after(100, self.focus)

    def copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.text)
        self.copied.configure(text="Скопировано")


# ---------- application ----------

class App(ctk.CTk):
    def __init__(self, data: Path | None = None, photos: Path | None = None, minimized: bool = False,
                 http=requests.Session, start_stats: bool = True):
        super().__init__()
        self.data = Path(data) if data else app_dir()
        self.photos = Path(photos) if photos else photos_dir()
        self.http = http
        self.settings_path = self.data / "settings.json"
        self.settings = load_settings(self.settings_path)
        self.worker = Worker(lambda: build_all(self.settings, self.data, self.photos))
        self.stats_store = StatsStore(self.data / "stats.db")
        self._stats_clients: dict = {}
        self.stats = StatsCollector(self.stats_store, settings=self.stats_targets, client_for=self._stats_client)
        if self.settings.setup_done and self.settings.stats_auto and start_stats:
            self.stats.start()
        self.tray = None
        self.view = None
        self.restart_after_stop = False
        self.settings_win = None
        self._stats_changed = False
        self.stats.on_update = self._mark_stats_changed
        self.title("Vinted Monitor")
        self.geometry("760x680")
        self.minsize(600, 520)
        try:
            self._icon_ref = ctk.CTkImage(app_icon())
            from PIL import ImageTk
            self._tk_icon = ImageTk.PhotoImage(app_icon())
            self.iconphoto(True, self._tk_icon)
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self.bind_all("<Control-KeyPress>", clipboard_shortcut, add="+")
        self.bind_all("<Button-3>", show_edit_menu, add="+")
        if self.settings.setup_done:
            # works only after «Старт», also when opened by Windows at logon
            self.show_main()
        else:
            self.show_view(Wizard(self))
        self.started_by_windows = minimized
        self.autostart_file = self.data / "autostart.json"
        if minimized:
            autostart_mod.note(self.autostart_file, autostarted_at=time.time())
        if minimized and self.settings.setup_done:
            # opened by Windows at logon: sits at the clock, monitoring waits for «Старт»
            self.after(300, self.hide)
        if self.settings.autostart:
            self.after(500, self.refresh_autostart)
            if not minimized:
                self.after(800, self.check_last_logon)
        self.after(300, self.pump)
        self.updating, self.update_failures, self.update_fraction = False, 0, 0.0
        self.restart_args: list[str] | None = None     # set when an update was installed
        if getattr(sys, "frozen", False):
            updater.cleanup(Path(sys.executable))
        if self.settings.setup_done:
            self.after(3000, self.update_loop)

    # ---- updates: checked at every start and while running, installed without questions ----
    UPDATE_EVERY_MS = 30 * 60 * 1000

    def update_loop(self) -> None:
        self.check_update()
        self.after(self.UPDATE_EVERY_MS, self.update_loop)

    def version_text(self, extra: str = "") -> None:
        if isinstance(self.view, MainView):
            self.view.version.configure(text=f"Версия {updater.current_build()}" + (f": {extra}" if extra else ""))

    def check_update(self, manual: bool = False) -> None:
        if self.updating:
            return
        if manual:
            self.update_failures = 0
            self.version_text("проверяю…")

        def done(rel, err):
            if err or not rel:
                logging.info("update check failed: %s", err)
                return self.version_text("не удалось проверить обновления") if manual else None
            build = updater.current_build()
            if rel.build <= build or not (build or manual):
                return self.version_text("самая новая") if manual else None
            self.install_update(rel)
        run_bg(self, lambda: updater.latest(self.http()), done)

    def install_update(self, rel) -> None:
        """Download, swap the exe, open again as it was: monitoring goes on, hidden stays hidden."""
        if self.updating or self.update_failures >= 3:      # broken again and again: wait for the next start
            return
        if not getattr(sys, "frozen", False):
            return self.version_text("обновляется только VintedMonitor.exe")
        logging.info("update available: build %s", rel.build)
        self.updating, self.update_fraction = True, 0.0
        exe = Path(sys.executable)

        def show():
            if self.updating:
                self.version_text(f"обновляю до {rel.build}, {self.update_fraction * 100:.0f}%")
                self.after(500, show)

        def done(new, err):
            if err:
                return self._update_failed(err)
            self._finish_update(rel, exe, new)
        show()
        run_bg(self, lambda: updater.download(self.http(), rel, exe,
                                              progress=lambda f: setattr(self, "update_fraction", f)), done)

    def _update_failed(self, err) -> None:
        logging.warning("update failed: %s", err)
        self.updating = False
        self.update_failures += 1
        self.version_text("обновить не удалось, попробую позже")

    def _finish_update(self, rel, exe: Path, new: Path) -> None:
        if self._open_settings_win():        # unsaved settings must not vanish: wait until the window is closed
            self.after(5000, lambda: self._finish_update(rel, exe, new))
            return
        running = self.worker.running
        self.worker.request_stop()
        deadline = time.time() + 60

        def swap():
            if self.worker.alive and time.time() < deadline:   # let a card being sent finish: no half posts
                self.after(300, swap)
                return
            try:
                updater.swap(exe, new)
            except Exception as err:
                self._update_failed(err)
                if running:
                    self.start()
                return
            logging.info("updated to build %s, restarting", rel.build)
            self.restart_args = (["--updated"] + (["--start"] if running else []) + (["--hidden"] if self.tray else []))
            self.quit_app()
        swap()

    # views
    def show_view(self, view) -> None:
        if self.view is not None:
            self.view.destroy()
        self.view = view
        view.pack(fill="both", expand=True)

    def show_main(self, start: bool = False) -> None:
        self.show_view(MainView(self))
        self.refresh_today()
        if start:
            self.start()

    def apply_settings(self, s: Settings, restart: bool = False) -> None:
        self.settings = s
        save_settings(s, self.settings_path)
        if restart and self.worker.running:
            self.worker.request_stop()   # instant; the old check ends quietly in the background
            self.start()

    # monitor control
    def start(self) -> None:
        self.worker.start()
        if isinstance(self.view, MainView):
            self.view.set_running(True)
            self.view.set_error("")

    def stop(self) -> None:
        self.worker.request_stop()  # instant
        if isinstance(self.view, MainView):
            self.view.set_running(False)
            self.view.last.configure(text="Проверка: остановлена")

    def toggle(self) -> None:
        if self.worker.stopping:
            return
        self.stop() if self.worker.running else self.start()

    def pump(self) -> None:
        while not self.worker.events.empty():
            event = self.worker.events.get()
            if isinstance(self.view, MainView):
                self.handle(event)
        if self._stats_changed and isinstance(self.view, MainView) and self.view.brand_tab is not None:
            self._stats_changed = False
            self.view.brand_tab.reload()
        if isinstance(self.view, MainView):
            # the button and status always show what the monitor is really doing
            running = self.worker.running
            if self.view.toggle.cget("text") != ("Стоп" if running else "Старт"):
                self.view.set_running(running)
        self.after(300, self.pump)

    def handle(self, event) -> None:
        kind, view = event[0], self.view
        if kind in ("checking", "checked") and not self.worker.running:
            return  # left over from a check that was just stopped
        if kind == "checking":
            view.last.configure(text="Проверка: идёт…")
        elif kind == "report":          # a stopped check stays silent: the worker drops its events
            view.set_report(event[1], event[2])
        elif kind == "checked":
            view.last.configure(text="Проверка: " + time.strftime("%H:%M", time.localtime(event[1])))
            view.set_error("")
            self.refresh_today()
        elif kind == "posted":
            view.add_post(event[1])
            self.refresh_today()
        elif kind == "error":
            view.set_error(event[1])
        elif kind == "stopped":
            if self.worker.running:
                return  # a late «stopped» from the previous run: a new one is already going
            view.set_running(False)
            if self.restart_after_stop:
                self.restart_after_stop = False
                self.start()

    def refresh_today(self) -> None:
        if isinstance(self.view, MainView):
            n = 0
            for name in ("state.db", "state_osnovy.db"):
                try:
                    if (self.data / name).exists():
                        n += Store(self.data / name).count_sent_today()
                except Exception:
                    pass
            self.view.today.configure(text=f"Сегодня: {n}")

    # buttons
    def open_settings(self) -> None:
        if self.settings_win is not None and self.settings_win.winfo_exists():
            return self.settings_win.focus()
        self.settings_win = SettingsWindow(self)
        self.settings_win.focus()

    def _open_settings_win(self):
        win = self.settings_win
        return win if win is not None and win.winfo_exists() else None

    # ---- brands from the «Бренды» tab ----
    def current_brands(self, group: str) -> list[str]:
        win = self._open_settings_win()
        if win is not None:
            return win.current_brands(group)
        return list(self.settings.brands if group == "progrev" else self.settings.osnovy.brands)

    def add_brand(self, name: str, group: str) -> None:
        """Saved at once; an open settings window gets it too, so its «Сохранить» keeps it."""
        if norm(name) in {norm(b) for b in self.current_brands(group)}:
            return
        win = self._open_settings_win()
        if win is not None:
            win.add_brand(name, group)
        s = self.settings
        if group == "progrev":
            s = replace(s, brands=list(s.brands) + [name])
        else:
            s = replace(s, osnovy=replace(s.osnovy, brands=list(s.osnovy.brands) + [name]))
        self.apply_settings(s, restart=True)

    def _mark_stats_changed(self) -> None:
        self._stats_changed = True       # called from the collector thread; the window reads it in pump

    # ---- brand statistics (runs without «Старт», posts nothing) ----
    def stats_targets(self):
        """Sites for the statistics and the brands to check: your brands on your sites,
        catalog brands on at most 5 of your biggest sites (so a round takes ~2 hours)."""
        s = self.settings
        domains: list[str] = []
        for on, group_domains in ((s.progrev_enabled, s.domains), (s.osnovy.enabled, s.osnovy.domains)):
            if on:
                domains += [d for d in group_domains if d not in domains]
        domains = domains or list(s.domains) or ["www.vinted.it"]
        big = sorted(domains, key=lambda d: BIG_SITES.index(d) if d in BIG_SITES else 99)[:5]
        mine = []
        for b in list(s.brands) + list(s.osnovy.brands):
            if norm(b) not in {norm(x) for x in mine}:
                mine.append(b)
        brands = [(b, set(domains)) for b in mine]
        brands += [(b, set(big)) for b in catalog_brands() if norm(b) not in {norm(x) for x in mine}]
        return set(big), brands

    def _stats_client(self, domain: str):
        key = (threading.get_ident(), domain)
        if key not in self._stats_clients:
            self._stats_clients[key] = VintedClient(domain, make_session(), jar=self.data / "cookies")
        return self._stats_clients[key]

    def set_stats_auto(self, on: bool) -> None:
        self.apply_settings(replace(self.settings, stats_auto=on))
        if on and self.settings.setup_done:
            self.stats.start()
        else:
            self.stats.stop()

    def check_brand(self, name: str):
        return self.stats.check_now(name)

    def brand_stats(self) -> dict:
        return self.stats_store.stats(time.time())

    def known_brands(self) -> list[str]:
        """Built-in brands + brands the monitor has seen on Vinted (both groups)."""
        seen: list[str] = []
        for name in ("state.db", "state_osnovy.db"):
            try:
                if (self.data / name).exists():
                    seen += Store(self.data / name).brands_seen()
            except Exception:
                pass
        return all_brands(seen)

    def open_prompt(self, style: str = "progrev") -> None:
        load_prompt(self.data, style)  # creates the file on first use
        path = str(prompt_path(self.data, style))
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 - opens Notepad
        else:
            subprocess.Popen(["xdg-open", path])

    def open_photos(self) -> None:
        path = str(self.photos)
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 - opens Explorer
        else:
            subprocess.Popen(["xdg-open", path])

    def refresh_autostart(self) -> None:
        """Point Windows at this very exe: a newer download may sit somewhere else."""
        if not autostart_mod._load(self.autostart_file).get("enabled_at"):
            autostart_mod.note(self.autostart_file, enabled_at=time.time())
        if getattr(sys, "frozen", False):
            exe = sys.executable
            threading.Thread(target=lambda: logging.info("autostart refreshed: %s",
                                                          set_autostart(True, exe)), daemon=True).start()

    def diagnose_autostart(self, btn=None) -> None:
        """Facts from Windows itself, in a window with a «Скопировать» button."""
        from .autostart_diag import report
        exe = sys.executable if getattr(sys, "frozen", False) else ""
        if btn:
            btn.configure(state="disabled", text="Проверяю… (до минуты)")

        def done(text, err):
            if btn and btn.winfo_exists():
                btn.configure(state="normal", text="Проверить автозапуск")
            text = text or f"ошибка: {err}"
            logging.info("autostart check:\n%s", text)
            ReportWindow(self, "Проверка автозапуска", text)
        run_bg(self, lambda: report(exe) if exe else "Проверка работает только в VintedMonitor.exe.", done)

    def check_last_logon(self) -> None:
        """Autostart is on, the computer was restarted, but Windows did not start us: say why."""
        boot = autostart_mod.boot_time()
        data = autostart_mod._load(self.autostart_file)
        if not autostart_mod.missed_last_logon(self.autostart_file, boot):
            return
        if abs((data.get("reported_boot") or 0) - boot) < 120:
            return                                        # already told after this restart
        autostart_mod.note(self.autostart_file, reported_boot=boot)
        exe = sys.executable if getattr(sys, "frozen", False) else ""
        facts = autostart_mod.diagnose(exe) if exe else []
        logging.warning("not started at the last logon; facts: %s", "; ".join(facts))
        if isinstance(self.view, MainView):
            self.view.set_error("Windows не запустила программу при последнем входе. "
                                "Что видно сейчас: " + "; ".join(facts) +
                                ". Записи автозапуска только что обновлены — проверьте после перезагрузки.")

    def set_autostart(self) -> None:
        want = self.view.auto.get()
        ok = getattr(sys, "frozen", False) and set_autostart(want, sys.executable)
        if ok and want:
            autostart_mod.note(self.autostart_file, enabled_at=time.time())
        if not ok:
            self.view.auto.set(False)
            self.view.set_error("Автозапуск работает только в VintedMonitor.exe на Windows.")
            want = False
        self.apply_settings(replace(self.settings, autostart=want))

    # tray
    def hide(self) -> None:
        if not self.settings.setup_done:
            return self.quit_app()
        try:
            import pystray
        except Exception:
            return self.iconify()
        menu = pystray.Menu(pystray.MenuItem("Открыть", lambda: self.after(0, self.restore), default=True),
                            pystray.MenuItem("Выход", lambda: self.after(0, self.quit_app)))
        try:
            self.tray = pystray.Icon("VintedMonitor", app_icon(), "Vinted Monitor", menu)
            self.tray.run_detached()
        except Exception:
            # right after logon the taskbar may not be ready yet: try again shortly
            logging.exception("tray icon failed")
            self.tray = None
            self._tray_tries = getattr(self, "_tray_tries", 0) + 1
            if self._tray_tries <= 5:
                self.withdraw()
                return self.after(5000, self.hide)
            return self.iconify()
        self._tray_tries = 0
        self.withdraw()
        logging.info("hidden to the tray icon")
        if self.started_by_windows:
            self.started_by_windows = False
            self.after(2000, self._say_started)

    def _say_started(self) -> None:
        """A Windows notification, so it is clear the program did start with Windows."""
        try:
            if self.tray:
                self.tray.notify("Программа запущена и ждёт «Старт». Значок — у часов "
                                 "(если его не видно, нажмите стрелку ^ рядом с часами).", "Vinted Monitor")
        except Exception:
            logging.exception("notification failed")

    def restore(self) -> None:
        if self.tray:
            self.tray.stop()
            self.tray = None
        self.deiconify()
        self.lift()
        self.focus_force()  # so the first click hits a button instead of just activating the window

    def quit_app(self) -> None:
        """Close the program completely (not to the tray). Never waits for a slow request."""
        if self.tray:
            self.tray.stop()
            self.tray = None
        self.worker.request_stop()
        self.stats._stop.set()
        self.destroy()


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    clean_old_log(app_dir() / "monitor.log")
    pause.remember_in(app_dir() / "pause.json")
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(app_dir() / "monitor.log", encoding="utf-8")],
    )
    for handler in logging.getLogger().handlers:
        handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(message)s"))
    logging.info("start %s (build %s)", " ".join(argv), updater.current_build())
    if "--apply-update" in argv:            # used by the Windows build check: same swap + restart as the program itself
        exe = Path(sys.executable)
        updater.swap(exe, Path(argv[argv.index("--apply-update") + 1]))
        updater.restart(exe, ["--updated"])
        return
    from .single_instance import acquire
    lock = acquire()
    if lock is None:  # a second copy would post every card twice
        logging.info("another copy is already running")
        if {autostart_mod.FLAG, "--minimized", "--updated"} & set(argv):
            return            # started by Windows a second time (registry + shortcut): just quit
        root = tk.Tk()
        root.withdraw()
        from tkinter import messagebox
        messagebox.showinfo("Vinted Monitor", "Программа уже запущена — значок у часов.")
        root.destroy()
        return
    ctk.set_appearance_mode("system")
    try:
        app = App(minimized=bool({"--autostart", "--minimized"} & set(argv)))
        if "--start" in argv and app.settings.setup_done:   # was monitoring before an update: carry on
            app.after(500, app.start)
        if "--hidden" in argv and app.settings.setup_done:  # was at the clock before an update
            app.after(300, app.hide)
        if "--updated" in argv:
            app.version_text("обновлена")
        app.mainloop()
    except Exception:
        logging.exception("crashed")
        raise
    lock.close()                       # the new version needs the single-instance port
    if app.restart_args is not None:
        updater.restart(Path(sys.executable), app.restart_args)
