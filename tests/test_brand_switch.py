import pytest

from vinted_monitor.factory import build_all
from vinted_monitor.settings import Osnovy, Settings, load_settings, save_settings


def test_disabled_brands_not_searched(tmp_path):
    s = Settings(brands=["Lululemon", "Levi's", "Arc'teryx"], brands_off=["Levi's"])
    assert s.to_config(tmp_path).brands == ["Lululemon", "Arc'teryx"]
    o = Osnovy(brands=["Patagonia", "Nike"], brands_off=["Nike"])
    assert o.to_config(tmp_path, 180).brands == ["Patagonia"]


def test_roundtrip(tmp_path):
    s = Settings(brands=["A", "B"], brands_off=["B"], osnovy=Osnovy(brands=["C"], brands_off=["C"]))
    save_settings(s, tmp_path / "s.json")
    assert load_settings(tmp_path / "s.json") == s


def test_all_brands_off_is_not_all_brands(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", brands=["A"], brands_off=["A"],
                 osnovy=Osnovy(enabled=True, chat_id="-2", brands=["B"]))
    assert [cfg.group for cfg, _ in build_all(s, tmp_path, tmp_path)] == ["Основы"]   # «Прогревы» paused


def test_every_group_paused_is_an_error(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", brands=["A"], brands_off=["A"])
    with pytest.raises(ValueError, match="бренды"):
        build_all(s, tmp_path, tmp_path)


def test_empty_list_still_means_all_brands(tmp_path):
    s = Settings(bot_token="1:A", chat_id="-1", brands=[])
    cfg, _ = build_all(s, tmp_path, tmp_path)[0]
    assert cfg.brands == []
