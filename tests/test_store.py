from vinted_monitor.store import Store


def test_sent_persists(tmp_path):
    db = tmp_path / "state.db"
    s = Store(db)
    assert not s.is_sent(5)
    s.mark_sent(5)
    s.mark_sent(5)
    assert Store(db).is_sent(5)


def test_topics_persist(tmp_path):
    db = tmp_path / "state.db"
    Store(db).set_topic("vineyard vines", 42)
    s = Store(db)
    assert s.topic_id("vineyard vines") == 42
    assert s.topic_id("nike") is None


def test_deepl_usage(tmp_path):
    s = Store(tmp_path / "state.db")
    s.add_deepl_chars("2026-11", 100)
    s.add_deepl_chars("2026-11", 50)
    assert s.deepl_chars("2026-11") == 150
    assert s.deepl_chars("2026-12") == 0


def test_flags(tmp_path):
    s = Store(tmp_path / "state.db")
    assert s.flag("warned:2026-11") is False
    s.set_flag("warned:2026-11")
    assert s.flag("warned:2026-11") is True


def test_forget_topic(tmp_path):
    s = Store(tmp_path / "state.db")
    s.set_topic("nike", 3)
    s.forget_topic("nike")
    assert s.topic_id("nike") is None
