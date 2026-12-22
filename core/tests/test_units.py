from core import units
from core.disk_model import human

GB = 1024 ** 3


def test_units_follow_language():
    for lang, gb, mb in (("ru", "ГБ", "МБ"), ("uk", "ГБ", "МБ"), ("en", "GB", "MB"), ("de", "GB", "MB"),
                         ("fr", "Go", "Mo"), ("es", "GB", "MB"), ("pl", "GB", "MB"), ("pt", "GB", "MB"),
                         ("it", "GB", "MB"), ("tr", "GB", "MB")):
        units.set_lang(lang)
        assert human(954 * GB).endswith(" " + gb), lang
        assert human(485 * 1024 ** 2).endswith(" " + mb), lang
    units.set_lang("ru")


def test_label_for_dropdowns():
    units.set_lang("en")
    assert [units.label(x) for x in (128, 1024, 4096, 1024 * 1024)] == ["128 KB", "1 MB", "4 MB", "1 GB"]
    units.set_lang("ru")
    assert units.label(1024) == "1 МБ"
