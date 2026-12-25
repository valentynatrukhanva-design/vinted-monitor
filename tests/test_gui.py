"""Smoke test of the window under a virtual display (skipped where Tk is unavailable)."""
import os
import time

import pytest

tk = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")
if not os.environ.get("DISPLAY") and os.name != "nt":
    pytest.skip("no display", allow_module_level=True)

from vinted_monitor.config import Config  # noqa: E402
from vinted_monitor.gui import App, MainView, Wizard  # noqa: E402
from vinted_monitor.settings import load_settings  # noqa: E402
from vinted_monitor.worker import Worker  # noqa: E402
from fakes import FakeResponse, FakeSession  # noqa: E402


def ok(result):
    return FakeResponse(200, {"ok": True, "result": result})


ROUTES = {
    "/getMe": ok({"id": 91, "username": "Cheker_shkaf"}),
    "/getUpdates": ok([{"message": {"chat": {"id": -1001234567890, "title": "Каталог",
                                             "type": "supergroup", "is_forum": True}}}]),
    "/getChat": ok({"is_forum": True}),
    "/getChatMember": ok({"status": "administrator", "can_manage_topics": True}),
    "/v2/usage": FakeResponse(200, {"character_count": 0, "character_limit": 500000}),
    "generativelanguage.googleapis.com/v1beta/models": FakeResponse(200, {"models": [
        {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}]}),
    "createForumTopic": ok({"message_thread_id": 3}),
    "sendMessage": ok({}),
}


def new_app(*args, **kwargs):
    """GitHub's Windows runners sometimes fail to start Tk again in the same process
    ("Can't find a usable init.tcl ... No error"); the program itself starts Tk once."""
    kwargs.setdefault("start_stats", False)   # no background Vinted traffic in tests
    for attempt in range(5):
        try:
            return App(*args, **kwargs)
        except tk.TclError:
            if attempt == 4:
                raise
            time.sleep(1)


def settle(app, cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        app.update()
        if cond():
            return True
        time.sleep(0.02)
    return False


class D:
    on_posted = None
    sleep = None


def test_wizard_then_main(tmp_path):
    app = new_app(data=tmp_path, photos=tmp_path / "photos", http=lambda: FakeSession(ROUTES))
    app.worker = Worker(lambda: (Config(domains=["x"], interval_seconds=60), D()), run=lambda *a: 0)
    try:
        w = app.view
        assert isinstance(w, Wizard) and str(w.next.cget("state")) == "disabled"

        w.token.insert(0, "91:AAAAAAAAAAAAAAAAAAAAAAAA")
        w.check_bot()
        assert settle(app, lambda: w.valid)
        assert "@Cheker_shkaf" in w.status.cget("text")
        w.forward()

        w.find_group()
        assert settle(app, lambda: w.valid)
        assert w.s.chat_id == "-1001234567890"
        w.forward()

        assert w.next.cget("text") == "Пропустить"
        w.key.insert(0, "AIzaSyTESTTESTTESTTESTTESTTEST")
        w.check_ai_key()
        assert settle(app, lambda: w.valid)
        assert "gemini-3.8-flash" in w.status.cget("text")
        w.forward()

        w.brands.entry.insert(0, "Lululemon")
        w.brands.add()
        w.cats.vars["Худи"].set(True)
        w.price.low.insert(0, "50")
        w.price.high.insert(0, "20")
        w.forward()
        assert "больше" in w.status.cget("text")      # «от» > «до» is refused
        w.price.low.delete(0, "end")
        w.price.low.insert(0, "10,5")
        w.forward()

        w.send_test()
        assert settle(app, lambda: w.valid)
        w.forward()

        assert isinstance(app.view, MainView)
        saved = load_settings(tmp_path / "settings.json")
        assert saved.setup_done and saved.brands == ["Lululemon"] and saved.categories == ["Худи"]
        assert (saved.price_min, saved.price_max) == (10.5, 20.0)
        assert saved.gemini_key == "AIzaSyTESTTESTTESTTESTTESTTEST"
        assert settle(app, lambda: "Проверка: " in app.view.last.cget("text") and "—" not in app.view.last.cget("text"))

        app.handle(("posted", {"brand": "Lululemon", "title": "Women's Black Tank, Size 4", "price": "$34", "url": "u"}))
        assert len(app.view.rows) == 1
        app.handle(("error", "Vinted не отвечает"))
        assert "Vinted" in app.view.error.cget("text")
        app.toggle()
        assert app.view.toggle.cget("text") in ("Останавливаю…", "Старт")
        assert settle(app, lambda: app.view.toggle.cget("text") == "Старт")
        assert "Остановлено" in app.view.state_lbl.cget("text")
    finally:
        app.worker.stop()
        app.destroy()


def test_second_launch_opens_main(tmp_path):
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "1:A", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        assert isinstance(app.view, MainView)
        for _ in range(10):
            app.update()
        assert not app.worker.running                       # waits for «Старт»
        assert app.view.toggle.cget("text") == "Старт"
        assert "Остановлено" in app.view.state_lbl.cget("text")
    finally:
        app.worker.stop()
        app.destroy()


class Ev:
    def __init__(self, widget, keycode, keysym):
        self.widget, self.keycode, self.keysym = widget, keycode, keysym


def test_paste_works_with_russian_layout(tmp_path):
    from vinted_monitor.gui import clipboard_shortcut
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        entry = app.view.token._entry
        app.clipboard_clear()
        app.clipboard_append("91:TOKEN")
        assert clipboard_shortcut(Ev(entry, 86, "Cyrillic_em")) == "break"
        app.update()
        assert app.view.token.get() == "91:TOKEN"
        assert clipboard_shortcut(Ev(entry, 86, "v")) is None  # English layout: Tk handles it itself
    finally:
        app.worker.stop()
        app.destroy()


def test_right_click_menu_has_paste(tmp_path):
    from vinted_monitor.gui import edit_menu
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        menu = edit_menu(app.view.token._entry)
        labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)]
        assert labels == ["Вырезать", "Копировать", "Вставить", "Выделить всё"]
    finally:
        app.worker.stop()
        app.destroy()


def test_paste_button(tmp_path):
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        app.clipboard_clear()
        app.clipboard_append(" 91:FROMBUTTON\n")
        row = app.view.token.master
        button = [w for w in row.winfo_children() if isinstance(w, ctk.CTkButton)][0]
        assert button.cget("text") == "Вставить"
        button.invoke()
        assert app.view.token.get() == "91:FROMBUTTON"
    finally:
        app.worker.stop()
        app.destroy()


def test_sites_select_all(tmp_path):
    from vinted_monitor.gui import CheckGroup, SITES
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        group = CheckGroup(app, SITES, ["www.vinted.it"], select_all=True)
        assert len(group.vars) == 25 and group.all_btn.cget("text") == "Выбрать все"
        group.toggle_all()
        assert len(group.get()) == 25 and group.all_btn.cget("text") == "Снять все"
        group.toggle_all()
        assert group.get() == []
    finally:
        app.worker.stop()
        app.destroy()


def test_settings_window_model_choice(tmp_path):
    from vinted_monitor.gui import SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true, "gemini_key": "AQ.x"}',
        encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        win = SettingsWindow(app)
        assert win.mode.get() == "Авто: основная, потом Lite"
        win.mode.set("Lite")
        win.save()
        assert settle(app, lambda: load_settings(tmp_path / "settings.json").gemini_mode == "lite")
        assert not app.worker.running          # saving settings does not start a stopped monitor
    finally:
        app.worker.stop()
        app.destroy()


def test_exit_button_closes_program(tmp_path):
    (tmp_path / "settings.json").write_text('{"bot_token": "1:A", "chat_id": "-1", "setup_done": true}',
                                            encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    app.worker = Worker(lambda: (Config(domains=["x"], interval_seconds=60), D()), run=lambda *a: 0)
    app.start()
    assert app.view.exit_btn.cget("text") == "Выход"
    app.view.exit_btn.invoke()
    assert not app.worker.running
    try:
        app.winfo_exists()
        alive = True
    except tk.TclError:
        alive = False
    assert not alive


def test_start_works_first_time_after_stop_or_settings_save(tmp_path):
    (tmp_path / "settings.json").write_text('{"bot_token": "1:A", "chat_id": "-1", "setup_done": true}',
                                            encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    app.worker = Worker(lambda: (Config(domains=["x"], interval_seconds=60), D()), run=lambda *a: 0)
    try:
        app.view.toggle.invoke()                 # Старт
        app.view.toggle.invoke()                 # Стоп
        app.view.toggle.invoke()                 # Старт again before the window handled «stopped»
        settle(app, lambda: False, timeout=1.0)  # let the window process every queued event
        assert app.worker.running
        assert app.view.toggle.cget("text") == "Стоп" and "Работает" in app.view.state_lbl.cget("text")

        app.apply_settings(app.settings, restart=True)   # «Сохранить» while running
        settle(app, lambda: False, timeout=1.0)
        assert app.worker.running and app.view.toggle.cget("text") == "Стоп"
    finally:
        app.worker.stop()
        app.destroy()


def test_osnovy_tab(tmp_path):
    from vinted_monitor.gui import SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        win = SettingsWindow(app)
        win.o_on.set(True)
        win.save()
        assert "Найти группу" in win.status.cget("text")            # can't switch on without a group
        win.find_osnovy_group()
        assert settle(app, lambda: win.s.osnovy.chat_id == "-1001234567890")
        win.o_brands.entry.insert(0, "Lululemon")
        win.o_brands.add()
        win.o_period.value.delete(0, "end")
        win.o_period.value.insert(0, "7")
        win.o_period.unit.set("дней")
        win.save()
        assert settle(app, lambda: load_settings(tmp_path / "settings.json").osnovy.enabled)
        o = load_settings(tmp_path / "settings.json").osnovy
        assert o.brands == ["Lululemon"] and o.max_age_hours == 168 and o.chat_title == "Каталог"
    finally:
        app.worker.stop()
        app.destroy()


def test_period_field_validation(tmp_path):
    from vinted_monitor.gui import PeriodField
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        f = PeriodField(app, 72)
        assert f.value.get() == "3" and f.unit.get() == "дней" and f.get() == 72
        f.value.delete(0, "end")
        f.value.insert(0, "abc")
        with pytest.raises(ValueError):
            f.get()
    finally:
        app.worker.stop()
        app.destroy()


def test_progrev_switch(tmp_path):
    from vinted_monitor.gui import SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        win = SettingsWindow(app)
        assert win.p_on.get() is True
        win.p_on.set(False)
        win.save()
        assert "хотя бы одну" in win.status.cget("text")       # both groups off is refused
        win.o_on.set(True)
        win.find_osnovy_group()
        assert settle(app, lambda: win.s.osnovy.chat_id == "-1001234567890")
        win.save()
        assert settle(app, lambda: load_settings(tmp_path / "settings.json").progrev_enabled is False)
    finally:
        app.worker.stop()
        app.destroy()


def test_brand_autocomplete(tmp_path):
    from vinted_monitor.brands import all_brands
    from vinted_monitor.gui import BrandEditor
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        ed = BrandEditor(app, [], known=lambda: all_brands(["Zzz Studio"]))
        ed.pack()
        ed.entry.insert(0, "Le")
        ed.update_suggestions()
        names = [b.cget("text") for b in ed.suggestion_buttons()]
        assert "Levi's" in names and len(names) <= 8
        [b for b in ed.suggestion_buttons() if b.cget("text") == "Levi's"][0].invoke()
        assert ed.get() == ["Levi's"] and ed.entry.get() == "" and ed.suggestion_buttons() == []

        ed.entry.insert(0, "levis")          # typed without apostrophe, then «+»
        ed.add()
        assert ed.get() == ["Levi's"]        # recognised as the same brand, no duplicate

        ed.entry.insert(0, "arcteryx")
        ed.add()
        assert ed.get() == ["Levi's", "Arc'teryx"]

        ed.entry.insert(0, "zz")
        ed.update_suggestions()
        assert [b.cget("text") for b in ed.suggestion_buttons()] == ["Zzz Studio"]   # seen on Vinted
    finally:
        app.worker.stop()
        app.destroy()


def test_brand_switches(tmp_path):
    from vinted_monitor.gui import BrandEditor
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        ed = BrandEditor(app, ["Lululemon", "Levi's"], off=["Levi's"])
        assert ed.get_off() == ["Levi's"]
        ed.switches["Levi's"].set(True)
        ed.switches["Lululemon"].set(False)
        assert ed.get() == ["Lululemon", "Levi's"] and ed.get_off() == ["Lululemon"]
        ed.entry.insert(0, "Nike")
        ed.add()
        assert ed.switches["Nike"].get() is True          # new brands start switched on
    finally:
        app.worker.stop()
        app.destroy()


def test_brands_tab(tmp_path):
    import time as _t
    from vinted_monitor.gui import SettingsWindow
    from vinted_monitor.listing import Listing
    from vinted_monitor.stats import StatsStore
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true, "brands": ["Nike"]}',
        encoding="utf-8")
    now = _t.time()
    st = StatsStore(tmp_path / "stats.db")
    st.add_clock_point(1_000_000, now - 10 * 86400)
    st.add_clock_point(1_000_000 + 10 * 86400, now)
    newest = 1_000_000 + 10 * 86400
    mk = lambda i, b: Listing(id=i, domain="d", url="u", title="t", brand=b, size="S", price_eur=30)
    st.save_snapshot("Lululemon", "www.vinted.it", [mk(newest - k * 3600, "Lululemon") for k in range(4)], now)
    st.save_snapshot("Nike", "www.vinted.it", [mk(newest - 3 * 86400, "Nike")], now)
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        view = app.view
        assert view.brand_tab is None                            # built only when opened
        bt = view.show_brands()                                   # a tab on the main screen
        assert view.tabs.get() == "Бренды"
        bt.show_group("Топ продаж")
        assert "Lululemon" in bt.names() and "Nike" in bt.names()
        assert bt.table.set("lululemon", "day") == "4"
        assert bt.table.heading("day", "text") == "За 24 ч"
        assert bt.where("Nike") == "Прог"
        bt.select("Nike")
        assert str(bt.to_progrev.cget("state")) == "disabled"   # already in «Прогревы»
        bt.select("Lululemon")
        bt.to_progrev.invoke()
        bt.to_osnovy.invoke()
        saved = load_settings(tmp_path / "settings.json")        # saved at once, no «Сохранить» needed
        assert "Lululemon" in saved.brands and "Lululemon" in saved.osnovy.brands
        assert bt.where("Lululemon") == "Прог, Осн"
        win = SettingsWindow(app)                                 # settings show it too
        assert "Lululemon" in win.brands.get()
        assert "Бренды" not in win.tabs._tab_dict
        app.settings_win = win
        bt.show_group("Ваша статистика")
        assert bt.names()[:2] == ["Lululemon", "Nike"]
        bt.search.insert(0, "lulu")
        bt.refresh()
        assert bt.names() == ["Lululemon"]

        app.check_brand = lambda name: {"name": name, "day": 700, "exact": False, "week": None, "days": 2,
                                        "trend": None, "median_eur": 55, "feed_day": 0}
        bt.select("Lululemon")
        bt.run_check()
        assert settle(app, lambda: bt.stats_line("Lululemon") == "≈ 700 · после 2-й проверки · €55 · после 3-й проверки")

        app._mark_stats_changed()                                 # the background round finished
        assert settle(app, lambda: not app._stats_changed)
        assert bt.selected() == "Lululemon"
    finally:
        app.worker.stop()
        app.destroy()


def test_stats_targets(tmp_path):
    from vinted_monitor.brand_catalog import catalog_brands
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "1:A", "chat_id": "-1", "setup_done": true, "brands": ["Nike"],'
        ' "domains": ["www.vinted.dk", "www.vinted.fr", "www.vinted.de", "www.vinted.it", "www.vinted.es",'
        ' "www.vinted.co.uk", "www.vinted.si"]}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        feed, brands = app.stats_targets()
        assert len(feed) == 5 and "www.vinted.si" not in feed and "www.vinted.dk" not in feed
        pairs = dict(brands)
        assert len(pairs["Nike"]) == 7                       # your brand: all your sites
        assert pairs[next(b for b in catalog_brands() if b != "Nike")] == feed
    finally:
        app.worker.stop()
        app.destroy()


def test_settings_saves_without_opening_other_tabs(tmp_path):
    from vinted_monitor.gui import SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true, "gemini_key": "AQ.k",'
        ' "gemini_mode": "lite", "osnovy": {"enabled": true, "chat_id": "-2", "brands": ["Nike"], "max_age_hours": 72}}',
        encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        win = SettingsWindow(app)
        win.brands.entry.insert(0, "Levis")
        win.brands.add()
        win.save()
        assert settle(app, lambda: "Levi's" in load_settings(tmp_path / "settings.json").brands)
        saved = load_settings(tmp_path / "settings.json")
        assert saved.gemini_key == "AQ.k" and saved.gemini_mode == "lite"         # untouched tabs kept
        assert saved.osnovy.enabled and saved.osnovy.brands == ["Nike"] and saved.osnovy.max_age_hours == 72
        assert not win.winfo_exists() or not win.built("Основы")
    finally:
        app.worker.stop()
        app.destroy()


def test_copy_brand_name(tmp_path):
    from vinted_monitor.gui import BrandEditor, SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true, "brands": ["Levi\\u0027s"]}',
        encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        win = SettingsWindow(app)
        win.brands.copy_buttons["Levi's"].invoke()                 # ⧉ next to a brand in the list
        assert app.clipboard_get() == "Levi's"
        assert "Скопировано" in win.status.cget("text")
        bt = app.view.show_brands()
        bt.show_group("Классика")
        bt.select("Ralph Lauren")
        bt.copy_btn.invoke()                                       # «Скопировать» under the table
        assert app.clipboard_get() == "Ralph Lauren"
    finally:
        app.worker.stop()
        app.destroy()


def test_clear_cache_button(tmp_path):
    from vinted_monitor.gui import SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    photos = tmp_path / "p"
    (photos / "2026-12-01_1_x").mkdir(parents=True)
    (photos / "2026-12-01_1_x" / "1.jpg").write_bytes(b"x" * 300_000)
    app = new_app(data=tmp_path, photos=photos, http=lambda: FakeSession(ROUTES))
    try:
        win = SettingsWindow(app)
        assert "МБ" in win.clear_btn.cget("text") or "КБ" in win.clear_btn.cget("text")
        win.confirm = lambda text: False                          # «Нет» in the confirmation
        win.clear_btn.invoke()
        assert (photos / "2026-12-01_1_x" / "1.jpg").exists()
        win.confirm = lambda text: True
        win.clear_btn.invoke()
        assert settle(app, lambda: not (photos / "2026-12-01_1_x").exists())
        assert (tmp_path / "settings.json").exists()
        assert settle(app, lambda: "Освобождено" in win.status.cget("text"))
    finally:
        app.worker.stop()
        app.destroy()


def test_autostart_check_window(tmp_path):
    from vinted_monitor.gui import ReportWindow, SettingsWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        assert settle(app, lambda: app.view.auto_box.winfo_ismapped())   # «start with Windows» is shown
        assert not hasattr(app.view, "diag_btn")                 # no extra button on the main screen
        SettingsWindow(app).diag_btn.invoke()
        assert settle(app, lambda: any(isinstance(w, ReportWindow) for w in app.winfo_children()))
        win = next(w for w in app.winfo_children() if isinstance(w, ReportWindow))
        assert "VintedMonitor.exe" in win.text
        win.copy()
        assert app.clipboard_get() == win.text
    finally:
        app.worker.stop()
        app.destroy()


def test_check_report_shown_in_window(tmp_path):
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        app.handle(("report", "Прогревы", {"found": 480, "sent": 410, "category": 52}))
        text = app.view.report.cget("text")
        assert text == "Прогревы: найдено 480 · отправлено 0 · уже были 410 · не та категория 52"
    finally:
        app.worker.stop()
        app.destroy()


def test_update_installs_itself_without_questions(tmp_path, monkeypatch):
    import sys
    import tkinter
    from vinted_monitor import updater
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    exe = tmp_path / "VintedMonitor.exe"
    exe.write_bytes(b"MZold")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(updater, "current_build", lambda: 50)
    monkeypatch.setattr(updater, "latest", lambda s: updater.Release(51, "u", 1))
    broken = {"on": True}

    def download(session, rel, dest, progress=None):
        if broken["on"]:
            raise updater.UpdateError("cut off")
        progress(1.0)
        new = dest.with_name(dest.name + ".new")
        new.write_bytes(b"MZnew")
        return new
    monkeypatch.setattr(updater, "download", download)
    app.start()
    app.check_update()
    assert settle(app, lambda: "не удалось" in app.view.version.cget("text"))
    assert exe.read_bytes() == b"MZold" and app.worker.running and not app.updating   # nothing broke
    broken["on"] = False
    app.open_settings()
    app.check_update()
    assert not settle(app, lambda: app.restart_args is not None)       # waits for the settings window
    app.settings_win.destroy()
    app.after(0, lambda: None)
    import time
    end = time.time() + 20
    while app.restart_args is None and time.time() < end:
        try:
            app.update()
        except tkinter.TclError:
            break
        time.sleep(0.02)
    assert app.restart_args == ["--updated", "--start"]                # carries on monitoring
    assert exe.read_bytes() == b"MZnew" and (tmp_path / "VintedMonitor.exe.old").read_bytes() == b"MZold"


def test_report_button_and_manual_update_check(tmp_path, monkeypatch):
    from vinted_monitor import updater
    from vinted_monitor.gui import ReportWindow
    (tmp_path / "settings.json").write_text(
        '{"bot_token": "91:AAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true}', encoding="utf-8")
    app = new_app(data=tmp_path, photos=tmp_path / "p", http=lambda: FakeSession(ROUTES))
    try:
        v = app.view
        monkeypatch.setattr(updater, "current_build", lambda: 50)
        v.set_report("Прогревы", {"site_down": 1, "_by_site": {"www.vinted.it": {"site_down": 1}},
                                  "_site_why": {"www.vinted.it": "Vinted ограничил запросы, программа ждёт до 15:40 (код 403)"},
                                  "_why": "Vinted ограничил запросы, программа ждёт до 15:40 (код 403)",
                                  "_now": "", "_sites": "1/1"})
        win = v.open_report()
        assert isinstance(win, ReportWindow) and "vinted.it: Vinted ограничил" in win.text
        win.destroy()

        def broken(session):
            raise OSError("no net")
        for answer, words in ((lambda s: updater.Release(50, "u", 1), "самая новая"), (broken, "не удалось"),
                              (lambda s: updater.Release(51, "u", 1), "только VintedMonitor.exe")):
            monkeypatch.setattr(updater, "latest", answer)
            v.update_btn.invoke()
            assert settle(app, lambda: words in v.version.cget("text"))
        import os
        if os.environ.get("SHOT"):
            app.version_text()
            app.geometry("767x680+0+0"); app.update(); settle(app, lambda: False)
            __import__("subprocess").run(["import", "-window", "root", os.environ["SHOT"]])
    finally:
        app.worker.stop()
        app.destroy()
