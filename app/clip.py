# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Копирование текста в буфер обмена. В GTK4 у Gdk.Clipboard нет set_text (под Wayland это ломало «Скопировать»), поэтому через ContentProvider."""
from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GObject  # noqa: E402


def copy_text(text: str) -> bool:
    try:
        cb = Gdk.Display.get_default().get_clipboard()
        cb.set_content(Gdk.ContentProvider.new_for_value(GObject.Value(str, text)))
        return True
    except Exception:           # noqa: BLE001
        try:
            Gdk.Display.get_default().get_clipboard().set(text)
            return True
        except Exception:       # noqa: BLE001
            return False
