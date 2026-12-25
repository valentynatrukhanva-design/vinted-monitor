from vinted_monitor.ai_writer import WriterError
from vinted_monitor.card import finish_card
from vinted_monitor.store import Store
from test_app import L, NOW, make


class FakeWriter:
    def __init__(self, results, used_up=False):
        self.results, self.used_up, self.calls = list(results), used_up, []

    def write(self, l, photos):
        self.calls.append((l.id, list(photos)))
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r if r is None else finish_card(l, r[0], r[1])

    def quota_used_up(self):
        return self.used_up


AI = ("Women's Pink Fleece Hoodie, Size S", "Soft pink fleece hoodie with a kangaroo pocket.\n\nIt's in very good condition. No holes.")


def test_ai_card_posted_with_photos(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.writer = FakeWriter([AI])
    assert run(cfg, deps) == 1
    card = tg.posts[0][1]
    assert card.title == AI[0] and card.price == "$27"
    assert len(deps.writer.calls[0][1]) == 2           # the AI sees the downloaded photos


def test_quota_used_up_falls_back_to_template_and_warns_once(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1), L(2, title="Grey joggers women", price_eur=18.0)])
    deps.writer = FakeWriter([None], used_up=True)
    assert run(cfg, deps) == 2
    assert sum("лимит Gemini" in w for w in tg.warnings) == 1


def test_hiccup_retried_then_template_after_three(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.writer = FakeWriter([None])
    assert run(cfg, deps) == 0 and run(cfg, deps) == 0      # retried, not marked as sent
    assert run(cfg, deps) == 1                               # third failure → template card
    assert len(tg.posts) == 1 and run(cfg, deps) == 0


def test_hiccup_then_success(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.writer = FakeWriter([None, AI])
    assert run(cfg, deps) == 0 and run(cfg, deps) == 1
    assert tg.posts[0][1].title == AI[0]


def test_bad_key_warns_and_uses_template(tmp_path):
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.writer = FakeWriter([WriterError("Ключ Gemini не подходит.")])
    assert run(cfg, deps) == 1
    assert any("Ключ Gemini" in w for w in tg.warnings)


def run(cfg, deps):
    from vinted_monitor.app import run_once
    return run_once(cfg, deps, NOW)
