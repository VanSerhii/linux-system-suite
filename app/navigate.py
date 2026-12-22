# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Переход к месту программы по «адресу»: tab_xxx, tab_rec#disk, win:surface... (общее для мастера и справки)."""
from __future__ import annotations

from core import wizard as W


def go(win, target: str) -> None:
    base, mode = W.split_target(target)
    if base.startswith("win:"):
        from .winhost import get_host
        host = get_host(win)
        name = base[4:]
        if name == "surface":
            host.open_surface()
        elif name == "mount":
            host.open_mount()
        else:
            host.open_imagetools(name.replace("img_", ""))
        return
    win.goto(base)
    if base == "tab_rec" and mode:
        rec = win.tab("tab_rec")
        btn = getattr(rec, "b_disk" if mode == "disk" else "b_trash", None)
        if btn is not None:
            btn.set_active(True)
