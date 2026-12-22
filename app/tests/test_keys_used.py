"""Ловит опечатки в ключах переводов там, где интерфейс нельзя запустить в тестах (GTK)."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.translations import TEXTS  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYS = set(TEXTS["ru"])


def _sources():
    for fn in sorted(os.listdir(APP)):
        if fn.endswith(".py") and fn not in ("translations.py",):
            yield fn, open(os.path.join(APP, fn), encoding="utf-8").read()


def test_all_literal_keys_exist():
    missing = []
    for fn, src in _sources():
        for m in re.finditer(r"\btr\(\s*\"([A-Za-z0-9_]+)\"\s*[,)]", src):
            if m.group(1) not in KEYS:
                missing.append((fn, m.group(1)))
        for m in re.finditer(r"\btr\(\s*'([A-Za-z0-9_]+)'\s*[,)]", src):
            if m.group(1) not in KEYS:
                missing.append((fn, m.group(1)))
    assert not missing, missing


def test_dynamic_keys_exist():
    ops = ["shrink", "grow", "create", "delete", "format", "label", "wipe", "hide", "show", "active"]
    assert all(f"q_{k}" in KEYS for k in ops)
    assert all(f"{k}_btn" in KEYS for k in ("hide", "show"))
    for key in ("op_resize", "op_split", "op_merge", "op_create", "op_delete", "op_format"):
        assert key in KEYS
    # op_xxx для режимов пробы
    assert "op_" + "resize" in KEYS and "op_" + "split" in KEYS


def test_pending_kinds_have_titles():
    from app.opqueue import Op  # noqa: F401
    import app.queueops as q
    src = open(q.__file__, encoding="utf-8").read()
    kinds = set(re.findall(r'p\.pending = [^\n]*?"([a-z]+)"', src)) | set(re.findall(r'"(?:shrink|grow|create)"', src))
    kinds = {k.strip('"') for k in kinds}
    assert all(f"q_{k}" in KEYS for k in kinds), kinds
