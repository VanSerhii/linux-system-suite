import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import wizard as W  # noqa: E402


def test_scenarios_consistent():
    ids = [s["id"] for s in W.SCENARIOS]
    assert len(ids) == len(set(ids)) >= 8
    for s in W.SCENARIOS:
        assert s["steps"], s["id"]
        for t in s["steps"]:
            base, _ = W.split_target(t)
            assert base.startswith("tab_") or base in W.WIN_TARGETS, t
    assert W.split_target("tab_rec#disk") == ("tab_rec", "disk") and W.split_target("win:mount") == ("win:mount", "")
    assert W.label_key("win:img_clone") == "wz_t_img_clone" and W.label_key("tab_rec#disk") == "tab_rec"


def test_match():
    txt = {s["id"]: {"deleted": "я удалил файл фото", "slow": "тормозит медленно", "space": "нет места"}.get(s["id"], "x")
           for s in W.SCENARIOS}
    f = txt.get
    assert W.match("", f) == [s["id"] for s in W.SCENARIOS]
    assert W.match("удалил", f) == ["deleted"]
    assert W.match("ТОРМОЗИТ", f) == ["slow"]
    assert W.match("тормозить", f) == ["slow"]             # окончание не совпало - работает по основе слова
    assert W.match("ничего-такого", f) == []


def test_texts_everywhere():
    from app.translations import TEXTS
    for lang, t in TEXTS.items():
        assert not [k for k in W.all_keys() if k not in t], lang
    # настоящий поиск по русским текстам
    from app.translations import TEXTS as T
    f = lambda sid: " ".join(T["ru"][f"wz_{sid}_{p}"] for p in ("t", "d", "kw"))  # noqa: E731
    assert W.match("случайно удалил фото", f)[0] == "deleted"
    assert W.match("тормозит", f)[0] == "slow"
    assert W.match("нет места", f)[0] == "space"
    assert W.match("диск щёлкает", f)[0] == "diskfear"
    assert W.match("sdcard", f) == []


def test_warn_texts_for_risky():
    for sid in ("deleted", "diskfear", "lost"):
        assert W.get(sid)["warn"]
