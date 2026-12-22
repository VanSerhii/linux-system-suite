# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Дубликаты файлов»: поиск одинаковых файлов, выбор лишних копий, отправка в Корзину."""
from __future__ import annotations

import os
import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

from core import dups_logic as dl
from core import units
from core.disk_model import human

from .i18n import tr
from .widgets import pic
from .location import describe
from .scanprogress import ScanProgress
from .thumbs import open_file, thumb_button
from .window import Tab

SIZES = [(10 * 1024, 10), (100 * 1024, 100), (1024 * 1024, 1024), (10 * 1024 * 1024, 10 * 1024),
         (100 * 1024 * 1024, 100 * 1024)]          # (байт, килобайт для подписи)
TYPE_KEYS = ["all", "photo", "video", "audio", "doc", "archive"]
MAX_GROUPS = 200


class DupsTab(Tab):
    key = "tab_dups"
    icon = "edit-copy-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.root = os.path.expanduser("~")
        self.min_idx = 1
        self.type_idx = 0
        self.groups = []
        self.checked = set()
        self._open = set()
        self._scanning = False
        self._stop = False
        self._busy = False
        self._gen = 0
        self._searched = False

    # ---------- построение ----------
    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        return self._host

    def retranslate(self):
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()

    def status(self):
        return ""

    def _short(self, p):
        h = os.path.expanduser("~")
        return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p

    def _where_text(self):
        return describe(self.root)

    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=20, margin_bottom=16,
                       margin_start=28, margin_end=28, vexpand=True)
        hero = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_dups", 120, 84))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True, valign=Gtk.Align.CENTER)
        left.append(Gtk.Label(label=tr("dp_title"), xalign=0, css_classes=["title-2"]))
        left.append(Gtk.Label(label=tr("dp_sub"), xalign=0, wrap=True, max_width_chars=80, css_classes=["dim-label"]))
        row = Gtk.Box(spacing=10, margin_top=6)
        row.append(Gtk.Label(label=tr("dp_where") + ":", css_classes=["dim-label"]))
        self.where_lbl = Gtk.Label(label=self._where_text(), css_classes=["heading"], tooltip_text=self.root)
        row.append(self.where_lbl)
        b_home = Gtk.Button(label=tr("dp_home"), css_classes=["btn-std"])
        b_home.connect("clicked", lambda *_: self._set_root(os.path.expanduser("~")))
        b_pick = Gtk.Button(label=tr("dp_pick"), css_classes=["btn-std"])
        b_pick.connect("clicked", lambda *_: self._pick_root())
        row.append(b_home)
        row.append(b_pick)
        left.append(row)
        row2 = Gtk.Box(spacing=10)
        row2.append(Gtk.Label(label=tr("dp_type") + ":", css_classes=["dim-label"]))
        self.type_dd = Gtk.DropDown.new_from_strings([tr("dp_type_" + k) for k in TYPE_KEYS])
        self.type_dd.set_selected(self.type_idx)
        self.type_dd.connect("notify::selected", lambda d, _p: setattr(self, "type_idx", d.get_selected()))
        row2.append(self.type_dd)
        row2.append(Gtk.Label(label=tr("dp_min") + ":", css_classes=["dim-label"], margin_start=10))
        self.min_dd = Gtk.DropDown.new_from_strings([units.label(x[1]) for x in SIZES])
        self.min_dd.set_selected(self.min_idx)
        self.min_dd.connect("notify::selected", lambda d, _p: setattr(self, "min_idx", d.get_selected()))
        row2.append(self.min_dd)
        left.append(row2)
        left.append(Gtk.Label(label=tr("dp_hidden_note"), xalign=0, css_classes=["dim-label"]))
        hero.append(left)
        self.btn_scan = Gtk.Button(label=tr("dp_scan"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
        self.btn_scan.connect("clicked", lambda *_: self._toggle_scan())
        hero.append(self.btn_scan)
        page.append(hero)

        self.progress = ScanProgress()
        self.progress.set_visible(self._scanning)
        page.append(self.progress)

        bar = Gtk.Box(spacing=10)
        b1 = Gtk.Button(label=tr("dp_auto_old"), css_classes=["btn-std"])
        b1.connect("clicked", lambda *_: self._auto("oldest"))
        b2 = Gtk.Button(label=tr("dp_auto_new"), css_classes=["btn-std"])
        b2.connect("clicked", lambda *_: self._auto("newest"))
        b3 = Gtk.Button(label=tr("dp_clear"), css_classes=["btn-std"])
        b3.connect("clicked", lambda *_: self._clear_checks())
        for b in (b1, b2, b3):
            bar.append(b)
        self.info_lbl = Gtk.Label(label="", hexpand=True, xalign=1, css_classes=["dim-label"])
        bar.append(self.info_lbl)
        page.append(bar)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(self.listbox)
        page.append(sc)

        act = Gtk.Box(spacing=12, css_classes=["ui-actions"])
        self.sel_lbl = Gtk.Label(label="", xalign=0, hexpand=True)
        act.append(self.sel_lbl)
        self.btn_trash = Gtk.Button(label=tr("dp_trash"), css_classes=["btn-danger"])
        self.btn_trash.connect("clicked", lambda *_: self._ask_trash())
        act.append(self.btn_trash)
        page.append(act)
        self._host.append(page)
        self._refresh()

    # ---------- поиск ----------
    def _set_root(self, p):
        self.root = p
        self.where_lbl.set_label(self._where_text())
        self.where_lbl.set_tooltip_text(p)

    def _pick_root(self):
        dlg = Gtk.FileDialog(title=tr("dp_pick"))
        dlg.set_initial_folder(Gio.File.new_for_path(self.root if os.path.isdir(self.root) else "/"))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self._set_root(f.get_path())
        dlg.select_folder(self.win, None, done)

    def _toggle_scan(self):
        if self._scanning:
            self._stop = True
            return
        self._scanning, self._stop, self._searched = True, False, True
        self.btn_scan.set_label(tr("dp_stop"))
        self.groups, self.checked = [], set()
        self._gen += 1
        gen, root, minsz = self._gen, self.root, SIZES[self.min_idx][0]
        tkey = TYPE_KEYS[self.type_idx]
        exts = dl.TYPES.get(tkey)
        last = [0.0]

        self.progress.start()
        self.progress.update("scan", 1, 3, tr("dp_st_scan"), 0, 0, "")
        step = {"scan": 1, "compare": 2, "verify": 3}

        def prog(phase, i, n):
            if time.time() - last[0] < 0.25:
                return
            last[0] = time.time()
            counts = tr("dp_cnt_scan", n=i) if phase == "scan" else tr("dp_cnt_i", i=i, n=n)
            GLib.idle_add(lambda: self.progress.update(phase, step[phase], 3, tr("dp_st_" + phase),
                                                       i if phase != "scan" else 0, n if phase != "scan" else 0,
                                                       counts) or False)

        def work():
            res = dl.find_duplicates(root, minsz, True, lambda: self._stop, prog, exts)
            GLib.idle_add(self._scan_done, res, gen)
        threading.Thread(target=work, daemon=True).start()
        self._refresh()

    def _scan_done(self, res, gen):
        if gen != self._gen:
            return False
        self._scanning = False
        self.progress.finish()
        self.groups = res
        self.btn_scan.set_label(tr("dp_scan"))
        self._refresh()
        return False

    # ---------- отметки ----------
    def _auto(self, keep):
        self.checked = {p for g in self.groups for p in dl.suggest_delete(g, keep)}
        self._refresh()

    def _clear_checks(self):
        self.checked = set()
        self._refresh()

    # ---------- отображение ----------
    def _chosen(self):
        return [f for g in self.groups for f in g.files if f.path in self.checked]

    def _update_sel(self):
        ch = self._chosen()
        self.sel_lbl.set_label(tr("dp_selected", n=len(ch), size=human(sum(f.size for f in ch))))
        self.btn_trash.set_sensitive(bool(ch) and not self._busy)

    def _refresh(self):
        lb = self.listbox
        c = lb.get_first_child()
        while c is not None:
            nxt = c.get_next_sibling()
            lb.remove(c)
            c = nxt
        if self._scanning:
            pass
        elif not self.groups:
            lb.append(Gtk.Label(label=tr("dp_none") if self._searched else tr("dp_start"),
                                css_classes=["empty-state"], margin_top=40))
            self.info_lbl.set_label("")
        else:
            self.info_lbl.set_label(tr("dp_found", g=len(self.groups), size=human(sum(g.wasted for g in self.groups))))
            for g in self.groups[:MAX_GROUPS]:
                lb.append(self._group_row(g))
            if len(self.groups) > MAX_GROUPS:
                lb.append(Gtk.Label(label=tr("dp_more", n=len(self.groups) - MAX_GROUPS), css_classes=["dim-label"]))
        self._update_sel()

    def _icon(self, name):
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        ct, _u = Gio.content_type_guess(name, None)
        gi = Gio.content_type_get_icon(ct)
        for n in (gi.get_names() if hasattr(gi, "get_names") else []):
            if theme.has_icon(n):
                return Gtk.Image(icon_name=n, pixel_size=40)
        return Gtk.Image(icon_name="text-x-generic", pixel_size=40)

    def _group_row(self, g):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["ui-card"])
        head = Gtk.Box(spacing=14)
        head.append(thumb_button(g.files[0].path, 64, tr("dp_open_tip")))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=g.files[0].name, xalign=0, ellipsize=3, css_classes=["heading"]))
        mid.append(Gtk.Label(label=tr("dp_group", n=len(g.files), size=human(g.size)) + "  ·  " +
                             tr("dp_waste", size=human(g.wasted)), xalign=0, css_classes=["dim-label"]))
        head.append(mid)
        key = g.digest
        opened = key in self._open
        rev = Gtk.Revealer(reveal_child=opened, transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        if opened:
            rev.set_child(self._files_box(g))
        chev = Gtk.Button(icon_name="pan-up-symbolic" if opened else "pan-down-symbolic", valign=Gtk.Align.CENTER,
                          css_classes=["pr-chevron"], tooltip_text=tr("dp_collapse" if opened else "dp_expand"))

        def toggle(_b):
            on = not rev.get_reveal_child()
            if on and rev.get_child() is None:
                rev.set_child(self._files_box(g))
            rev.set_reveal_child(on)
            (self._open.add if on else self._open.discard)(key)
            chev.set_icon_name("pan-up-symbolic" if on else "pan-down-symbolic")
            chev.set_tooltip_text(tr("dp_collapse" if on else "dp_expand"))
        chev.connect("clicked", toggle)
        head.append(chev)
        wrap.append(head)
        wrap.append(rev)
        return wrap

    def _files_box(self, g):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["pr-sub"], margin_start=54)
        for f in g.files:
            r = Gtk.Box(spacing=10)
            chk = Gtk.CheckButton(active=f.path in self.checked, valign=Gtk.Align.CENTER)
            chk.connect("toggled", lambda c, g=g, f=f: self._on_check_safe(g, f, c))
            r.append(chk)
            r.append(thumb_button(f.path, 48, tr("dp_open_tip")))
            txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
            txt.append(Gtk.Label(label=f.name, xalign=0, ellipsize=3))
            txt.append(Gtk.Label(label=f"{self._short(f.folder)}  ·  {time.strftime('%d.%m.%Y', time.localtime(f.mtime))}",
                                 xalign=0, ellipsize=3, css_classes=["dim-label"], tooltip_text=f.path))
            r.append(txt)
            b = Gtk.Button(label=tr("dp_folder"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda *_, f=f: open_file(f.folder))
            r.append(b)
            box.append(r)
        return box

    def _on_check_safe(self, g, f, chk):
        if getattr(chk, "_reverting", False):
            return
        if chk.get_active():
            if dl.selection_error([g], self.checked | {f.path}):
                chk._reverting = True
                chk.set_active(False)
                chk._reverting = False
                self.win.set_status(tr("dp_keep_one"))
                return
            self.checked.add(f.path)
        else:
            self.checked.discard(f.path)
        self._update_sel()

    # ---------- удаление ----------
    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _ask_trash(self):
        files = self._chosen()
        if not files or self._busy:
            return
        if dl.selection_error(self.groups, self.checked):
            self._info(tr("dp_keep_one"))
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=480)
        txt = "\n".join("• " + f"{self._short(f.path)}  ({human(f.size)})" for f in files[:12])
        if len(files) > 12:
            txt += "\n" + tr("dp_more", n=len(files) - 12)
        box.append(Gtk.Label(label=txt, xalign=0, wrap=True, max_width_chars=70))
        box.append(Gtk.Label(label=tr("dp_ask_note"), xalign=0, wrap=True, max_width_chars=60, css_classes=["dim-label"]))
        d = Adw.MessageDialog.new(self.win, tr("dp_ask_title", n=len(files), size=human(sum(f.size for f in files))), "")
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("dp_ask_btn"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._do_trash(files))
        d.present()

    def _do_trash(self, files):
        deleting = {f.path for f in files}
        ok, bad = [], []
        by_path = {f.path: g for g in self.groups for f in g.files}
        for f in files:
            g = by_path[f.path]
            why = dl.refusal(f.path)
            if why:
                bad.append((f, tr("dp_why_" + why)))
                continue
            if not dl.still_same(f):
                bad.append((f, tr("dp_why_changed")))
                continue
            if not dl.surviving_copy(g, deleting):
                bad.append((f, tr("dp_why_last")))
                continue
            try:
                Gio.File.new_for_path(f.path).trash(None)
                ok.append(f)
                deleting.discard(f.path)
                g.files = [x for x in g.files if x.path != f.path]
            except GLib.Error as e:
                bad.append((f, e.message))
        gone = {f.path for f in ok}
        self.checked -= gone
        self.groups = [g for g in self.groups if len(g.files) > 1]
        self._refresh()
        self.win.set_status(tr("dp_done", n=len(ok)))
        if bad:
            lines = "\n".join(f"• {f.name}: {why}" for f, why in bad[:10])
            self._info(tr("dp_done", n=len(ok)) + "\n" + tr("dp_failed", n=len(bad)) + "\n" + lines)
