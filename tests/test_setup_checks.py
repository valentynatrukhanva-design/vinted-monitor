import pytest

from vinted_monitor.setup_checks import (
    SetupError, check_admin, check_deepl, check_token, find_groups,
)
from fakes import FakeResponse, FakeSession


def ok(result):
    return FakeResponse(200, {"ok": True, "result": result})


def test_check_token_returns_bot():
    s = FakeSession({"/getMe": ok({"id": 91, "username": "Cheker_shkaf", "is_bot": True})})
    assert check_token(s, " 91:AAA ") == (91, "Cheker_shkaf")
    assert s.calls[0][1] == "https://api.telegram.org/bot91:AAA/getMe"


@pytest.mark.parametrize("token", ["", "abc", "91 AAA"])
def test_check_token_rejects_malformed(token):
    with pytest.raises(SetupError, match="Токен"):
        check_token(FakeSession(), token)


def test_check_token_wrong_token():
    s = FakeSession({"/getMe": FakeResponse(401, {"ok": False, "description": "Unauthorized"})})
    with pytest.raises(SetupError, match="не подходит"):
        check_token(s, "91:AAA")


def test_find_groups_lists_unique_groups():
    upd = [
        {"message": {"chat": {"id": -1001234567890, "title": "Каталог", "type": "supergroup", "is_forum": True}}},
        {"message": {"chat": {"id": -1001234567890, "title": "Каталог", "type": "supergroup", "is_forum": True}}},
        {"my_chat_member": {"chat": {"id": -42, "title": "Old", "type": "group"}}},
        {"message": {"chat": {"id": 423716285, "type": "private"}}},
    ]
    groups = find_groups(FakeSession({"/getUpdates": ok(upd)}), "91:AAA")
    assert [(g.id, g.title, g.is_forum) for g in groups] == [
        ("-1001234567890", "Каталог", True), ("-42", "Old", False)]


def test_check_admin_ok():
    s = FakeSession({
        "/getChat": ok({"id": -100, "is_forum": True}),
        "/getChatMember": ok({"status": "administrator", "can_manage_topics": True}),
    })
    check_admin(s, "91:AAA", "-100", 91)


@pytest.mark.parametrize("chat,member,msg", [
    ({"is_forum": False}, {"status": "administrator", "can_manage_topics": True}, "Темы"),
    ({"is_forum": True}, {"status": "member"}, "администратор"),
    ({"is_forum": True}, {"status": "administrator", "can_manage_topics": False}, "Управление темами"),
])
def test_check_admin_problems(chat, member, msg):
    s = FakeSession({"/getChat": ok(chat), "/getChatMember": ok(member)})
    with pytest.raises(SetupError, match=msg):
        check_admin(s, "91:AAA", "-100", 91)


def test_check_deepl_returns_remaining():
    s = FakeSession({"/v2/usage": FakeResponse(200, {"character_count": 1000, "character_limit": 500000})})
    assert check_deepl(s, "key:fx") == 499000
    assert "api-free.deepl.com" in s.calls[0][1]


def test_check_deepl_bad_key():
    with pytest.raises(SetupError, match="DeepL"):
        check_deepl(FakeSession({"/v2/usage": FakeResponse(403)}), "key:fx")
