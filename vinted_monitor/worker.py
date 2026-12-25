"""Runs the monitor in a background thread and reports to the window through a queue.

Events: ("checking",) · ("checked", timestamp, posted_count) · ("posted", info_dict) ·
("error", text) · ("stopped",)
"""
from __future__ import annotations

import queue
import random
import threading
import time
from typing import Callable

from .app import run_once


class Worker:
    """Each «Старт» runs a fresh check thread with its own stop flag.

    «Стоп» never waits: the window is told «stopped» at once, a request already in
    flight finishes quietly in the background and can no longer post anything
    (should_stop is checked right before posting), and its events are dropped.
    """

    def __init__(self, build: Callable, run: Callable = run_once, min_interval: float = 30.0) -> None:
        self.build = build            # () -> (Config, Deps)
        self.run = run
        self.min_interval = min_interval
        self.events: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._stop.set()
        self._thread: threading.Thread | None = None
        self._gen = 0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    @property
    def alive(self) -> bool:
        """The check thread still exists (it may be finishing a request after «Стоп»)."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def stopping(self) -> bool:
        return False

    def start(self) -> None:
        if self.running:
            return
        self._gen += 1
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, args=(self._gen, self._stop), daemon=True,
                                        name=f"vinted-monitor-{self._gen}")
        self._thread.start()

    def request_stop(self) -> None:
        """Stop now; returns at once."""
        if not self._stop.is_set():
            self._stop.set()
            self.events.put(("stopped",))

    def stop(self) -> None:
        self.request_stop()
        self.join(5)

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _loop(self, gen: int, stop: threading.Event) -> None:
        def put(event) -> None:
            if gen == self._gen and not stop.is_set():   # a stopped check stays silent
                self.events.put(event)

        try:
            built = self.build()
            runs = built if isinstance(built, list) else [built]   # one (cfg, deps) per Telegram group
        except Exception as exc:
            put(("error", str(exc)))
            if gen == self._gen and not stop.is_set():
                stop.set()
                self.events.put(("stopped",))
            return
        for cfg, deps in runs:
            deps.on_posted = lambda info: put(("posted", info))
            deps.on_report = lambda r, g=getattr(deps, "group", ""): put(("report", g, r))
            deps.sleep = lambda seconds: stop.wait(seconds)
            deps.should_stop = stop.is_set
            # retry pauses inside the network clients end as soon as «Стоп» is pressed
            for client in (list(getattr(deps, "vinted", {}).values())
                           + [getattr(deps, "telegram", None), getattr(deps, "writer", None)]):
                if client is not None and hasattr(client, "sleep"):
                    client.sleep = deps.sleep
        interval = min(cfg.interval_seconds for cfg, _ in runs)
        while not stop.is_set():
            put(("checking",))
            total = 0
            for cfg, deps in runs:
                if stop.is_set():
                    break
                try:
                    total += self.run(cfg, deps, time.time())
                except Exception as exc:
                    put(("error", f"{getattr(deps, 'group', '')}: {exc}".lstrip(": ")))
                if getattr(deps, "on_report", None) is None and isinstance(getattr(deps, "report", None), dict):
                    put(("report", getattr(deps, "group", ""), dict(deps.report)))
            put(("checked", time.time(), total))
            stop.wait(max(self.min_interval, interval * random.uniform(0.8, 1.2)))
