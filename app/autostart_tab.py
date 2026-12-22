# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Автозагрузка»: что запускается при входе. Выключатель действует сразу и обратим,
системные файлы не меняются, удаление - только с подтверждением."""
from __future__ import annotations

import os

from gi.repository import Adw, GLib, Gtk

from core import autostart_logic as al

from .i18n import get_lang, tr
from .widgets import pic
from .window import Tab

USER_DIR = os.path.expanduser("~/.config/autostart")


class AutostartTab(Tab):
    key = "tab_auto"
    icon = "media-playback-start-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.entries = []
        self.show_service = False
        self._busy_switch = False

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        self.reload()
        return self._host

    def retranslate(self):
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()
        self.reload()

    def status(self):
        return tr("au_note")

    # ---------- построение ----------
    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=20, margin_bottom=20,
                       margin_start=28, margin_end=28, vexpand=True)
        hero = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_autostart", 120, 84))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        left.append(Gtk.Label(label=tr("au_title"), xalign=0, css_classes=["title-2"]))
        left.append(Gtk.Label(label=tr("au_sub"), xalign=0, wrap=True, max_width_chars=70, css_classes=["dim-label"]))
        hero.append(left)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=tr("au_count"), xalign=1, css_classes=["dim-label"]))
        self.count_lbl = Gtk.Label(label="…", xalign=1, css_classes=["cl-size"])
        mid.append(self.count_lbl)
        hero.append(mid)
        btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        b_add = Gtk.Button(label=tr("au_add"), css_classes=["btn-accent"])
        b_add.connect("clicked", lambda *_: self._add_dialog())
        b_ref = Gtk.Button(label=tr("au_refresh"), css_classes=["btn-std"])
        b_ref.connect("clicked", lambda *_: self.reload())
        btns.append(b_add)
        btns.append(b_ref)
        hero.append(btns)
        page.append(hero)

        row = Gtk.Box(spacing=12)
        chk = Gtk.CheckButton(label=tr("au_show_service"), active=self.show_service)
        chk.connect("toggled", self._on_service)
        row.append(chk)
        page.append(row)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(self.listbox)
        page.append(sc)
        page.append(Gtk.Label(label=tr("au_note"), xalign=0, css_classes=["dim-label"]))
        self._host.append(page)

    def _on_service(self, chk):
        self.show_service = chk.get_active()
        self._fill()

    # ---------- данные ----------
    def reload(self):
        self.entries = al.list_entries(USER_DIR, al.SYSTEM_DIRS, get_lang(), os.environ.get("XDG_CURRENT_DESKTOP", ""))
        self._fill()

    def _fill(self):
        lb = self.listbox
        child = lb.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt
        total = [e for e in self.entries if not e.service]
        on = sum(1 for e in total if e.enabled)
        self.count_lbl.set_label(f"{on} " + tr("au_of", m=len(total)))
        shown = [e for e in self.entries if self.show_service or not e.service]
        if not shown:
            lb.append(Gtk.Label(label=tr("au_empty"), wrap=True, css_classes=["empty-state"], margin_top=40))
            return
        for e in shown:
            lb.append(self._row(e))

    def _icon(self, e):
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        name = e.icon if e.icon and (theme.has_icon(e.icon) or os.path.isabs(e.icon)) else "application-x-executable-symbolic"
        if os.path.isabs(name):
            return Gtk.Image(file=name, pixel_size=36) if os.path.exists(name) else Gtk.Image(icon_name="application-x-executable-symbolic", pixel_size=36)
        return Gtk.Image(icon_name=name, pixel_size=36)

    def _row(self, e):
        card = Gtk.Box(spacing=14, css_classes=["ui-card"])
        card.append(self._icon(e))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=e.name, xalign=0, css_classes=["heading"]))
        if e.service:
            top.append(Gtk.Label(label=tr("au_service"), css_classes=["ui-badge-service"]))
        elif e.source == "user" and not e.override:
            top.append(Gtk.Label(label=tr("au_mine"), css_classes=["ui-badge-mine"]))
        else:
            top.append(Gtk.Label(label=tr("au_system"), css_classes=["ui-badge-system"]))
        if e.missing:
            top.append(Gtk.Label(label=tr("au_missing"), css_classes=["ui-badge-warn"]))
        mid.append(top)
        sub = e.comment or e.exec
        mid.append(Gtk.Label(label=sub, xalign=0, ellipsize=3, css_classes=["dim-label"], tooltip_text=e.exec))
        card.append(mid)
        if e.source == "user" or e.override:
            if not (e.service):
                b = Gtk.Button(label=tr("au_remove"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
                b.connect("clicked", lambda *_: self._ask_remove(e))
                card.append(b)
        sw = Gtk.Switch(active=e.enabled and not e.service, valign=Gtk.Align.CENTER, sensitive=not e.service)
        if e.service:
            sw.set_tooltip_text(tr("au_service_hint"))
        sw.connect("state-set", lambda s, st: self._toggle(e, s, st))
        card.append(sw)
        return card

    # ---------- действия ----------
    def _toggle(self, e, sw, state):
        if self._busy_switch or state == e.enabled:
            return False
        try:
            al.set_enabled(e, state, USER_DIR)
        except (OSError, ValueError) as ex:
            self._info(tr("au_err", err=str(ex)))
            return True  # оставить переключатель как был
        self.win.set_status(tr("au_on" if state else "au_off", name=e.name))
        GLib.idle_add(self._reload_idle)
        return False

    def _reload_idle(self):
        self.reload()
        return False

    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _ask_remove(self, e):
        body = tr("au_rm_body_sys") if e.source == "system" else tr("au_rm_body_user")
        d = Adw.MessageDialog.new(self.win, tr("au_rm_title", name=e.name), body)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("au_remove"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")

        def on_resp(_d, r):
            if r != "yes":
                return
            try:
                al.remove_entry(e, USER_DIR)
            except (OSError, ValueError) as ex:
                self._info(tr("au_err", err=str(ex)))
                return
            self.win.set_status(tr("au_removed", name=e.name))
            self.reload()
        d.connect("response", on_resp)
        d.present()

    def _add_dialog(self):
        cands = al.candidate_apps(USER_DIR, get_lang(), os.environ.get("XDG_CURRENT_DESKTOP", ""))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        search = Gtk.SearchEntry(placeholder_text=tr("au_search"))
        box.append(search)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=False, css_classes=["au-pick"])
        sc = Gtk.ScrolledWindow(min_content_height=380, min_content_width=480, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(lb)
        box.append(sc)
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        rows = []
        for name, path, icon in cands:
            r = Gtk.ListBoxRow()
            h = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4, margin_start=6)
            nm = icon if icon and theme.has_icon(icon) else "application-x-executable-symbolic"
            h.append(Gtk.Image(icon_name=nm, pixel_size=28))
            h.append(Gtk.Label(label=name, xalign=0))
            r.set_child(h)
            r._path, r._name = path, name
            lb.append(r)
            rows.append(r)
        if not rows:
            lb.append(Gtk.Label(label=tr("au_none"), margin_top=20, css_classes=["dim-label"]))

        def flt(row):
            q = search.get_text().strip().lower()
            return not q or q in getattr(row, "_name", "").lower()
        lb.set_filter_func(flt)
        search.connect("search-changed", lambda *_: lb.invalidate_filter())

        d = Adw.MessageDialog.new(self.win, tr("au_add_title"), tr("au_add_body"))
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("au_add_btn"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_response_enabled("yes", False)
        lb.connect("row-selected", lambda _l, r: d.set_response_enabled("yes", r is not None and hasattr(r, "_path")))
        lb.connect("row-activated", lambda _l, r: hasattr(r, "_path") and d.response("yes"))

        def on_resp(_d, r):
            if r != "yes":
                return
            row = lb.get_selected_row()
            if row is None or not hasattr(row, "_path"):
                return
            try:
                al.add_entry(row._path, USER_DIR)
            except (OSError, ValueError) as ex:
                self._info(tr("au_err", err=str(ex)))
                return
            self.win.set_status(tr("au_added", name=row._name))
            self.reload()
        d.connect("response", on_resp)
        d.present()
