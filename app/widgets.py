# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Собственные виджеты. ProportionalBar раскладывает детей по весам и не требует
ширины больше выделенной (поэтому не растягивает окно)."""
from __future__ import annotations

import os

from gi.repository import Gdk, Gtk

from .layout_math import split_widths


class ProportionalBar(Gtk.Widget):
    __gtype_name__ = "SuiteProportionalBar"

    def __init__(self, height: int = 76, gap: int = 6, min_w: int = 56):
        super().__init__()
        self._h, self._gap, self._min = height, gap, min_w
        self._items = []          # [(widget, weight)]
        self.set_hexpand(True)
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def add(self, child: Gtk.Widget, weight: float):
        child.set_parent(self)
        self._items.append((child, max(1.0, float(weight))))

    def clear(self):
        for child, _ in self._items:
            child.unparent()
        self._items = []
        self.queue_resize()

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (0, 300, -1, -1)           # минимум 0: окно не раздувается
        return (self._h, self._h, -1, -1)

    def do_size_allocate(self, width, height, baseline):
        widths = split_widths(width, [w for _, w in self._items], self._min, self._gap)
        x = 0
        for (child, _), w in zip(self._items, widths):
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = x, 0, max(1, w), height
            child.size_allocate(r, baseline)
            x += w + self._gap

    def _drop_children(self):
        child = self.get_first_child()          # по реальному дереву, а не по своему списку
        while child is not None:
            nxt = child.get_next_sibling()
            child.unparent()
            child = nxt
        self._items = []

    def do_unroot(self):
        # окно/диалог закрывается: отпускаем детей ДО финализации (иначе Gtk-WARNING)
        self._drop_children()
        Gtk.Widget.do_unroot(self)

    def do_dispose(self):
        child = self.get_first_child()          # по реальному дереву, а не по своему списку
        while child is not None:
            nxt = child.get_next_sibling()
            child.unparent()
            child = nxt
        self._items = []
        Gtk.Widget.do_dispose(self)


def fade_in(widget, delay_ms: int = 0, ms: int = 420):
    """Плавное появление: прозрачность 0 → 1 после небольшой задержки (карточки появляются по очереди)."""
    from gi.repository import GLib
    widget.set_opacity(0.0)

    def start():
        t0 = GLib.get_monotonic_time()

        def step():
            t = min(1.0, (GLib.get_monotonic_time() - t0) / (ms * 1000))
            widget.set_opacity(1 - (1 - t) ** 3)
            return t < 1.0
        GLib.timeout_add(16, step)
        return False
    GLib.timeout_add(max(1, delay_ms), start)


IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img")


class FixedPicture(Gtk.Widget):
    """Картинка строго заданного размера (Gtk.Picture занимает «родной» размер файла и раздувает шапки)."""
    __gtype_name__ = "SuiteFixedPicture"

    def __init__(self, path: str, w: int, h: int):
        super().__init__()
        self._tex = Gdk.Texture.new_from_filename(path)
        k = min(w / self._tex.get_width(), h / self._tex.get_height())
        self._w, self._h = max(1, round(self._tex.get_width() * k)), max(1, round(self._tex.get_height() * k))
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)

    def do_measure(self, orientation, for_size):
        v = self._w if orientation == Gtk.Orientation.HORIZONTAL else self._h
        return v, v, -1, -1

    def do_snapshot(self, snapshot):
        self._tex.snapshot(snapshot, self.get_width(), self.get_height())


def pic(name: str, w: int, h: int) -> Gtk.Widget:
    """Иллюстрация из app/img/<name>.png, вписанная в рамку w x h (в пикселях интерфейса)."""
    return FixedPicture(os.path.join(IMG_DIR, name + ".png"), w, h)
