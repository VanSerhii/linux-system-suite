# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
from __future__ import annotations

from core import lang as _lang_detect
from core import units as _units

from .translations import LANG_NAMES, TEXTS

DEFAULT = "ru"          # запасной язык для отсутствующих ключей
_cur = _lang_detect.detect(TEXTS)   # язык интерфейса: по локали системы, иначе английский
_units.set_lang(_cur)


def set_lang(code: str) -> None:
    global _cur
    _cur = code if code in TEXTS else DEFAULT
    _units.set_lang(_cur)


def get_lang() -> str:
    return _cur


def tr(key: str, **kw) -> str:
    """Текст на текущем языке; нет ключа - русский, потом сам ключ."""
    s = TEXTS.get(_cur, {}).get(key) or TEXTS[DEFAULT].get(key) or key
    return s.format(**kw) if kw else s


__all__ = ["tr", "set_lang", "get_lang", "LANG_NAMES"]
