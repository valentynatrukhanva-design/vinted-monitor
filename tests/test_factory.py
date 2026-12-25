import pytest

from vinted_monitor.factory import build
from vinted_monitor.settings import Settings
from vinted_monitor.store import Store
from vinted_monitor.telegram import Telegram
from fakes import FakeResponse, FakeSession


def test_build_from_settings(tmp_path):
    s = Settings(bot_token="1:AAA", chat_id="-100", deepl_key="", brands=["Nike"],
                 categories=["Худи"], domains=["www.vinted.it", "www.vinted.ie"])
    cfg, deps = build(s, tmp_path, tmp_path / "photos")
    assert set(deps.vinted) == {"www.vinted.it", "www.vinted.ie"}
    assert deps.deepl is None and cfg.output_dir == tmp_path / "photos"
    assert (tmp_path / "state.db").exists()


def test_build_needs_bot(tmp_path):
    with pytest.raises(ValueError, match="бот"):
        build(Settings(), tmp_path, tmp_path)


def test_notice_goes_to_system_topic(tmp_path):
    s = FakeSession({"createForumTopic": FakeResponse(200, {"ok": True, "result": {"message_thread_id": 4}}),
                     "sendMessage": FakeResponse(200, {"ok": True, "result": {}})})
    Telegram("T", "-100", Store(tmp_path / "s.db"), s).notice("✅ Подключено")
    msg = [c for c in s.calls if c[1].endswith("sendMessage")][0][2]["data"]
    assert msg["text"] == "✅ Подключено" and msg["message_thread_id"] == 4


def test_count_sent_today(tmp_path):
    st = Store(tmp_path / "s.db")
    st.mark_sent(1)
    st.mark_sent(2)
    st.db.execute("UPDATE sent SET sent_at = '2020-01-01 10:00:00' WHERE listing_id = 2")
    assert st.count_sent_today() == 1


def test_build_with_gemini_creates_prompt_file(tmp_path):
    from vinted_monitor.prompt import DEFAULT_PROMPT
    s = Settings(bot_token="1:AAA", chat_id="-100", gemini_key="AIzaKEY")
    cfg, deps = build(s, tmp_path, tmp_path / "photos")
    assert deps.writer is not None and deps.writer.prompt == DEFAULT_PROMPT.strip()
    assert (tmp_path / "prompt.txt").read_text(encoding="utf-8").startswith("You are a listing writer")


def test_edited_prompt_is_used(tmp_path):
    (tmp_path / "prompt.txt").write_text("My own rules", encoding="utf-8")
    cfg, deps = build(Settings(bot_token="1:AAA", chat_id="-100", gemini_key="AIzaKEY"), tmp_path, tmp_path)
    assert deps.writer.prompt == "My own rules"


def test_check_gemini():
    from vinted_monitor.setup_checks import check_gemini
    models = FakeResponse(200, {"models": [{"name": "models/gemini-3.5-flash-lite",
                                            "supportedGenerationMethods": ["generateContent"]}]})
    assert check_gemini(FakeSession({"/models": models}), "AIzaSyTESTTESTTESTTESTTEST") == "gemini-3.5-flash-lite"
    bad = FakeResponse(400, {"error": {"message": "API key not valid"}})
    with pytest.raises(Exception, match="Ключ Gemini"):
        check_gemini(FakeSession({"/models": bad}), "AIzaSyTESTTESTTESTTESTTEST")
