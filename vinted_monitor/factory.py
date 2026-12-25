"""Build the monitor's parts from the app settings."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import requests

from . import http, solver
from .ai_writer import GeminiWriter
from .app import Deps
from .config import Config
from .currency import Rates
from .prompt import load_prompt, prompt_is_custom
from .proxy_pool import ProxyPool, read_file
from .settings import Settings
from .store import Store
from .telegram import Telegram
from .translate import DeepL
from .vinted_client import VintedClient


@dataclass
class Net:
    """One pool, one cookie folder, one solver: both groups go out from one computer."""
    pool: ProxyPool
    jar: Path
    solver: object | None

    @classmethod
    def of(cls, settings: Settings, data_dir: Path) -> "Net":
        return cls(pool=ProxyPool(read_file(Path(data_dir) / "proxies.txt"),
                                  path=Path(data_dir) / "proxies.json"),
                   jar=Path(data_dir) / "cookies",
                   solver=solver.solve)

    def clients(self, domains) -> dict[str, VintedClient]:
        return {d: VintedClient(d, http.make_session(), pool=self.pool, solver=self.solver, jar=self.jar)
                for d in domains}


def build(settings: Settings, data_dir: Path, photos: Path, net: Net | None = None) -> tuple[Config, Deps]:
    if not settings.bot_token or not settings.chat_id:
        raise ValueError("Не настроен бот или группа: откройте ⚙ Настройки.")
    cfg = settings.to_config(photos)
    net = net or Net.of(settings, data_dir)
    store = Store(Path(data_dir) / "state.db")
    deps = Deps(
        vinted=net.clients(cfg.domains),
        telegram=Telegram(settings.bot_token, settings.chat_id, store, requests.Session()),
        store=store,
        deepl=DeepL(settings.deepl_key, store, requests.Session()) if settings.deepl_key else None,
        session=requests.Session(),
        rates=Rates(requests.Session()),
        writer=(GeminiWriter(settings.gemini_key, requests.Session(), load_prompt(data_dir), mode=settings.gemini_mode,
                             memory=Path(data_dir) / "recent_texts.json")
                if settings.gemini_key else None),
    )
    if deps.writer is not None:
        deps.writer.prompt_custom = prompt_is_custom(data_dir)
    return cfg, deps


def build_all(settings: Settings, data_dir: Path, photos: Path) -> list[tuple[Config, Deps]]:
    """Each group that is switched on: «Прогревы» and/or «Основы»."""
    osn = settings.osnovy
    if not settings.progrev_enabled and not (osn.enabled and osn.chat_id):
        raise ValueError("Обе группы выключены — включите хотя бы одну в ⚙ Настройки.")
    if not settings.bot_token:
        raise ValueError("Не настроен бот: откройте ⚙ Настройки.")
    net = Net.of(settings, data_dir)                    # one pool for both groups
    shared_store = Store(Path(data_dir) / "state.db")       # DeepL monthly usage is counted here
    shared_deepl = DeepL(settings.deepl_key, shared_store, requests.Session()) if settings.deepl_key else None
    shared_rates = Rates(requests.Session())
    runs = [build(settings, data_dir, photos, net)] if settings.progrev_enabled else []
    if osn.enabled and osn.chat_id:
        first = runs[0][1] if runs else Deps(vinted={}, telegram=None, store=shared_store, deepl=shared_deepl,
                                             session=None, rates=shared_rates)
        cfg = osn.to_config(photos, settings.interval_seconds)
        store = Store(Path(data_dir) / "state_osnovy.db")   # own duplicate protection and brand topics
        deps = Deps(
            vinted=net.clients(cfg.domains),
            telegram=Telegram(settings.bot_token, osn.chat_id, store, requests.Session()),
            store=store,
            deepl=first.deepl,
            session=requests.Session(),
            rates=first.rates,
            writer=(GeminiWriter(settings.gemini_key, requests.Session(), load_prompt(data_dir, "osnovy"),
                                 mode=settings.gemini_mode, memory=Path(data_dir) / "recent_osnovy.json",
                                 style="osnovy")
                    if settings.gemini_key else None),
            group="Основы",
        )
        runs.append((cfg, deps))
    active = [(cfg, deps) for cfg, deps in runs if not cfg.paused]
    if runs and not active:
        raise ValueError("Все бренды выключены — включите хотя бы один бренд в ⚙ Настройки.")
    return active
