# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Ядра и PPA»: старые ядра (текущее и новейшее защищены) и сторонние источники программ."""
from __future__ import annotations

import os
import threading

from gi.repository import Adw, GLib, Gtk

from core import kernels_logic as kl
from core import uninstall_logic as ul
from core.disk_model import human

from .i18n import tr
from .widgets import pic
from .runner import DONE
from .window import Tab


class KernelsTab(Tab):
    key = "tab_kern"
    icon = "emblem-system-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.kernels = []
        self.sources = []
        self._busy = False

    # ---------- построение ----------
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
        self._fill()

    def status(self):
        return ""

    def _build_content(self):
        outer = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=20, margin_bottom=20,
                       margin_start=28, margin_end=28)
        hero = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_kernels", 120, 84))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        left.append(Gtk.Label(label=tr("kn_title"), xalign=0, css_classes=["title-2"]))
        left.append(Gtk.Label(label=tr("kn_sub"), xalign=0, wrap=True, max_width_chars=80, css_classes=["dim-label"]))
        hero.append(left)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=tr("kn_free"), xalign=1, css_classes=["dim-label"]))
        self.free_lbl = Gtk.Label(label="…", xalign=1, css_classes=["cl-size"])
        mid.append(self.free_lbl)
        hero.append(mid)
        btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        self.btn_all = Gtk.Button(label=tr("kn_clean"), css_classes=["btn-accent"])
        self.btn_all.connect("clicked", lambda *_: self._ask_kernels([k for k in self.kernels if k.removable]))
        b_ref = Gtk.Button(label=tr("kn_refresh"), css_classes=["btn-std"])
        b_ref.connect("clicked", lambda *_: self.reload())
        btns.append(self.btn_all)
        btns.append(b_ref)
        hero.append(btns)
        page.append(hero)

        page.append(Gtk.Label(label=tr("kn_kernels"), xalign=0, css_classes=["title-4"], margin_top=6))
        self.k_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        page.append(self.k_list)

        page.append(Gtk.Label(label=tr("kn_sources"), xalign=0, css_classes=["title-4"], margin_top=14))
        page.append(Gtk.Label(label=tr("kn_sources_sub"), xalign=0, wrap=True, max_width_chars=90,
                              css_classes=["dim-label"]))
        self.s_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        page.append(self.s_list)
        outer.set_child(page)
        self._host.append(outer)

    # ---------- данные ----------
    def reload(self):
        def work():
            txt = ul._run(kl.QUERY)
            ks = kl.collect_kernels(txt, os.uname().release)
            ss = kl.list_sources()
            GLib.idle_add(self._loaded, ks, ss)
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, ks, ss):
        self.kernels, self.sources = ks, ss
        self._fill()
        return False

    @staticmethod
    def _clear(lb):
        ch = lb.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            lb.remove(ch)
            ch = nxt

    def _fill(self):
        self._clear(self.k_list)
        old = [k for k in self.kernels if k.removable]
        self.free_lbl.set_label(human(sum(k.size for k in old)) if old else "0 Б")
        self.btn_all.set_sensitive(bool(old) and not self._busy)
        for k in self.kernels:
            self.k_list.append(self._k_row(k))
        if self.kernels and not old:
            self.k_list.append(Gtk.Label(label=tr("kn_nothing"), xalign=0, css_classes=["dim-label"], margin_top=6))
        self._clear(self.s_list)
        third = [s for s in self.sources if not s.protected]
        for s in self.sources:
            self.s_list.append(self._s_row(s))
        if not third:
            self.s_list.append(Gtk.Label(label=tr("kn_src_none"), xalign=0, css_classes=["dim-label"], margin_top=6))

    def _k_row(self, k):
        card = Gtk.Box(spacing=14, css_classes=["ui-card"])
        card.append(Gtk.Image(icon_name="applications-system-symbolic", pixel_size=32))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=tr("kn_ver", v=k.version), xalign=0, css_classes=["heading"]))
        badge = {"active": ("kn_active", "ui-badge-ok"), "newest": ("kn_newest", "ui-badge-new"),
                 "old": ("kn_old", "ui-badge-old")}[k.status]
        top.append(Gtk.Label(label=tr(badge[0]), css_classes=[badge[1]]))
        mid.append(top)
        hint = {"active": tr("kn_active_hint"), "newest": tr("kn_newest_hint")}.get(k.status, "")
        sub = ", ".join(k.flavors) + ("  ·  " if k.flavors else "") + tr("kn_pkgs", n=len(k.pkgs))
        mid.append(Gtk.Label(label=hint or sub, xalign=0, css_classes=["dim-label"], tooltip_text="\n".join(k.pkgs)))
        card.append(mid)
        card.append(Gtk.Label(label=human(k.size), css_classes=["lg-cat-size"]))
        if k.removable:
            b = Gtk.Button(label=tr("kn_remove"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
            b.connect("clicked", lambda *_: self._ask_kernels([k]))
            card.append(b)
        return card

    def _s_row(self, s):
        card = Gtk.Box(spacing=14, css_classes=["ui-card"])
        card.append(Gtk.Image(icon_name="network-server-symbolic", pixel_size=32))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=tr("kn_official") if s.kind == "system" else s.title, xalign=0,
                             css_classes=["heading"]))
        cls = {"ppa": "ui-badge-flatpak", "repo": "ui-badge-apt", "system": "ui-badge-system"}[s.kind]
        top.append(Gtk.Label(label=tr("kn_" + {"ppa": "ppa", "repo": "repo", "system": "system"}[s.kind]), css_classes=[cls]))
        if not s.enabled:
            top.append(Gtk.Label(label=tr("kn_off"), css_classes=["ui-badge-service"]))
        mid.append(top)
        mid.append(Gtk.Label(label=f"{s.fname}  ·  {s.uris[0] if s.uris else ''}", xalign=0, ellipsize=3,
                             css_classes=["dim-label"], tooltip_text="\n".join(s.uris)))
        card.append(mid)
        b = Gtk.Button(label=tr("kn_remove"), valign=Gtk.Align.CENTER, css_classes=["btn-std"],
                       sensitive=not s.protected)
        if s.protected:
            b.set_tooltip_text(tr("kn_src_protected"))
        else:
            b.connect("clicked", lambda *_: self._ask_source(s))
        card.append(b)
        return card

    # ---------- ядра ----------
    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _ask_kernels(self, ks):
        if not ks or self._busy:
            return
        pkgs = [p for k in ks for p in k.pkgs]
        self.win.set_status(tr("un_checking"))

        def work():
            names, ok = [], True
            try:
                names = ul.parse_remv(ul._run(ul.simulate_command(pkgs, True)))
                ok = bool(names)
            except ValueError:
                ok = False
            GLib.idle_add(self._confirm_kernels, ks, names, ok)
        threading.Thread(target=work, daemon=True).start()

    def _confirm_kernels(self, ks, names, ok):
        self.win.set_status("")
        if not ok:
            self._info(tr("kn_sim_fail"))
            return False
        extra = kl.extra_removals(names, ks)
        if extra:
            self._info(tr("kn_extra", l=", ".join(extra[:12])))
            return False
        try:
            script = kl.purge_script(ks)
        except ValueError as e:
            self._info(str(e))
            return False
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=460)
        box.append(Gtk.Label(label="\n".join(f"• {tr('kn_ver', v=k.version)}  ({human(k.size)})" for k in ks[:12]),
                             xalign=0, wrap=True))
        box.append(Gtk.Label(label=tr("kn_confirm_note", size=human(sum(k.size for k in ks))), xalign=0, wrap=True,
                             max_width_chars=60, css_classes=["dim-label"]))
        d = Adw.MessageDialog.new(self.win, tr("kn_confirm_title", n=len(ks)), "")
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("kn_remove"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._run(script, "kn_done", "kn_failed"))
        d.present()
        return False

    def _run(self, script, ok_key, fail_key):
        self._busy = True
        self._fill()

        def done(job):
            self._busy = False
            self.win.set_status(tr(ok_key) if job.state == DONE else tr(fail_key))
            self.reload()
        self.win.run_job(tr("kn_remove"), script, root=True, on_done=done)

    # ---------- источники ----------
    def _ask_source(self, s):
        if self._busy:
            return
        try:
            script = kl.source_script(s.fname)
        except ValueError as e:
            self._info(str(e))
            return
        d = Adw.MessageDialog.new(self.win, tr("kn_src_title", name=s.title),
                                  tr("kn_src_note", dir=kl.BACKUP_DIR))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("kn_remove"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._run(script, "kn_src_done", "kn_src_failed"))
        d.present()
