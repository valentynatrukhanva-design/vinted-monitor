from vinted_monitor.categories import PRESETS, keywords_for
from vinted_monitor.settings import Settings, load_settings, save_settings


def test_defaults_not_configured(tmp_path):
    s = load_settings(tmp_path / "settings.json")
    assert s.setup_done is False
    assert s.domains == ["www.vinted.it"]
    assert s.brands == [] and s.categories == []


def test_roundtrip(tmp_path):
    p = tmp_path / "settings.json"
    s = Settings(bot_token="T", chat_id="-100", chat_title="Shop", deepl_key="k:fx",
                 brands=["Lululemon"], categories=["Худи"], domains=["www.vinted.it", "www.vinted.ie"],
                 setup_done=True)
    save_settings(s, p)
    assert load_settings(p) == s


def test_corrupt_file_gives_defaults(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{oops", encoding="utf-8")
    assert load_settings(p).setup_done is False


def test_to_config_maps_categories(tmp_path):
    s = Settings(brands=["Nike"], categories=["Худи", "Кроссовки"], interval_seconds=240)
    cfg = s.to_config(tmp_path / "out")
    assert cfg.brands == ["Nike"]
    assert "hoodie" in cfg.include_catalogs and "felpa" in cfg.include_catalogs
    assert "sneakers" in cfg.include_catalogs
    assert cfg.exclude_catalogs == []
    assert cfg.interval_seconds == 240 and cfg.output_dir == tmp_path / "out"


def test_no_categories_means_all():
    assert keywords_for([]) == []


def test_presets_have_english_and_italian():
    assert "Худи" in PRESETS and "Кроссовки" in PRESETS
    assert all(len(words) >= 2 for words in PRESETS.values())


def test_interval_becomes_5_minutes_once(tmp_path):
    path = tmp_path / "settings.json"
    assert load_settings(path).interval_seconds == 300                 # a new computer
    path.write_text('{"interval_seconds": 180, "brands": ["Nike"]}', encoding="utf-8")
    s = load_settings(path)
    assert s.interval_seconds == 300 and s.brands == ["Nike"]          # saved by an older version
    s.interval_seconds = 180                                           # 3 minutes chosen on purpose afterwards
    save_settings(s, path)
    assert load_settings(path).interval_seconds == 180
    path.write_text('{"interval_seconds": 900}', encoding="utf-8")
    assert load_settings(path).interval_seconds == 900
