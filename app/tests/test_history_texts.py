import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from app.translations import TEXTS  # noqa: E402

APP = os.path.join(os.path.dirname(__file__), "..")


def test_history_and_notify_keys_everywhere():
    keys = {"tab_history", "notify_done", "notify_failed", "hs_status"}
    src = open(os.path.join(APP, "history_tab.py"), encoding="utf-8").read()
    keys |= set(re.findall(r'tr\("(hs_[a-z_]+)"', src))
    for lang, t in TEXTS.items():
        assert not [k for k in keys if k not in t], lang
