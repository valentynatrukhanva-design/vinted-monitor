from test_ai_writer import GOOD, lst, ok_reply, photo
from vinted_monitor.ai_writer import GeminiWriter, filter_mode
from vinted_monitor.settings import Settings
from fakes import FakeResponse, FakeSession

MODELS = FakeResponse(200, {"models": [
    {"name": "models/gemini-4-hydrogen", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]})


def test_filter_modes():
    names = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert filter_mode(names, "auto") == names
    assert filter_mode(names, "main") == ["gemini-4-hydrogen", "gemini-3.8-flash"]
    assert filter_mode(names, "lite") == ["gemini-3.5-flash-lite"]


def writer(s, mode):
    return GeminiWriter("KEY", s, "PROMPT", sleep=lambda x: None, clock=lambda: 0.0, mode=mode)


def test_lite_mode_uses_only_lite(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(GOOD)})
    card = writer(s, "lite").write(lst(), photo(tmp_path))
    used = [c[1] for c in s.calls if ":generateContent" in c[1]]
    assert used == ["https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"]
    assert card.footer.endswith("· gemini-3.5-flash-lite")


def test_main_mode_never_falls_back_to_lite(tmp_path):
    day = FakeResponse(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "PerDay"}})
    s = FakeSession({"/models": MODELS, ":generateContent": day})
    w = writer(s, "main")
    assert w.write(lst(), photo(tmp_path)) is None and w.quota_used_up()
    assert not any("lite" in c[1] for c in s.calls if ":generateContent" in c[1])


def test_settings_default_auto():
    assert Settings().gemini_mode == "auto"


def test_template_card_marked(tmp_path):
    from test_app import L, NOW, make
    from vinted_monitor.app import run_once
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    run_once(cfg, deps, NOW)
    assert tg.posts[0][1].footer.endswith("· шаблон")
