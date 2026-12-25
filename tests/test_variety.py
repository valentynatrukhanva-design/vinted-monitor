import json
import random

from test_ai_writer import GOOD, MODELS, lst, ok_reply, photo
from vinted_monitor.ai_writer import GeminiWriter
from fakes import FakeSession

COND = "It's in good pre-owned condition. There are normal signs of wash and wear, and no holes or stains."


def writer(s, tmp_path, seed=1):
    return GeminiWriter("KEY", s, "PROMPT", sleep=lambda x: None, clock=lambda: 0.0,
                        memory=tmp_path / "recent_texts.json", rng=random.Random(seed))


def sent_text(s, n):
    calls = [c for c in s.calls if ":generateContent" in c[1]]
    return calls[n][2]["json"]["contents"][0]["parts"][0]["text"]


def test_next_request_lists_recent_condition_paragraphs(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(GOOD)})
    w = writer(s, tmp_path)
    w.write(lst(), photo(tmp_path))
    w.write(lst(id=10), photo(tmp_path))
    first, second = sent_text(s, 0), sent_text(s, 1)
    assert "already used" not in first
    assert "already used" in second and COND in second
    assert "Forest green pullover hoodie" in second          # recent opening, so it starts differently


def test_memory_survives_restart_and_keeps_last_ten(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(GOOD)})
    for i in range(12):
        writer(s, tmp_path).write(lst(id=i), photo(tmp_path))
    data = json.loads((tmp_path / "recent_texts.json").read_text(encoding="utf-8"))
    assert len(data["conditions"]) == 10 and len(data["openings"]) == 10


def test_focus_hint_changes_between_cards(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(GOOD)})
    hints = set()
    for seed in range(8):
        w = writer(s, tmp_path, seed)
        w.write(lst(id=seed), photo(tmp_path))
        text = sent_text(s, -1)
        hints.add(text.split("open the specifics of paragraph 2 with ")[1].split(" if")[0])
    assert len(hints) >= 3
