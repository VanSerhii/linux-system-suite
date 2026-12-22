# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка из нескольких подразделов с переключателем сверху (старые отдельные вкладки стали подразделами)."""
from __future__ import annotations

from gi.repository import Gtk

from .i18n import tr
from .window import Tab


class SectionedTab(Tab):
    SECTIONS: list = []          # [(имя, класс вкладки, ключ перевода названия)]

    def __init__(self, win):
        super().__init__(win)
        self.sections = {name: cls(win) for name, cls, _k in self.SECTIONS}
        self._labels = {name: k for name, _c, k in self.SECTIONS}
        self._cur = self.SECTIONS[0][0]
        self._btns = {}

    def build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        bar = Gtk.Box(spacing=8, margin_top=10, margin_start=24, margin_end=24)
        group = None
        for name in self.sections:
            b = Gtk.ToggleButton(label=tr(self._labels[name]), css_classes=["btn-std"])
            if group is None:
                group = b
            else:
                b.set_group(group)
            b.connect("toggled", lambda btn, n=name: btn.get_active() and self.show_section(n))
            bar.append(b)
            self._btns[name] = b
        root.append(bar)
        self.stack = Gtk.Stack(vexpand=True, hexpand=True)
        for name, t in self.sections.items():
            self.stack.add_named(t.build(), name)
        self.stack.set_visible_child_name(self._cur)
        root.append(self.stack)
        self._btns[self._cur].set_active(True)      # после создания stack: сигнал toggled уже его использует
        return root

    def show_section(self, name):
        if name not in self.sections or not hasattr(self, "stack"):
            return
        self._cur = name
        self.stack.set_visible_child_name(name)
        if not self._btns[name].get_active():
            self._btns[name].set_active(True)
        self.win.set_status(self.status() or tr("status_ready"))

    def retranslate(self):
        for name, b in self._btns.items():
            b.set_label(tr(self._labels[name]))
        for t in self.sections.values():
            t.retranslate()

    def on_disks_changed(self):
        for t in self.sections.values():
            t.on_disks_changed()

    def status(self):
        return self.sections[self._cur].status()
