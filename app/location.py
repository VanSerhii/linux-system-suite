# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Понятное описание места: «Диск «Windows 11» › Фото › 2024» вместо /run/media/user/D28A…"""
from __future__ import annotations

from core import analyze_logic as al

from .i18n import tr


def describe(path: str) -> str:
    try:
        disks = al.load_disks()
    except Exception:       # описание - украшение, оно не должно ломать вкладку
        disks = []
    loc = al.locate(path, disks)
    rest = [x for x in loc["rest"].split("/") if x] if loc["kind"] != "other" else []
    if loc["kind"] == "home":
        head = tr("loc_home")
    elif loc["kind"] == "disk":
        d = loc["disk"]
        name = d.label or d.model or tr("an_part", dev=d.dev)
        head = tr("loc_disk", name=name)
    else:
        return path
    return "  ›  ".join([head] + rest[-3:]) if len(rest) <= 3 else "  ›  ".join([head, "…"] + rest[-2:])
