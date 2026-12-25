"""Settings from config.yaml and secrets from .env."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Config:
    domains: list[str]
    brands: list[str] = field(default_factory=list)
    include_catalogs: list[str] = field(default_factory=list)
    exclude_catalogs: list[str] = field(default_factory=list)
    max_age_hours: int = 48
    interval_seconds: int = 300
    output_dir: Path = Path("output")
    price_min: float | None = None   # Vinted price in euro; None = no limit
    price_max: float | None = None
    pages: int = 1                   # result pages per search (newest first); more for a longer period
    style: str = "progrev"           # progrev («Прогревы») | osnovy («Основы»)
    group: str = "Прогревы"
    paused: bool = False             # every brand of the list is switched off: search nothing


def load_config(path: Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"Не найден файл настроек {path.name}: скопируйте config.example.yaml в config.yaml"
        )
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = Path(data.get("output_dir") or "output")
    if not out.is_absolute():
        out = path.resolve().parent / out
    return Config(
        domains=list(data.get("domains") or ["www.vinted.it"]),
        brands=[str(b) for b in (data.get("brands") or [])],
        include_catalogs=[str(c) for c in (data.get("include_catalogs") or [])],
        exclude_catalogs=[str(c) for c in (data.get("exclude_catalogs") or [])],
        max_age_hours=int(data.get("max_age_hours") or 48),
        interval_seconds=int(data.get("interval_seconds") or 300),
        output_dir=out,
    )


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    path = Path(path)
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env
