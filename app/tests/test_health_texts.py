import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.translations import TEXTS  # noqa: E402

VARIANTS = {"disk": ("ok", "warn", "bad"), "mem": ("ok", "warn", "bad"), "junk": ("ok", "info", "warn"),
            "kernels": ("ok", "warn"), "auto": ("ok", "info", "warn"), "reboot": ("ok", "warn"), "smart": ("info",)}


def test_every_health_item_has_texts_in_all_languages():
    for lang, t in TEXTS.items():
        assert "tab_health" in t, lang
        for key, vs in VARIANTS.items():
            assert f"hl_t_{key}" in t, (lang, key)
            for v in vs:
                assert f"hl_{key}_{v}" in t, (lang, key, v)
