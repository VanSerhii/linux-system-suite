# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «ОЗУ и процессы»: память, самые тяжёлые программы, безопасное закрытие с подтверждением."""
from __future__ import annotations

import os
import signal
import time

from gi.repository import Adw, GLib, Gtk

from core import proc_logic as pl
from core.disk_model import human

from .i18n import tr
from .widgets import pic
from .translations import TEXTS as _T
from .window import Tab

TEXTS_RU = _T["ru"]
MAX_ROWS = 40
REFRESH_SEC = 4


class RamTab(Tab):
    key = "tab_ram"
    icon = "utilities-system-monitor-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.groups = []
        self.sort_cpu = False
        self.query = ""
        self._prev = None
        self._prev_t = 0.0
        self._dialog_open = False
        self.only_mine = True
        self._index = None
        self._open = set()          # раскрытые программы (по названию)

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        self._tick()
        GLib.timeout_add_seconds(REFRESH_SEC, self._timer)
        return self._host

    def retranslate(self):
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()
        self._tick()

    def status(self):
        return ""

    def _timer(self):
        if self._host.get_mapped() and not self._dialog_open:
            self._tick()
        return True

    # ---------- построение ----------
    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=20, margin_bottom=16,
                       margin_start=28, margin_end=28, vexpand=True)
        outer = Gtk.Box(spacing=18, css_classes=["pr-hero"])
        outer.append(pic("pic_ram", 120, 84))
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
        outer.append(hero)
        hero.append(Gtk.Label(label=tr("pr_title"), xalign=0, css_classes=["title-2"]))
        hero.append(Gtk.Label(label=tr("pr_sub"), xalign=0, wrap=True, max_width_chars=90, css_classes=["dim-label"]))
        self.ram_bar, self.ram_lbl = self._meter(hero, tr("pr_ram"))
        self.swap_bar, self.swap_lbl = self._meter(hero, tr("pr_swap"))
        self.swap_bar.add_css_class("pr-swap")
        self.hint_lbl = Gtk.Label(label="", xalign=0, wrap=True, css_classes=["heading"], margin_top=4)
        hero.append(self.hint_lbl)
        page.append(outer)

        bar = Gtk.Box(spacing=10)
        self.search = Gtk.SearchEntry(placeholder_text=tr("pr_search"), hexpand=True)
        self.search.set_text(self.query)
        self.search.connect("search-changed", self._on_search)
        bar.append(self.search)
        self.filter_dd = Gtk.DropDown.new_from_strings([tr("pr_f_mine"), tr("pr_f_all")])
        self.filter_dd.set_selected(0 if self.only_mine else 1)
        self.filter_dd.connect("notify::selected", self._on_filter)
        bar.append(self.filter_dd)
        b_free = Gtk.Button(label=tr("pr_free_btn"), css_classes=["btn-accent"])
        b_free.connect("clicked", lambda *_: self._free_dialog())
        bar.append(b_free)
        self.sort_dd = Gtk.DropDown.new_from_strings([tr("pr_sort_mem"), tr("pr_sort_cpu")])
        self.sort_dd.set_selected(1 if self.sort_cpu else 0)
        self.sort_dd.connect("notify::selected", self._on_sort)
        bar.append(self.sort_dd)
        page.append(bar)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(self.listbox)
        page.append(sc)
        page.append(Gtk.Label(label=tr("pr_note"), xalign=0, css_classes=["dim-label"]))
        self._host.append(page)

    def _meter(self, parent, title):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        row = Gtk.Box()
        row.append(Gtk.Label(label=title, xalign=0, hexpand=True, css_classes=["dim-label"]))
        lbl = Gtk.Label(label="", xalign=1)
        row.append(lbl)
        box.append(row)
        bar = Gtk.ProgressBar(css_classes=["pr-meter"])
        box.append(bar)
        parent.append(box)
        return bar, lbl

    def _on_search(self, e):
        self.query = e.get_text().strip().lower()
        self._fill()

    def _on_filter(self, dd, _p):
        new = dd.get_selected() == 0
        if new != self.only_mine:
            self.only_mine = new
            self._fill()

    def _on_sort(self, dd, _p):
        new = dd.get_selected() == 1
        if new != self.sort_cpu:
            self.sort_cpu = new
            self._fill()

    # ---------- данные ----------
    def _tick(self):
        try:
            with open("/proc/meminfo", encoding="utf-8") as fh:
                mem = pl.parse_meminfo(fh.read())
        except OSError:
            mem = pl.parse_meminfo("")
        self._show_mem(mem)
        procs = pl.read_procs()
        now = time.monotonic()
        dt = now - self._prev_t if self._prev else 0.0
        if self._index is None:
            from .i18n import get_lang
            self._index = pl.build_app_index(lang=get_lang())
        self.groups = pl.group_procs(procs, self._prev, dt, index=self._index)
        self._prev = {p.pid: p.ticks for p in procs}
        self._prev_t = now
        self._fill()
        return False

    def _show_mem(self, m):
        tot = m["total"] or 1
        frac = m["used"] / tot
        self.ram_bar.set_fraction(min(1.0, frac))
        for c in ("pr-meter-warn", "pr-meter-full"):
            self.ram_bar.remove_css_class(c)
        if frac >= 0.8:
            self.ram_bar.add_css_class("pr-meter-full" if frac >= 0.92 else "pr-meter-warn")
        self.ram_lbl.set_label(tr("pr_of", used=human(m["used"]), total=human(m["total"])) + " · " +
                               tr("pr_free", free=human(m["available"])))
        if m["swap_total"]:
            self.swap_bar.set_fraction(min(1.0, m["swap_used"] / m["swap_total"]))
            self.swap_lbl.set_label(tr("pr_of", used=human(m["swap_used"]), total=human(m["swap_total"])))
        else:
            self.swap_bar.set_fraction(0)
            self.swap_lbl.set_label("—")
        self.hint_lbl.set_label(tr("pr_hint_bad" if frac >= 0.92 else "pr_hint_warn" if frac >= 0.8 else "pr_hint_ok"))

    def _fill(self):
        lb = self.listbox
        ch = lb.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            lb.remove(ch)
            ch = nxt
        gs = [g for g in self.groups if (not self.query or self.query in g.label.lower() or self.query in g.name.lower())
              and (not self.only_mine or g.closable)]
        if self.sort_cpu:
            gs.sort(key=lambda g: -g.cpu)
        biggest = max((g.mem for g in gs), default=0) or 1
        for g in gs[:MAX_ROWS]:
            lb.append(self._row(g, biggest))
        if len(gs) > MAX_ROWS:
            lb.append(Gtk.Label(label=tr("pr_more", n=len(gs) - MAX_ROWS), css_classes=["dim-label"], margin_top=8))

    def _row(self, g, biggest=1):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["ui-card"])
        card = Gtk.Box(spacing=14)
        wrap.append(card)
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        icon = next((n for n in (g.icon, g.name, g.name.lower()) if n and theme.has_icon(n)),
                    "application-x-executable-symbolic")
        img = Gtk.Image(icon_name=icon, pixel_size=40)
        if g.icon and os.path.isabs(g.icon) and os.path.exists(g.icon):
            img = Gtk.Image(file=g.icon, pixel_size=40)
        card.append(img)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=g.label, xalign=0, ellipsize=3, css_classes=["heading"]))
        if not g.mine:
            top.append(Gtk.Label(label=tr("pr_other"), css_classes=["ui-badge-service"]))
        elif g.protected:
            top.append(Gtk.Label(label=tr("pr_system"), css_classes=["ui-badge-service"]))
        mid.append(top)
        proc_name = f"{g.name}  ·  " if g.title and g.name.lower() != g.title.lower() else ""
        mid.append(Gtk.Label(label=proc_name + tr("pr_procs", n=g.count) + f"  ·  {tr('pr_cpu')}: {g.cpu:.0f}%",
                             xalign=0, css_classes=["dim-label"]))
        mid.append(Gtk.ProgressBar(fraction=min(1.0, g.mem / biggest), css_classes=["an-bar"]))
        card.append(mid)
        card.append(Gtk.Label(label=human(g.mem), css_classes=["lg-cat-size"]))
        b = Gtk.Button(label=tr("pr_close"), valign=Gtk.Align.CENTER, css_classes=["btn-std"], sensitive=g.closable)
        if not g.closable:
            b.set_tooltip_text(tr("pr_other_hint") if not g.mine else tr("pr_system_hint"))
        else:
            b.connect("clicked", lambda *_: self._ask(g))
        card.append(b)
        if g.count > 1:
            opened = g.label in self._open
            rev = Gtk.Revealer(reveal_child=opened, transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
            rev.set_child(self._members(g))
            chev = Gtk.Button(icon_name="pan-up-symbolic" if opened else "pan-down-symbolic", valign=Gtk.Align.CENTER,
                              css_classes=["pr-chevron"], tooltip_text=tr("pr_collapse" if opened else "pr_expand"))

            def toggle(_b, g=g, rev=rev, chev=chev):
                on = not rev.get_reveal_child()
                rev.set_reveal_child(on)
                (self._open.add if on else self._open.discard)(g.label)
                chev.set_icon_name("pan-up-symbolic" if on else "pan-down-symbolic")
                chev.set_tooltip_text(tr("pr_collapse" if on else "pr_expand"))
            chev.connect("clicked", toggle)
            card.append(chev)
            wrap.append(rev)
        return wrap

    def _members(self, g):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["pr-sub"], margin_start=54)
        for pid, name, mem, cpu, detail in g.members[:40]:
            r = Gtk.Box(spacing=12)
            txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
            txt.append(Gtk.Label(label=name, xalign=0, ellipsize=3, css_classes=["heading"]))
            nice = detail
            if detail.startswith("--type="):
                key = "pr_t_" + detail[7:]
                nice = tr(key) if key in TEXTS_RU else detail
            if nice:
                txt.append(Gtk.Label(label=nice, xalign=0, ellipsize=3, css_classes=["dim-label"],
                                     tooltip_text=detail))
            r.append(txt)
            r.append(Gtk.Label(label=tr("pr_pid", pid=pid), css_classes=["dim-label"]))
            r.append(Gtk.Label(label=f"{cpu:.0f}%", css_classes=["dim-label"], width_chars=5))
            r.append(Gtk.Label(label=human(mem), width_chars=9, xalign=1))
            one = Gtk.Button(label=tr("pr_close"), css_classes=["btn-std"], sensitive=g.closable, valign=Gtk.Align.CENTER)
            sub = pl.Group(name, [pid], mem, cpu, 1, g.mine, g.protected,
                           f"{name} ({nice})" if nice else (g.title or ""), g.icon, {name})
            one.connect("clicked", lambda *_, sub=sub: self._ask(sub))
            r.append(one)
            box.append(r)
        if len(g.members) > 40:
            box.append(Gtk.Label(label=tr("pr_more", n=len(g.members) - 40), css_classes=["dim-label"], xalign=0))
        return box

    # ---------- освободить память ----------
    def _free_dialog(self):
        heavy = [g for g in self.groups if g.closable and g.mem >= 100 * 1024 * 1024][:10]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=480)
        if not heavy:
            d = Adw.MessageDialog.new(self.win, tr("pr_free_title"), tr("pr_free_none"))
            d.add_response("ok", tr("ok"))
            d.present()
            return
        checks = []
        total = Gtk.Label(label="", xalign=0, css_classes=["heading"])

        def upd(*_):
            sz = sum(g.mem for c, g in checks if c.get_active())
            total.set_label(tr("pr_free_sum", size=human(sz)) if sz else "")
        for g in heavy:
            c = Gtk.CheckButton(label=f"{g.label}  —  {human(g.mem)}")
            c.connect("toggled", upd)
            box.append(c)
            checks.append((c, g))
        box.append(total)
        d = Adw.MessageDialog.new(self.win, tr("pr_free_title"), tr("pr_free_body"))
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("pr_free_go"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        self._dialog_open = True

        def resp(_d, r):
            self._dialog_open = False
            chosen = [g for c, g in checks if c.get_active()]
            if r == "yes" and chosen:
                n = 0
                for g in chosen:
                    sent, _den = pl.terminate(g, signal.SIGTERM)
                    n += 1 if sent else 0
                self.win.set_status(tr("pr_free_done", n=n))
                GLib.timeout_add(1800, lambda: self._tick())
        d.connect("response", resp)
        d.present()

    # ---------- закрытие ----------
    def _dialog(self, title, body, yes_label, on_yes):
        d = Adw.MessageDialog.new(self.win, title, body)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", yes_label)
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        self._dialog_open = True

        def resp(_d, r):
            self._dialog_open = False
            if r == "yes":
                on_yes()
        d.connect("response", resp)
        d.present()

    def _ask(self, g):
        self._dialog(tr("pr_ask_title", name=g.label), tr("pr_ask_body", n=g.count, mem=human(g.mem)),
                     tr("pr_ask_btn"), lambda: self._close(g, signal.SIGTERM))

    def _close(self, g, sig):
        sent, _denied = pl.terminate(g, sig)
        if not sent:
            self.win.set_status(tr("pr_fail", name=g.label))
            self._tick()
            return
        GLib.timeout_add(1800 if sig == signal.SIGTERM else 600, self._after_close, g, sig)

    def _after_close(self, g, sig):
        left = pl.alive(g)
        self._tick()
        if not left:
            self.win.set_status(tr("pr_closed", name=g.label))
        elif sig == signal.SIGTERM:
            self.win.set_status(tr("pr_still", name=g.label))
            self._dialog(tr("pr_force_title", name=g.label), tr("pr_force_body"), tr("pr_force_btn"),
                         lambda: self._close(g, signal.SIGKILL))
        else:
            self.win.set_status(tr("pr_still", name=g.label))
        return False
