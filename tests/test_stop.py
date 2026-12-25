import threading
import time

from vinted_monitor.app import run_once
from vinted_monitor.config import Config
from vinted_monitor.worker import Worker
from test_app import L, NOW, make


def test_run_once_stops_between_listings(tmp_path):
    items = [L(i, title=f"Item number {i} hoodie", price_eur=10.0 + i) for i in range(1, 6)]
    cfg, deps, vinted, tg = make(tmp_path, items)
    deps.should_stop = lambda: len(tg.posts) >= 2
    assert run_once(cfg, deps, NOW) == 2
    assert len(tg.posts) == 2


def test_nothing_posted_when_stop_pressed_before_sending(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    stop = {"now": False}
    real_save = deps.save_photos

    def save(*a, **kw):
        stop["now"] = True  # user presses Stop while photos download
        return real_save(*a, **kw)
    deps.save_photos = save
    deps.should_stop = lambda: stop["now"]
    assert run_once(cfg, deps, NOW) == 0 and tg.posts == []
    stop["now"] = False
    deps.save_photos = real_save
    assert run_once(cfg, deps, NOW) == 1  # not marked as sent: comes on the next start


class D:
    on_posted = None
    sleep = None
    should_stop = None
    vinted = {}
    telegram = None


def test_worker_stop_is_quick_and_does_not_block():
    started = threading.Event()

    def slow_run(cfg, deps, now):
        started.set()
        for _ in range(200):          # a long check that keeps asking whether to stop
            if deps.should_stop():
                return 0
            deps.sleep(0.05)
        return 0
    w = Worker(lambda: (Config(domains=["x"], interval_seconds=600), D()), run=slow_run)
    w.start()
    assert started.wait(2)
    t0 = time.time()
    w.request_stop()
    assert time.time() - t0 < 0.1          # the window is not frozen
    w.join(2)
    assert not w.running
