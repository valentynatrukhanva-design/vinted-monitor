import threading
import time

from vinted_monitor.config import Config
from vinted_monitor.http import get_with_retry
from vinted_monitor.photos import save_photos
from vinted_monitor.worker import Worker
from fakes import FakeResponse, FakeSession


class D:
    on_posted = None
    sleep = None
    should_stop = None
    vinted = {}
    telegram = None


def drain(w):
    out = []
    while not w.events.empty():
        out.append(w.events.get())
    return out


def test_stop_is_instant_even_during_a_stuck_request():
    entered = threading.Event()

    def stuck_run(cfg, deps, now):   # a network call that ignores «Стоп» for a while
        entered.set()
        time.sleep(1.0)
        return 0
    w = Worker(lambda: (Config(domains=["x"], interval_seconds=600), D()), run=stuck_run)
    w.start()
    assert entered.wait(2)
    t0 = time.time()
    w.request_stop()
    assert not w.running and time.time() - t0 < 0.05      # the window shows «Остановлено» at once


def test_start_again_right_after_stop_and_old_check_is_silent():
    calls = []

    def run(cfg, deps, now):
        calls.append(deps)
        time.sleep(0.3)
        return 0
    w = Worker(lambda: (Config(domains=["x"], interval_seconds=600), D()), run=run)
    w.start()
    time.sleep(0.05)
    w.request_stop()
    drain(w)
    w.start()                       # works immediately, no waiting for the old check
    assert w.running
    time.sleep(0.6)
    events = drain(w)
    assert ("stopped",) not in events     # the old check's «stopped» must not switch the window off
    assert any(e[0] == "checked" for e in events)
    assert len(calls) == 2
    w.stop()


def test_retries_end_when_stop_pressed():
    stop = threading.Event()
    stop.set()
    s = FakeSession({"x": FakeResponse(503)})
    get_with_retry(s, "https://x", tries=4, sleep=stop.wait)
    assert len(s.calls) == 1


def test_photo_download_ends_when_stop_pressed(tmp_path):
    stop = threading.Event()
    stop.set()
    s = FakeSession({"i": FakeResponse(200, content=b"x")})
    assert save_photos([f"https://i/{n}.jpg" for n in range(10)], tmp_path, s, sleep=stop.wait) == []
    assert s.calls == []
