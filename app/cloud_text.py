# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Тексты прогресса облачных операций (без GTK, проверяются тестами)."""
from __future__ import annotations

from .i18n import tr


def parse_info(line: str):
    """Строка «INFO файлов всего секунд байт/с» от CLI -> словарь или None."""
    p = line.split()
    if len(p) != 5 or p[0] != "INFO":
        return None
    try:
        return {"files": int(p[1]), "files_total": int(p[2]), "eta": int(p[3]), "speed": int(p[4])}
    except ValueError:
        return None


def fmt_eta(sec: int) -> str:
    if sec < 90:
        return tr("cld_t_s", n=max(1, sec))
    if sec < 3600:
        return tr("cld_t_m", n=round(sec / 60))
    return tr("cld_t_h", h=sec // 3600, m=sec % 3600 // 60)


def progress_text(pct: int, d=None, files: bool = True) -> str:
    """Текст в полосе прогресса: проценты, сколько файлов осталось, время до конца, скорость."""
    from core.disk_model import human
    parts = [f"{pct}%"]
    if d:
        if files and d["files_total"] > 1:
            parts.append(tr("cld_p_files", a=max(0, d["files_total"] - d["files"]), b=d["files_total"]))
        if d["eta"] >= 0 and pct < 100:
            parts.append(tr("cld_p_left", t=fmt_eta(d["eta"])))
        if d["speed"] > 0:
            parts.append(tr("cld_p_speed", s=human(d["speed"])))
    return " · ".join(parts)
