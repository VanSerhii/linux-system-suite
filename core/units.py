# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Единицы размера на языке интерфейса (КБ/МБ/ГБ, KB/MB/GB, Ko/Mo/Go...). Без GTK; язык задаёт app.i18n.set_lang."""
from __future__ import annotations

from typing import Tuple

CYR = ("Б", "КБ", "МБ", "ГБ", "ТБ")
LAT = ("B", "KB", "MB", "GB", "TB")
NAMES = {"ru": CYR, "uk": CYR, "fr": ("o", "Ko", "Mo", "Go", "To")}

_cur = "en"


def set_lang(code: str) -> None:
    global _cur
    _cur = code or "en"


def names(lang: str = "") -> Tuple[str, ...]:
    return NAMES.get(lang or _cur, LAT)


def human(n: float, lang: str = "") -> str:
    """Размер для интерфейса (двоичные единицы): «954 ГБ» по-русски, «954 GB» по-английски."""
    u = names(lang)
    for i in (4, 3, 2, 1):
        div = 1024 ** i
        if n >= div:
            v = n / div
            return f"{v:.0f} {u[i]}" if v >= 100 else f"{v:.1f} {u[i]}" if v >= 10 else f"{v:.2f} {u[i]}"
    return f"{int(n)} {u[0]}"


def label(kb: int, lang: str = "") -> str:
    """Подпись размера, заданного в килобайтах: 128 -> «128 КБ», 1024 -> «1 МБ», 1048576 -> «1 ГБ»."""
    u = names(lang)
    if kb < 1024:
        return f"{kb} {u[1]}"
    if kb < 1024 * 1024:
        return f"{kb // 1024} {u[2]}"
    return f"{kb // (1024 * 1024)} {u[3]}"
