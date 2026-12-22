# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Язык по умолчанию из локали системы. Нет такого языка в программе - английский."""
from __future__ import annotations

import os
from typing import Iterable, Mapping, Optional

FALLBACK = "en"


def detect(supported: Iterable[str], env: Optional[Mapping[str, str]] = None) -> str:
    """Код языка из LANGUAGE / LC_ALL / LC_MESSAGES / LANG (например 'de_DE.UTF-8' -> 'de').

    Первый поддерживаемый язык из списка побеждает; если ни одного нет - 'en'."""
    env = os.environ if env is None else env
    sup = set(supported)
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        val = (env.get(var) or "").strip()
        if not val:
            continue
        for part in val.split(":"):
            code = part.split(".")[0].split("@")[0].split("_")[0].split("-")[0].lower()
            if code in ("", "c", "posix"):
                continue
            if code in sup:
                return code
        if var != "LANGUAGE":
            return FALLBACK        # локаль задана, но такого языка нет
    return FALLBACK
