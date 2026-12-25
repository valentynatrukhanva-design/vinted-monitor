from vinted_monitor.brands import all_brands, canonical, norm, popular, suggest
from vinted_monitor.store import Store


def test_popular_list_is_big_and_unique():
    names = popular()
    assert len(names) >= 350
    assert len({norm(n) for n in names}) == len(names)


def test_typing_le_suggests_brands_starting_with_le():
    out = suggest("Le", all_brands())
    assert "Levi's" in out and "Lee" in out and "Lemaire" in out
    assert len(out) <= 8
    assert all(norm(b).startswith("le") or any(w.startswith("le") for w in b.casefold().split()) for b in out)


def test_full_name_any_spelling_finds_levis():
    for typed in ("Levis", "levis", "LEVI'S", "levi s", "Levi’s"):
        assert suggest(typed, all_brands())[0] == "Levi's", typed
        assert canonical(typed, all_brands()) == "Levi's"


def test_word_inside_name_and_accents():
    assert "Polo Ralph Lauren" in suggest("ralph", all_brands())
    assert "Fjällräven" in suggest("fjall", all_brands())
    assert canonical("arcteryx", all_brands()) == "Arc'teryx"


def test_unknown_brand_kept_as_typed():
    assert canonical("  My   Tiny Label ", all_brands()) == "My Tiny Label"


def test_brands_seen_on_vinted_are_added(tmp_path):
    st = Store(tmp_path / "s.db")
    st.add_brand("Zzz Studio")
    st.add_brand("zzz studio")
    st.add_brand("Nike")
    assert st.brands_seen() == ["Zzz Studio", "Nike"] or set(st.brands_seen()) == {"Zzz Studio", "Nike"}
    assert "Zzz Studio" in suggest("zz", all_brands(st.brands_seen()))
