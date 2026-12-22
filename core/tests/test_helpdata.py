import os

from core import helpdata as H
from core import wizard as W

IMG_DIR = os.path.join(os.path.dirname(H.HERE), "..", "app", "help", "img")
TABS = {"tab_health", "tab_wizard", "tab_backup", "tab_history", "tab_disk", "tab_large", "tab_dups",
        "tab_diskmgr", "tab_rec", "tab_clean", "tab_uninst", "tab_kern", "tab_auto", "tab_ram", "tab_help"}


def test_parse_basic():
    t = H.parse("@@ G\n== a | Title | Sum\nHello\n- x\n- y\n1. one\nTIP: t\nGO: tab_ram | Go\n")
    assert t[0]["id"] == "a" and t[0]["group"] == "G" and t[0]["summary"] == "Sum"
    kinds = [b[0] for b in t[0]["blocks"]]
    assert kinds == ["p", "ul", "ol", "tip", "go"]


def test_languages_have_same_structure():
    ru, en = H.load("ru"), H.load("en")
    assert len(ru) == len(en) >= 20
    assert H.signature(ru) == H.signature(en)


def test_all_languages_have_help():
    langs = H.available()
    assert set(langs) == {"ru", "en", "uk", "de", "es", "fr", "pl", "pt", "it", "tr"}
    base = H.signature(H.load("ru"))
    for lang in langs:
        assert H.signature(H.load(lang)) == base, lang


def test_rollback_word_matches_ui():
    import re
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(H.HERE), ".."))
    from app.translations import TEXTS
    for lang in H.available():
        word = TEXTS[lang]["rb_word"]
        q = next(t for t in H.load(lang) if t["id"] == "queue")
        text = H.plain_text(q)
        assert re.search(r"\b" + re.escape(word) + r"\b", text), (lang, word)


def test_every_topic_complete_and_images_exist():
    for lang in H.available():
        for t in H.load(lang):
            assert t["title"] and t["summary"] and t["blocks"], (lang, t["id"])
            assert t["group"], (lang, t["id"])
            for b in t["blocks"]:
                if b[0] == "img":
                    assert os.path.exists(os.path.join(IMG_DIR, b[1] + ".png")), (lang, b[1])


def test_go_targets_valid():
    for lang in H.available():
        for t in H.load(lang):
            for b in t["blocks"]:
                if b[0] != "go":
                    continue
                base, mode = W.split_target(b[1])
                assert base in TABS or base in W.WIN_TARGETS, (lang, t["id"], b[1])
                if mode:
                    assert base == "tab_rec" and mode in ("disk", "trash")


def test_search_finds_things():
    en = H.load("en")
    assert any(t["id"] == "trash" for t in H.search(en, "trash"))
    ru = H.load("ru")
    assert H.search(ru, "резервн")
    assert len(H.search(ru, "")) == len(ru)
    assert H.search(ru, "zzzqqq") == []


def test_image_size_png():
    sz = H.image_size(os.path.join(IMG_DIR, "overview.png"))
    assert sz["w"] == 1280 and sz["h"] > 300


def test_legend_numbers_are_sequential():
    for t in H.load("ru"):
        for b in t["blocks"]:
            if b[0] == "leg":
                assert [n for n, _ in b[1]] == [str(i) for i in range(1, len(b[1]) + 1)], t["id"]


def test_topic_for_every_tab_and_section():
    ids = {t["id"] for t in H.load("en")}
    for tab, tid in H.TAB_TOPICS.items():
        assert tid in ids, tab
        assert H.topic_for(tab) == tid
    for (tab, sec), tid in H.SECTION_TOPICS.items():
        assert tid in ids and H.topic_for(tab, sec) == tid
    assert H.topic_for("tab_space", "analyze") == "space"
    assert H.topic_for("tab_uninst", "kernels") == "kernels"
    assert H.topic_for("unknown") == "start"
