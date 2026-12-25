"""«Запускать вместе с Windows». Two independent ways, so one blocked way is not enough to stop it:
a value under HKCU\\...\\Run and a shortcut in the Startup folder. A second copy started at logon
quits silently, so both ways together still give one program.

The app is only opened at logon (at the clock); monitoring still waits for «Старт».
Does nothing on other systems.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager → «Автозагрузка» keeps its on/off switches here (first byte 2 = on, 3 = off)
APPROVED_RUN = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
APPROVED_FOLDER = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"
APPROVED_KEY = APPROVED_RUN
APPROVED_ON = b"\x02" + b"\x00" * 11
VALUE_NAME = "VintedMonitor"
LINK_NAME = "Vinted Monitor.lnk"
FLAG = "--autostart"
NO_WINDOW = 0x08000000


def autostart_command(exe: str) -> str:
    return f'"{exe}" {FLAG}'


def _default_winreg():
    if sys.platform != "win32":
        return None
    import winreg
    return winreg


def startup_folder() -> Path | None:
    base = os.environ.get("APPDATA")
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" if base else None


def make_shortcut(link: Path, exe: str, run=subprocess.run) -> bool:
    """A normal Windows shortcut, made by Windows itself (WScript.Shell through PowerShell)."""
    q = lambda s: str(s).replace("'", "''")
    script = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(link)}');"
              f"$s.TargetPath='{q(exe)}';$s.Arguments='{FLAG}';"
              f"$s.WorkingDirectory='{q(Path(exe).parent)}';$s.Save()")
    try:
        run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            timeout=30, check=True, capture_output=True, creationflags=NO_WINDOW)
    except Exception:
        return False
    return link.exists()


def _set_value(reg, path: str, kind, value) -> bool:
    try:
        key = reg.CreateKey(reg.HKEY_CURRENT_USER, path) if hasattr(reg, "CreateKey") else \
            reg.OpenKey(reg.HKEY_CURRENT_USER, path, 0, reg.KEY_SET_VALUE)
        with key:
            reg.SetValueEx(key, VALUE_NAME if path != APPROVED_FOLDER else LINK_NAME, 0, kind, value)
        return True
    except OSError:
        return False


def _delete_value(reg, path: str, name: str) -> None:
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, path, 0, reg.KEY_SET_VALUE) as key:
            reg.DeleteValue(key, name)
    except OSError:
        pass


def _read_value(reg, path: str, name: str):
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, path, 0, getattr(reg, "KEY_READ", 0x20019)) as key:
            return reg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def set_autostart(enabled: bool, exe: str, winreg="default", folder: Path | None = None,
                  shortcut=make_shortcut) -> bool:
    """Returns True when at least one way was applied (or, when switching off, nothing is left)."""
    reg = _default_winreg() if winreg == "default" else winreg
    if reg is None:
        return False
    folder = folder if folder is not None else startup_folder()
    link = folder / LINK_NAME if folder else None
    if not enabled:
        _delete_value(reg, RUN_KEY, VALUE_NAME)
        delete_logon_task()
        if link is not None:
            try:
                link.unlink()
            except OSError:
                pass
        return True
    ok = _set_value(reg, RUN_KEY, reg.REG_SZ, autostart_command(exe))
    if ok:
        _set_value(reg, APPROVED_RUN, reg.REG_BINARY, APPROVED_ON)    # undo «Отключено» in Task Manager
    if link is not None:
        try:
            link.parent.mkdir(parents=True, exist_ok=True)
            if shortcut(link, exe):
                ok = True
                _set_value(reg, APPROVED_FOLDER, reg.REG_BINARY, APPROVED_ON)
        except OSError:
            pass
    if is_admin():
        # Windows never starts a program that runs as administrator from Run or the Startup folder
        # (Explorer logs «PID 0»). A logon task with the highest rights does start it.
        ok = make_logon_task(exe) or ok
    unblock(exe)
    return ok


TASK_NAME = "Vinted Monitor"


def is_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def make_logon_task(exe: str, run=subprocess.run) -> bool:
    user = os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", "") if os.environ.get("USERNAME") else ""
    cmd = ["schtasks", "/create", "/f", "/tn", TASK_NAME, "/sc", "onlogon", "/rl", "highest",
           "/delay", "0000:20", "/tr", autostart_command(exe)]
    if user:
        cmd += ["/ru", user, "/it"]
    try:
        r = run(cmd, timeout=30, capture_output=True, creationflags=NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


def delete_logon_task(run=subprocess.run) -> None:
    if sys.platform != "win32":
        return
    try:
        run(["schtasks", "/delete", "/f", "/tn", TASK_NAME], timeout=30, capture_output=True, creationflags=NO_WINDOW)
    except Exception:
        pass


def unblock(exe: str) -> None:
    """Drop the «downloaded from the internet» mark: Windows may silently skip such files at logon."""
    if sys.platform != "win32":
        return
    try:
        os.remove(exe + ":Zone.Identifier")
    except OSError:
        pass


def diagnose(exe: str, winreg="default", folder: Path | None = None) -> list[str]:
    """What Windows has right now, in plain words (shown when the program did not start at logon)."""
    reg = _default_winreg() if winreg == "default" else winreg
    if reg is None:
        return ["автозапуск бывает только в Windows"]
    facts = []
    value = _read_value(reg, RUN_KEY, VALUE_NAME)
    if value is None:
        facts.append("запись в автозагрузке: НЕТ")
    elif value != autostart_command(exe):
        facts.append(f"запись в автозагрузке указывает на другой файл: {value}")
    else:
        facts.append("запись в автозагрузке: есть")
    for path, name, what in ((APPROVED_RUN, VALUE_NAME, "запись"), (APPROVED_FOLDER, LINK_NAME, "ярлык")):
        flag = _read_value(reg, path, name)
        if flag and flag[0] % 2 == 1:
            facts.append(f"{what} ОТКЛЮЧЕН(А) в Диспетчере задач → Автозагрузка")
    folder = folder if folder is not None else startup_folder()
    if folder is not None:
        facts.append("ярлык в папке автозагрузки: " + ("есть" if (folder / LINK_NAME).exists() else "НЕТ"))
    if is_admin():
        facts.append("программа запущена с правами администратора — такие Windows не запускает из автозагрузки, "
                     "поэтому добавлено задание в Планировщике заданий")
    if not Path(exe).exists():
        facts.append(f"файла программы нет на месте: {exe}")
    return facts


# ---- did Windows really start us at the last logon? ----

def boot_time() -> float | None:
    if sys.platform != "win32":
        return None
    import ctypes
    return time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def note(path: Path, **values) -> None:
    data = _load(path)
    data.update(values)
    try:
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def missed_last_logon(path: Path, boot: float | None) -> bool:
    """True when autostart was on before the computer started, yet no logon start was recorded."""
    data = _load(path)
    since = data.get("enabled_at")
    if boot is None or not since or since > boot:
        return False
    return (data.get("autostarted_at") or 0) < boot
