import hashlib

from test_ai_writer import MODELS, lst, ok_reply, photo
from vinted_monitor.ai_writer import GeminiWriter
from vinted_monitor.prompt import DEFAULT_PROMPT, OLD_DEFAULT_HASHES, load_prompt, prompt_is_custom
from fakes import FakeSession

CARD = """```
Women's Black Square-Neck Ruched Mini Dress, Size S

Sleek in classic black, this sleeveless mini dress features a subtle ribbed texture. Pair it with strappy heels for a night out or date night.

New without tags. It has never been worn. The seams are neat and intact throughout.

$5
```"""


def test_rule4_allows_varied_openers():
    assert "vary the wording" in DEFAULT_PROMPT
    assert "Very good pre-owned condition." in DEFAULT_PROMPT
    assert "strappy heels" in DEFAULT_PROMPT          # named as an example of what not to repeat


def test_old_untouched_prompt_file_is_upgraded(tmp_path, monkeypatch):
    old = "OLD DEFAULT PROMPT TEXT"
    monkeypatch.setattr("vinted_monitor.prompt.OLD_DEFAULT_HASHES",
                        OLD_DEFAULT_HASHES | {hashlib.sha256(old.encode()).hexdigest()})
    (tmp_path / "prompt.txt").write_text(old, encoding="utf-8")
    assert load_prompt(tmp_path) == DEFAULT_PROMPT.strip()
    assert not prompt_is_custom(tmp_path)


def test_users_own_prompt_is_kept(tmp_path):
    (tmp_path / "prompt.txt").write_text("My own rules", encoding="utf-8")
    assert load_prompt(tmp_path) == "My own rules"
    assert prompt_is_custom(tmp_path)


def test_recent_condition_openers_and_styling_sent(tmp_path):
    s = FakeSession({"/models": MODELS, ":generateContent": ok_reply(CARD)})
    w = GeminiWriter("KEY", s, "PROMPT", sleep=lambda x: None, clock=lambda: 0.0, memory=tmp_path / "r.json")
    w.write(lst(), photo(tmp_path))
    w.write(lst(id=11), photo(tmp_path))
    text = [c for c in s.calls if ":generateContent" in c[1]][1][2]["json"]["contents"][0]["parts"][0]["text"]
    assert "It's in very good condition." in text        # the «new» claim was scrubbed before remembering
    assert "Pair it with strappy heels for a night out or date night." in text


def test_custom_prompt_hint_in_system(tmp_path):
    from test_app import L, NOW, make
    from test_app_ai import AI, FakeWriter
    from vinted_monitor.app import run_once
    cfg, deps, vinted, tg = make(tmp_path, [L(1)])
    deps.writer = FakeWriter([AI])
    deps.writer.prompt_custom = True
    run_once(cfg, deps, NOW)
    assert sum("prompt.txt изменён" in w for w in tg.warnings) == 1
