import time

from vinted_monitor.autostart import (APPROVED_FOLDER, APPROVED_KEY, LINK_NAME, RUN_KEY, autostart_command,
                                      diagnose, missed_last_logon, note, set_autostart)
from vinted_monitor.config import Config
from vinted_monitor.worker import Worker


class D:
    on_posted = None
    sleep = None


def drain(w, timeout=2.0):
    out, end = [], time.time() + timeout
    while time.time() < end:
        while not w.events.empty():
            out.append(w.events.get())
        if any(e[0] == "checked" for e in out):
            break
        time.sleep(0.01)
    return out


def test_worker_runs_and_reports():
    def run(cfg, deps, now):
        deps.on_posted({"brand": "Nike", "title": "T", "price": "$5", "url": "u"})
        return 1
    w = Worker(lambda: (Config(domains=["x"], interval_seconds=60), D()), run=run)
    w.start()
    events = drain(w)
    w.stop()
    kinds = [e[0] for e in events]
    assert "posted" in kinds and ("checked" in kinds)
    assert [e for e in events if e[0] == "checked"][0][2] == 1
    assert not w.running


def test_worker_reports_errors_and_keeps_going():
    calls = []

    def run(cfg, deps, now):
        calls.append(1)
        raise RuntimeError("boom")
    w = Worker(lambda: (Config(domains=["x"], interval_seconds=0), D()), run=run, min_interval=0.01)
    w.start()
    time.sleep(0.2)
    w.stop()
    events = []
    while not w.events.empty():
        events.append(w.events.get())
    assert any(e[0] == "error" and "boom" in e[1] for e in events)
    assert len(calls) >= 2


def test_worker_setup_failure_stops():
    def bad():
        raise ValueError("нет токена")
    w = Worker(bad)
    w.start()
    w.join(1)
    assert not w.running
    assert ("error", "нет токена") in [w.events.get() for _ in range(w.events.qsize())]


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    KEY_READ = 1
    REG_SZ = 1
    REG_BINARY = 3

    def __init__(self):
        self.values = {}

    def OpenKey(self, root, path, reserved=0, access=0):
        self.path = path
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def SetValueEx(self, key, name, reserved, kind, value):
        self.values[(self.path, name)] = value

    def QueryValueEx(self, key, name):
        if (self.path, name) not in self.values:
            raise FileNotFoundError
        return self.values[(self.path, name)], 1

    def DeleteValue(self, key, name):
        if (self.path, name) not in self.values:
            raise FileNotFoundError
        del self.values[(self.path, name)]


def fake_shortcut(link, exe):
    link.write_text(exe, encoding="utf-8")
    return True


def test_autostart_on_off(tmp_path):
    reg = FakeWinreg()
    exe = r"C:\Apps\VintedMonitor.exe"
    assert set_autostart(True, exe, winreg=reg, folder=tmp_path, shortcut=fake_shortcut)
    assert reg.values[(RUN_KEY, "VintedMonitor")] == autostart_command(exe) == f'"{exe}" --autostart'
    assert reg.values[(APPROVED_KEY, "VintedMonitor")][0] == 2       # «Отключено» in Task Manager undone
    assert (tmp_path / LINK_NAME).read_text(encoding="utf-8") == exe   # second way: Startup folder shortcut
    assert reg.values[(APPROVED_FOLDER, LINK_NAME)][0] == 2
    assert set_autostart(False, exe, winreg=reg, folder=tmp_path, shortcut=fake_shortcut)
    assert (RUN_KEY, "VintedMonitor") not in reg.values and not (tmp_path / LINK_NAME).exists()
    assert set_autostart(False, exe, winreg=reg, folder=tmp_path)  # already off is fine


def test_autostart_works_when_only_the_shortcut_fails(tmp_path):
    reg = FakeWinreg()
    assert set_autostart(True, r"C:\x.exe", winreg=reg, folder=tmp_path, shortcut=lambda l, e: False)
    assert (RUN_KEY, "VintedMonitor") in reg.values


def test_autostart_unavailable_off_windows():
    assert set_autostart(True, "/usr/bin/x", winreg=None) is False


def test_diagnose_says_what_is_wrong(tmp_path):
    reg = FakeWinreg()
    exe = str(tmp_path / "VintedMonitor.exe")
    facts = diagnose(exe, winreg=reg, folder=tmp_path)
    assert "запись в автозагрузке: НЕТ" in facts and "ярлык в папке автозагрузки: НЕТ" in facts
    assert any("файла программы нет" in f for f in facts)
    (tmp_path / "VintedMonitor.exe").write_bytes(b"x")
    set_autostart(True, exe, winreg=reg, folder=tmp_path, shortcut=fake_shortcut)
    reg.path = APPROVED_KEY
    reg.SetValueEx(None, "VintedMonitor", 0, 3, b"\x03" + b"\x00" * 11)   # user switched it off in Task Manager
    facts = diagnose(exe, winreg=reg, folder=tmp_path)
    assert facts[0] == "запись в автозагрузке: есть"
    assert any("ОТКЛЮЧЕН" in f for f in facts)
    reg.path = RUN_KEY
    reg.SetValueEx(None, "VintedMonitor", 0, 1, '"C:\\old\\VintedMonitor.exe" --autostart')
    assert "другой файл" in diagnose(exe, winreg=reg, folder=tmp_path)[0]


def test_missed_last_logon(tmp_path):
    f = tmp_path / "autostart.json"
    assert not missed_last_logon(f, 1000)                  # never switched on
    note(f, enabled_at=500)
    assert missed_last_logon(f, 1000)                      # on before the restart, no logon start seen
    note(f, autostarted_at=1010)
    assert not missed_last_logon(f, 1000)                  # Windows did start it
    note(f, enabled_at=2000)
    assert not missed_last_logon(f, 1000)                  # switched on after the restart: nothing expected
    assert not missed_last_logon(f, None)                  # not Windows


def test_worker_runs_every_group_each_check():
    seen = []

    class G:
        def __init__(self, name):
            self.group, self.on_posted, self.sleep, self.should_stop = name, None, None, None

    def run(cfg, deps, now):
        seen.append(deps.group)
        return 1
    builds = lambda: [(Config(domains=["x"], interval_seconds=60), G("Прогревы")),
                      (Config(domains=["x"], interval_seconds=60), G("Основы"))]
    w = Worker(builds, run=run)
    w.start()
    events = drain(w)
    w.stop()
    assert seen[:2] == ["Прогревы", "Основы"]
    assert [e for e in events if e[0] == "checked"][0][2] == 2


def test_autostart_report_masks_the_user_name(monkeypatch):
    import vinted_monitor.autostart_diag as diag
    monkeypatch.setattr(diag.sys, "platform", "win32")

    class R:
        stdout = "program file: C:\\Users\\Alice\\Downloads\\VintedMonitor.exe\nExplorer started this program (14 days): 0"
        stderr = ""
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        return R()
    out = diag.report(r"C:\Users\Alice\Downloads\VintedMonitor.exe", run=run)
    assert "Alice" not in out and "C:\\Users\\<имя>\\Downloads" in out
    assert seen["env"]["VM_EXE"].endswith("VintedMonitor.exe")
