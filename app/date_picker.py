# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Календарь с выбором нескольких дней галочками (для расписания «выбранные дни»)."""
from __future__ import annotations

import calendar
import datetime

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from .i18n import tr  # noqa: E402


class DatePicker(Gtk.Box):
    def __init__(self, selected=(), on_change=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.selected = set(selected)
        self.on_change = on_change
        today = datetime.date.today()
        first = min((datetime.date.fromisoformat(x) for x in self.selected), default=today)
        self.year, self.month = max(first, today).year, max(first, today).month
        nav = Gtk.Box(spacing=6)
        prev = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["flat"])
        nxt = Gtk.Button(icon_name="go-next-symbolic", css_classes=["flat"])
        prev.connect("clicked", lambda *_: self._shift(-1))
        nxt.connect("clicked", lambda *_: self._shift(1))
        self.title = Gtk.Label(hexpand=True, css_classes=["heading"])
        nav.append(prev)
        nav.append(self.title)
        nav.append(nxt)
        self.append(nav)
        self.grid = Gtk.Grid(column_spacing=2, row_spacing=2, column_homogeneous=True)
        self.append(self.grid)
        foot = Gtk.Box(spacing=10)
        self.count = Gtk.Label(xalign=0, hexpand=True, css_classes=["dim-label"])
        clear = Gtk.Button(label=tr("bk_sch_dates_clear"), css_classes=["flat"])
        clear.connect("clicked", lambda *_: self._clear())
        foot.append(self.count)
        foot.append(clear)
        self.append(foot)
        self._draw()

    def dates(self):
        return sorted(self.selected)

    def _shift(self, n):
        m = self.month - 1 + n
        self.year, self.month = self.year + m // 12, m % 12 + 1
        self._draw()

    def _clear(self):
        self.selected.clear()
        self._draw()
        self._changed()

    def _changed(self):
        if self.on_change:
            self.on_change()

    def _toggle(self, btn, iso):
        if btn.get_active():
            self.selected.add(iso)
        else:
            self.selected.discard(iso)
        btn.set_label(("✓ " if btn.get_active() else "") + str(int(iso[-2:])))
        self.count.set_label(tr("bk_sch_dates_n", n=len(self.selected)))
        self._changed()

    def _draw(self):
        child = self.grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.grid.remove(child)
            child = nxt
        self.title.set_label(GLib.DateTime.new_local(self.year, self.month, 1, 0, 0, 0).format("%B %Y"))
        for i in range(7):                                  # заголовки дней недели (Пн..Вс) на языке системы
            d = GLib.DateTime.new_local(2024, 1, 1 + i, 0, 0, 0)
            self.grid.attach(Gtk.Label(label=d.format("%a"), css_classes=["dim-label"]), i, 0, 1, 1)
        today = datetime.date.today()
        for r, week in enumerate(calendar.Calendar(0).monthdayscalendar(self.year, self.month)):
            for c, day in enumerate(week):
                if not day:
                    continue
                dt = datetime.date(self.year, self.month, day)
                iso = dt.isoformat()
                on = iso in self.selected
                b = Gtk.ToggleButton(label=("✓ " if on else "") + str(day), active=on)
                b.set_size_request(46, 32)
                b.set_sensitive(dt >= today)
                b.connect("toggled", self._toggle, iso)
                self.grid.attach(b, c, r + 1, 1, 1)
        self.count.set_label(tr("bk_sch_dates_n", n=len(self.selected)))
