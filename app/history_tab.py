# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Журнал действий»: что программа делала и чем всё закончилось (в том числе копии по расписанию)."""
from __future__ import annotations

import time

from gi.repository import Adw, Gtk

from core import actionlog as al

from .i18n import tr
from .widgets import pic
from .window import Tab

ICON = {"ok": "emblem-ok-symbolic", "fail": "dialog-error-symbolic", "cancel": "dialog-warning-symbolic",
        "info": "dialog-information-symbolic"}
CSS = {"ok": "success", "fail": "error", "cancel": "warning", "info": "dim-label"}


class HistoryTab(Tab):
    key = "tab_history"
    icon = "document-open-recent-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.only_problems = False
        self._n = 0

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build()
        self._host.connect("map", lambda *_: self.refresh())
        return self._host

    def retranslate(self):
        c = self._host.get_first_child()
        while c:
            n = c.get_next_sibling()
            self._host.remove(c)
            c = n
        self._build()

    def status(self):
        return tr("hs_status", n=self._n)

    def _build(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14, margin_bottom=14,
                       margin_start=18, margin_end=18, vexpand=True)
        hero = Gtk.Box(spacing=16, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_history", 120, 84))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=tr("hs_title"), xalign=0, css_classes=["title-2"]))
        v.append(Gtk.Label(label=tr("hs_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        hero.append(v)
        page.append(hero)
        bar = Gtk.Box(spacing=8)
        b_all = Gtk.ToggleButton(label=tr("hs_all"), css_classes=["btn-std"], active=not self.only_problems)
        b_err = Gtk.ToggleButton(label=tr("hs_problems"), css_classes=["btn-std"], active=self.only_problems)
        b_err.set_group(b_all)
        b_all.connect("toggled", lambda b: b.get_active() and self._set_filter(False))
        b_err.connect("toggled", lambda b: b.get_active() and self._set_filter(True))
        bar.append(b_all)
        bar.append(b_err)
        sp = Gtk.Box(hexpand=True)
        bar.append(sp)
        clr = Gtk.Button(label=tr("hs_clear"), css_classes=["btn-std"])
        clr.connect("clicked", lambda *_: self._ask_clear())
        bar.append(clr)
        page.append(bar)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self._host.append(page)
        self.refresh()

    def _set_filter(self, only):
        self.only_problems = only
        self.refresh()

    def refresh(self):
        c = self.list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.list.remove(c)
            c = n
        rows = al.read(300, self.only_problems)
        self._n = len(rows)
        if not rows:
            self.list.append(Gtk.Label(label=tr("hs_empty"), css_classes=["empty-state"], wrap=True))
        for r in rows:
            self.list.append(self._row(r))

    def _row(self, r):
        st = r.get("status", "info")
        row = Gtk.Box(spacing=12, css_classes=["ui-card"])
        row.append(Gtk.Image(icon_name=ICON.get(st, ICON["info"]), pixel_size=22, css_classes=[CSS.get(st, "dim-label")],
                             valign=Gtk.Align.CENTER))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=r.get("title", ""), xalign=0, wrap=True, css_classes=["heading"]))
        if r.get("detail"):
            v.append(Gtk.Label(label=r["detail"], xalign=0, wrap=True, selectable=True, css_classes=["dim-label"]))
        row.append(v)
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(int(r.get("t", 0))))
        row.append(Gtk.Label(label=when, valign=Gtk.Align.CENTER, css_classes=["dim-label"]))
        return row

    def _ask_clear(self):
        d = Adw.MessageDialog.new(self.win, tr("hs_clear_title"), tr("hs_clear_body"))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("hs_clear"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: (al.clear(), self.refresh()) if r == "yes" else None)
        d.present()
