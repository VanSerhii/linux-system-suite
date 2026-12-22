# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Что случилось?»: выбираешь проблему простыми словами - получаешь порядок действий и кнопки перехода."""
from __future__ import annotations

from gi.repository import Gtk

from core import wizard as W

from .i18n import tr
from .widgets import pic
from .window import Tab


class WizardTab(Tab):
    key = "tab_wizard"
    icon = "dialog-question-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.query = ""
        self.current = None

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build()
        return self._host

    def retranslate(self):
        c = self._host.get_first_child()
        while c:
            n = c.get_next_sibling()
            self._host.remove(c)
            c = n
        self._build()

    def status(self):
        return tr("wz_status")

    # ---------- общий каркас ----------
    def _build(self):
        self._scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._host.append(self._scroll)
        if self.current:
            self._show_detail(self.current)
        else:
            self._show_home()

    def _page(self):
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=16,
                       margin_start=24, margin_end=24)

    def _hero(self, page, title, sub=None):
        hero = Gtk.Box(spacing=16, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_help", 120, 84))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=title, xalign=0, wrap=True, css_classes=["title-2"]))
        if sub:
            v.append(Gtk.Label(label=sub, xalign=0, wrap=True, max_width_chars=80, css_classes=["dim-label"]))
        hero.append(v)
        page.append(hero)

    # ---------- главная: карточки проблем ----------
    def _text_of(self, sid):
        return " ".join(tr(f"wz_{sid}_{p}") for p in ("t", "d", "kw"))

    def _show_home(self):
        self.current = None
        page = self._page()
        self._hero(page, tr("wz_title"), tr("wz_sub"))
        self.search = Gtk.SearchEntry(placeholder_text=tr("wz_search"), text=self.query)
        self.search.connect("search-changed", self._on_search)
        page.append(self.search)
        self.grid_holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(self.grid_holder)
        self._fill_grid()
        self._scroll.set_child(page)

    def _on_search(self, entry):
        self.query = entry.get_text()
        self._fill_grid()

    def _fill_grid(self):
        c = self.grid_holder.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.grid_holder.remove(c)
            c = n
        ids = W.match(self.query, self._text_of)
        if not ids:
            self.grid_holder.append(Gtk.Label(label=tr("wz_none"), xalign=0, css_classes=["dim-label"], margin_top=12))
            return
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        for i, sid in enumerate(ids):
            grid.attach(self._card(sid), i % 2, i // 2, 1, 1)
        self.grid_holder.append(grid)

    def _card(self, sid):
        s = W.get(sid)
        b = Gtk.Button(css_classes=["wz-card"], hexpand=True)
        row = Gtk.Box(spacing=14)
        row.append(Gtk.Image(icon_name=s["icon"], pixel_size=32, css_classes=["wz-ico"]))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=tr(f"wz_{sid}_t"), xalign=0, wrap=True, css_classes=["wz-ct"]))
        v.append(Gtk.Label(label=tr(f"wz_{sid}_d"), xalign=0, wrap=True, max_width_chars=34, css_classes=["dim-label"]))
        row.append(v)
        b.set_child(row)
        b.connect("clicked", lambda *_: self._open_scenario(sid))
        return b

    def _open_scenario(self, sid):
        self.current = sid
        self._show_detail(sid)

    # ---------- страница ситуации: шаги ----------
    def _show_detail(self, sid):
        s = W.get(sid)
        page = self._page()
        back = Gtk.Button(label="← " + tr("wz_back"), css_classes=["btn-std"], halign=Gtk.Align.START)
        back.connect("clicked", lambda *_: self._show_home())
        page.append(back)
        self._hero(page, tr(f"wz_{sid}_t"), tr(f"wz_{sid}_d"))
        if s.get("warn"):
            w = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["wz-warn"])
            w.append(Gtk.Label(label="⚠ " + tr("wz_warn_t"), xalign=0, css_classes=["wz-warn-t"]))
            w.append(Gtk.Label(label=tr(f"wz_{sid}_w"), xalign=0, wrap=True, max_width_chars=90))
            page.append(w)
        page.append(Gtk.Label(label=tr("wz_steps"), xalign=0, css_classes=["title-4"], margin_top=4))
        for i, tgt in enumerate(s["steps"]):
            page.append(self._step(i, W.step_key(sid, i), tgt))
        self._scroll.set_child(page)

    def _step(self, i, text_key, target):
        row = Gtk.Box(spacing=14, css_classes=["wz-step"])
        row.append(Gtk.Label(label=str(i + 1), css_classes=["wz-num"], valign=Gtk.Align.CENTER))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=tr(W.label_key(target)), xalign=0, css_classes=["wz-step-t"]))
        v.append(Gtk.Label(label=tr(text_key), xalign=0, wrap=True, max_width_chars=70, css_classes=["dim-label"]))
        row.append(v)
        b = Gtk.Button(label=tr("wz_open"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self._go(target))
        row.append(b)
        return row

    def _go(self, target):
        from .navigate import go
        go(self.win, target)
