from core import settings_logic as S


def test_saved_choice():
    assert S.saved_choice({"lang": "de"}, "lang", ["ru", "de"]) == "de"
    assert S.saved_choice({"lang": "xx"}, "lang", ["ru", "de"]) == ""
    assert S.saved_choice({}, "tab", ["tab_health"]) == ""
    assert S.saved_choice({"tab": 5}, "tab", ["tab_health"]) == ""
    assert S.saved_choice({"tab": "tab_health"}, "tab", ("tab_health", "tab_ram")) == "tab_health"
