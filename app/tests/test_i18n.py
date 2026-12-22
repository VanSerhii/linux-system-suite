import os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.translations import TEXTS
from app import i18n


def test_same_keys():
    ru = set(TEXTS["ru"])
    for code, d in TEXTS.items():
        assert set(d) == ru, (code, ru ^ set(d))


def test_placeholders_match():
    for key, ru in TEXTS["ru"].items():
        ph = set(re.findall(r"\{(\w+)\}", ru))
        for code in TEXTS:
            assert set(re.findall(r"\{(\w+)\}", TEXTS[code][key])) == ph, (code, key)


def test_no_empty():
    for code, d in TEXTS.items():
        assert all(v.strip() for v in d.values()), code


def test_tr_fallback_and_format():
    i18n.set_lang("en")
    assert i18n.tr("job_done", t="X") == "Done: X"
    assert i18n.tr("no_such_key") == "no_such_key"
    i18n.set_lang("zz")
    assert i18n.get_lang() == "ru"


def test_every_language_has_texts_and_schedule_messages():
    from core import schedule as S
    from app.translations import LANG_NAMES, TEXTS
    for code in LANG_NAMES:
        assert code in TEXTS, code
        assert code in S.MSG, code
        for k in ("ok", "fail", "noid"):
            assert len(S.MSG[code][k]) == 2
    S.MSG["de"]["ok"][1].format(n="x", f=1, s="1 MB")
    S.MSG["fr"]["fail"][1].format(n="x", e="y")


def test_schedule_size_units_by_language():
    from core import schedule as S
    assert S._size(5 * 1024 * 1024, "fr") == "5.0 Mo"
    assert S._size(5 * 1024 * 1024, "de") == "5.0 MB"
    assert S._size(5 * 1024 * 1024) == "5.0 МБ"


def test_confirmation_words_are_stable_when_uppercased():
    from app.translations import TEXTS
    for code, d in TEXTS.items():
        w = d["rb_word"]
        assert w == w.upper() and w == w.strip(), code


def test_default_language_from_locale():
    from core import lang as L
    sup = ["ru", "uk", "en", "de", "pl"]
    assert L.detect(sup, {"LANG": "de_DE.UTF-8"}) == "de"
    assert L.detect(sup, {"LANG": "ru_RU.UTF-8"}) == "ru"
    assert L.detect(sup, {"LANG": "ja_JP.UTF-8"}) == "en"       # нет в списке -> английский
    assert L.detect(sup, {"LANG": "C.UTF-8"}) == "en"
    assert L.detect(sup, {}) == "en"
    assert L.detect(sup, {"LC_ALL": "pl_PL.UTF-8", "LANG": "ru_RU.UTF-8"}) == "pl"
    assert L.detect(sup, {"LANGUAGE": "ja:de", "LANG": "ja_JP.UTF-8"}) == "de"
    assert L.detect(sup, {"LANG": "pt_BR.UTF-8"}) == "en"


def test_app_starts_in_detected_language():
    from app import i18n
    assert i18n.get_lang() in i18n.LANG_NAMES
