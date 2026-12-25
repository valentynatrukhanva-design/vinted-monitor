from pathlib import Path

import pytest

from vinted_monitor.config import load_config, load_env

ROOT = Path(__file__).resolve().parents[1]


def test_example_config_loads():
    cfg = load_config(ROOT / "config.example.yaml")
    assert cfg.domains == ["www.vinted.it"]
    assert "Vineyard Vines" in cfg.brands
    assert cfg.max_age_hours == 48
    assert cfg.interval_seconds == 300
    assert cfg.output_dir == ROOT / "output"


def test_missing_config_is_readable(tmp_path):
    with pytest.raises(FileNotFoundError, match="config.yaml"):
        load_config(tmp_path / "config.yaml")


def test_empty_brands_means_all(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("domains: [www.vinted.it]\nbrands: []\n", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.brands == []
    assert cfg.include_catalogs == [] and cfg.exclude_catalogs == []


def test_load_env(tmp_path):
    p = tmp_path / ".env"
    p.write_text("# c\nA=1\nB = two words \n\n", encoding="utf-8")
    assert load_env(p) == {"A": "1", "B": "two words"}
