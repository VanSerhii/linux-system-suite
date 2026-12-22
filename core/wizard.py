# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Мастер «Что случилось?»: простыми словами про проблему -> что делать и куда нажать. Без GTK, тексты - ключи переводов."""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

# target: "tab_xxx" - вкладка; "tab_rec#disk" - вкладка и режим; "win:surface" и т.п. - отдельное окно
WIN_TARGETS = ("win:surface", "win:img_create", "win:img_restore", "win:img_clone", "win:mount")

SCENARIOS: List[Dict] = [
    {"id": "space", "icon": "drive-harddisk-symbolic",
     "steps": ["tab_space", "tab_clean", "tab_uninst", "tab_dups"]},
    {"id": "deleted", "icon": "user-trash-symbolic", "warn": True,
     "steps": ["tab_rec#trash", "tab_rec#disk", "tab_backup"]},
    {"id": "slow", "icon": "speedometer-symbolic",
     "steps": ["tab_health", "tab_ram", "tab_auto", "tab_clean"]},
    {"id": "diskfear", "icon": "dialog-warning-symbolic", "warn": True,
     "steps": ["tab_health", "tab_backup", "win:surface", "win:img_clone"]},
    {"id": "protect", "icon": "security-high-symbolic",
     "steps": ["tab_backup", "win:img_create", "tab_history"]},
    {"id": "newdisk", "icon": "media-removable-symbolic",
     "steps": ["tab_diskmgr", "win:img_clone", "win:img_restore"]},
    {"id": "lost", "icon": "edit-find-symbolic", "warn": True,
     "steps": ["tab_diskmgr", "tab_rec#disk", "win:surface"]},
    {"id": "system", "icon": "system-run-symbolic",
     "steps": ["tab_kern", "tab_history", "win:img_restore"]},
    {"id": "image", "icon": "media-optical-symbolic",
     "steps": ["win:mount", "tab_rec#disk"]},
    {"id": "check", "icon": "emblem-ok-symbolic",
     "steps": ["tab_health", "tab_history"]},
]

_BY_ID = {s["id"]: s for s in SCENARIOS}


def get(sid: str) -> Optional[Dict]:
    return _BY_ID.get(sid)


def split_target(target: str):
    """'tab_rec#disk' -> ('tab_rec', 'disk'); 'win:surface' -> ('win:surface', '')."""
    base, _, mode = target.partition("#")
    return base, mode


def label_key(target: str) -> str:
    """Ключ перевода названия места, куда ведёт шаг."""
    base, _ = split_target(target)
    if base.startswith("win:"):
        return "wz_t_" + base[4:]
    return base


def step_key(sid: str, i: int) -> str:
    return f"wz_{sid}_s{i + 1}"


def all_keys() -> List[str]:
    """Все ключи переводов, которые нужны мастеру (для теста полноты текстов)."""
    keys = ["tab_wizard", "wz_title", "wz_sub", "wz_search", "wz_none", "wz_back", "wz_open", "wz_warn_t", "wz_steps",
            "wz_status"]
    for s in SCENARIOS:
        sid = s["id"]
        keys += [f"wz_{sid}_t", f"wz_{sid}_d", f"wz_{sid}_kw"]
        if s.get("warn"):
            keys.append(f"wz_{sid}_w")
        for i, tgt in enumerate(s["steps"]):
            keys += [step_key(sid, i), label_key(tgt)]
    return sorted(set(keys))


def match(query: str, text_of: Callable[[str], str]) -> List[str]:
    """Сценарии, подходящие под запрос, лучшие первыми. text_of(id) - заголовок + описание + ключевые слова на текущем языке."""
    words = [w for w in query.lower().replace(",", " ").split() if len(w) >= 2]
    if not words:
        return [s["id"] for s in SCENARIOS]
    scored = []
    for n, s in enumerate(SCENARIOS):
        text = text_of(s["id"]).lower()
        hit = 0
        for w in words:
            if w in text:
                hit += 2
            elif len(w) >= 5 and w[:-2] in text:          # грубое «окончание»: «удалил» ~ «удалённые»
                hit += 1
        if hit:
            scored.append((-hit, n, s["id"]))
    scored.sort()
    return [sid for _, _, sid in scored]
