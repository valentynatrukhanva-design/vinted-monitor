"""Vinted refused (403/429): leave the site alone for a while instead of asking again and again."""
import pytest

from fakes import FakeResponse, FakeSession
from vinted_monitor import pause
from vinted_monitor.app import report_text
from vinted_monitor.stats import StatsCollector, StatsStore
from vinted_monitor.vinted_client import VintedClient, VintedError

OK = {"items": []}


def client(session, domain="www.vinted.it"):
    return VintedClient(domain, session, sleep=lambda s: None)


def test_refusal_pauses_the_site_then_recovers(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(pause, "clock", lambda: now[0])
    s = FakeSession({"svc-catalogue": [FakeResponse(403), FakeResponse(403), FakeResponse(403), FakeResponse(403),
                                       FakeResponse(200, OK)],
                     "www.vinted.it/": FakeResponse(200, content=b"<html>")})
    with pytest.raises(VintedError) as e:
        client(s).search([1], [])
    assert "403" in e.value.reason and "ждёт до" in e.value.reason
    assert len([c for c in s.calls if "svc-catalogue" in c[1]]) == 2      # one refresh of cookies, no hammering
    before = len(s.calls)
    for call in (lambda: client(s).search([1], []), lambda: client(s).brand_id("Nike")):
        with pytest.raises(VintedError):
            call()                                                         # another part of the program, same site
    assert len(s.calls) == before
    assert pause.left("www.vinted.it") == 1800 and pause.left("www.vinted.fr") == 0
    now[0] += 1801
    with pytest.raises(VintedError):
        client(s).search([1], [])
    assert pause.left("www.vinted.it") == 3600                             # refused again: a longer pause
    now[0] += 3601
    assert client(s).search([1], []) == []
    assert pause.left("www.vinted.it") == 0


def test_statistics_wait_too_and_keep_old_numbers(tmp_path, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(pause, "clock", lambda: now[0])
    pause.refused("www.vinted.dk")
    asked, slept = [], []

    class C:
        def search(self, *a, **kw):
            asked.append(now[0])
            return []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds
        return False
    StatsCollector(StatsStore(tmp_path / "s.db"), settings=lambda: ({"www.vinted.dk"}, ["Nike"]),
                   client_for=lambda d: C(), sleep=sleep, clock=lambda: now[0]).run_round()
    assert slept[0] == 1801 and len(asked) == 2 and min(asked) >= 1_000_000 + 1800


def test_report_text():
    text = report_text({"Прогревы": {"found": 96, "sent": 96, "site_down": 1,
                                     "_by_site": {"www.vinted.it": {"site_down": 1}, "www.vinted.fr": {"found": 96, "sent": 96}},
                                     "_site_why": {"www.vinted.it": "Vinted ограничил запросы"}, "_now": "", "_sites": "2/2"}},
                       51, True, "24.12 10:00")
    assert "версия 51" in text and "• vinted.it: Vinted ограничил запросы" in text
    assert "• vinted.fr: найдено 96 · отправлено 0 · уже были 96" in text
    assert "Нажмите «Старт»" in report_text({}, 51, False, "x")


CHALLENGE = {"cf-mitigated": "challenge", "server": "cloudflare"}


def test_human_check_stops_every_site_for_a_day_at_the_first_answer(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(pause, "clock", lambda: now[0])
    s = FakeSession({"vinted": FakeResponse(403, headers=CHALLENGE)})
    with pytest.raises(VintedError) as e:
        client(s).search([1], [])
    first = len(s.calls)          # the 403, then the solver's tries and warm-ups
    assert first >= 1 and "вы человек" in e.value.reason
    now[0] += 24 * 3600 - 5
    for call in (lambda c: c.search([1], []), lambda c: c.brand_id("Nike"), lambda c: c.details(None)):
        with pytest.raises(VintedError):
            call(client(s, "www.vinted.it"))
    assert len(s.calls) == first                      # a paused site answers nothing at all
    assert pause.left("www.vinted.fr") == 0           # the pause is per site, the others keep working
    now[0] += 6
    with pytest.raises(VintedError):
        client(s, "www.vinted.it").search([1], [])
    assert len(s.calls) > first and pause.left("www.vinted.it") == 24 * 3600        # one request a day, not hundreds


def test_restart_does_not_shorten_the_day(tmp_path, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(pause, "clock", lambda: now[0])
    f = tmp_path / "pause.json"
    pause.remember_in(f)
    pause.challenged()
    pause.reset()
    now[0] += 3600
    pause.remember_in(f)
    assert pause.left("www.vinted.it") == 23 * 3600
    for broken in ("", "[]", '{"until": null}', '{"until": "x"}'):
        pause.reset()
        f.write_text(broken)
        pause.remember_in(f)
        assert pause.left("www.vinted.it") == 0
    f.write_text('{"until": 9e12}')
    pause.remember_in(f)
    assert pause.left("www.vinted.it") == 24 * 3600


def test_keys_disappear_from_an_old_log(tmp_path):
    from vinted_monitor.gui import clean_old_log
    f = tmp_path / "monitor.log"
    f.write_bytes("ошибка /bot123456789:".encode() + b"A" * 35 + b"/send AIza" + b"B" * 35 + b" end\n")
    size = f.stat().st_size
    assert clean_old_log(f) == 2 and clean_old_log(f) == 0
    text = f.read_text(encoding="utf-8")
    assert "123456789" not in text and "AIza" not in text and "ошибка /bot*" in text and text.endswith(" end\n")
    assert f.stat().st_size == size and clean_old_log(tmp_path / "none.log") == 0
