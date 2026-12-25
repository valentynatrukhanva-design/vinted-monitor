"""App settings (settings.json in the user's app-data folder)."""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .categories import keywords_for
from .config import Config

APP_NAME = "VintedMonitor"


def app_dir() -> Path:
    base = os.environ.get("APPDATA")
    path = Path(base) / APP_NAME if base else Path.home() / ".vinted_monitor"
    path.mkdir(parents=True, exist_ok=True)
    return path


def photos_dir() -> Path:
    path = Path.home() / "Documents" / "Vinted Monitor"
    path.mkdir(parents=True, exist_ok=True)
    return path


def active_brands(brands: list[str], off: list[str]) -> list[str]:
    off_set = set(off)
    return [b for b in brands if b not in off_set]


def pages_for(hours: int) -> int:
    """How many result pages (newest first) to read so that the period is covered."""
    return max(1, min(10, math.ceil(hours / 24)))


@dataclass
class Osnovy:
    """The second Telegram group «Основы»: own group, filters, period and prompt."""
    enabled: bool = False
    chat_id: str = ""
    chat_title: str = ""
    brands: list[str] = field(default_factory=list)
    brands_off: list[str] = field(default_factory=list)   # in the list but switched off
    categories: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=lambda: ["www.vinted.it"])
    price_min: float | None = None
    price_max: float | None = None
    max_age_hours: int = 48

    def to_config(self, output_dir: Path, interval_seconds: int) -> Config:
        active = active_brands(self.brands, self.brands_off)
        return Config(
            domains=list(self.domains) or ["www.vinted.it"], brands=active,
            paused=bool(self.brands) and not active,
            include_catalogs=keywords_for(self.categories), exclude_catalogs=[],
            max_age_hours=self.max_age_hours, interval_seconds=interval_seconds,
            output_dir=Path(output_dir) / "Основы", price_min=self.price_min, price_max=self.price_max,
            pages=pages_for(self.max_age_hours), style="osnovy", group="Основы",
        )


@dataclass
class Settings:
    bot_token: str = ""
    bot_name: str = ""
    chat_id: str = ""
    chat_title: str = ""
    deepl_key: str = ""
    gemini_key: str = ""
    gemini_mode: str = "auto"      # auto | main | lite
    brands: list[str] = field(default_factory=list)
    brands_off: list[str] = field(default_factory=list)   # in the list but switched off
    categories: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=lambda: ["www.vinted.it"])
    interval_seconds: int = 300
    version: int = 2               # 2: the check interval went from 3 to 5 minutes
    price_min: float | None = None
    price_max: float | None = None
    max_age_hours: int = 48
    autostart: bool = False
    setup_done: bool = False
    progrev_enabled: bool = True   # «Публиковать в «Прогревы»»
    stats_auto: bool = True        # brand statistics collected in the background (no «Старт» needed)
    osnovy: Osnovy = field(default_factory=Osnovy)

    def to_config(self, output_dir: Path) -> Config:
        active = active_brands(self.brands, self.brands_off)
        return Config(
            domains=list(self.domains) or ["www.vinted.it"],
            brands=active,
            paused=bool(self.brands) and not active,
            include_catalogs=keywords_for(self.categories),
            exclude_catalogs=[],
            max_age_hours=self.max_age_hours,
            interval_seconds=self.interval_seconds,
            output_dir=output_dir,
            price_min=self.price_min,
            price_max=self.price_max,
        )


def load_settings(path: Path) -> Settings:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    known = {f.name for f in fields(Settings)}
    values = {k: v for k, v in data.items() if k in known}
    osn = values.get("osnovy")
    osn_known = {f.name for f in fields(Osnovy)}
    values["osnovy"] = Osnovy(**{k: v for k, v in osn.items() if k in osn_known}) if isinstance(osn, dict) else Osnovy()
    if values.get("version", 1) < 2:
        values["version"] = 2
        if values.get("interval_seconds") == 180:      # the old default; 3 minutes chosen later on stays
            values["interval_seconds"] = 300
    return Settings(**values)


def save_settings(settings: Settings, path: Path) -> None:
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
