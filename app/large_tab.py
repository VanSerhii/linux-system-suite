# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Большие файлы»: поиск тяжёлых файлов, категории-фильтры, перенос и отправка в Корзину с подтверждением."""
from __future__ import annotations

import os
import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

from core import large_logic as ll
from core import units
from core.disk_model import human

from .i18n import tr
from .widgets import pic
from .location import describe
from .thumbs import open_file
from .window import Tab

SIZES = [(100, 100 * 1024), (500, 500 * 1024), (1024, 1024 * 1024), (5120, 5 * 1024 * 1024)]   # (МБ, килобайт для подписи)


class LargeTab(Tab):
    key = "tab_large"
    icon = "system-search-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.root = os.path.expanduser("~")
        self.min_idx = 0
        self.items = []
        self.cat = "all"
        self.ext = ""
        self.checked = set()
        self._stop = False
        self._scanning = False
        self._busy = False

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
        self._refresh()

    def status(self):
        return ""

    def _short(self, p):
        h = os.path.expanduser("~")
        return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p

    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=20, margin_bottom=16,
                       margin_start=28, margin_end=28, vexpand=True)
        hero = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_large", 120, 84))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True, valign=Gtk.Align.CENTER)
        left.append(Gtk.Label(label=tr("lg_title"), xalign=0, css_classes=["title-2"]))
        left.append(Gtk.Label(label=tr("lg_sub"), xalign=0, wrap=True, max_width_chars=70, css_classes=["dim-label"]))
        row = Gtk.Box(spacing=10, margin_top=6)
        row.append(Gtk.Label(label=tr("lg_where") + ":", css_classes=["dim-label"]))
        self.where_lbl = Gtk.Label(label=describe(self.root), css_classes=["heading"], tooltip_text=self.root)
        row.append(self.where_lbl)
        b_home = Gtk.Button(label=tr("lg_home"), css_classes=["btn-std"])
        b_home.connect("clicked", lambda *_: self._set_root(os.path.expanduser("~")))
        b_pick = Gtk.Button(label=tr("lg_pick"), css_classes=["btn-std"])
        b_pick.connect("clicked", lambda *_: self._pick_root())
        row.append(b_home)
        row.append(b_pick)
        row.append(Gtk.Label(label=tr("lg_min") + ":", css_classes=["dim-label"], margin_start=10))
        self.min_dd = Gtk.DropDown.new_from_strings([units.label(x[1]) for x in SIZES])
        self.min_dd.set_selected(self.min_idx)
        self.min_dd.connect("notify::selected", lambda d, _p: setattr(self, "min_idx", d.get_selected()))
        row.append(self.min_dd)
        left.append(row)
        hero.append(left)
        self.btn_scan = Gtk.Button(label=tr("lg_scan"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
        self.btn_scan.connect("clicked", lambda *_: self._toggle_scan())
        hero.append(self.btn_scan)
        page.append(hero)

        cats = Gtk.Box(spacing=10, homogeneous=True)
        self._cat_w = {}
        for c in ll.CATS:
            b = Gtk.Button(css_classes=["lg-cat"])
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            inner.append(Gtk.Label(label=tr("lg_c_" + c), xalign=0, css_classes=["dim-label"]))
            size = Gtk.Label(label="—", xalign=0, css_classes=["lg-cat-size"])
            cnt = Gtk.Label(label="", xalign=0, css_classes=["dim-label"])
            inner.append(size)
            inner.append(cnt)
            b.set_child(inner)
            b.connect("clicked", lambda _b, cc=c: self._set_cat(cc))
            cats.append(b)
            self._cat_w[c] = (b, size, cnt)
        page.append(cats)

        bar = Gtk.Box(spacing=10)
        self.fmt_dd = Gtk.DropDown.new_from_strings([tr("lg_fmt_all")])
        self.fmt_dd.connect("notify::selected", self._on_fmt)
        bar.append(self.fmt_dd)
        b_sa = Gtk.Button(label=tr("lg_sel_all"), css_classes=["btn-std"])
        b_sa.connect("clicked", lambda *_: self._select(True))
        b_sn = Gtk.Button(label=tr("lg_sel_none"), css_classes=["btn-std"])
        b_sn.connect("clicked", lambda *_: self._select(False))
        bar.append(b_sa)
        bar.append(b_sn)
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
        self.btn_move = Gtk.Button(label=tr("lg_move"), css_classes=["btn-std"])
        self.btn_move.connect("clicked", lambda *_: self._ask_move([f for f in self.items if f.path in self.checked]))
        self.btn_trash = Gtk.Button(label=tr("lg_trash"), css_classes=["btn-danger"])
        self.btn_trash.connect("clicked", lambda *_: self._ask_trash([f for f in self.items if f.path in self.checked]))
        act.append(self.btn_move)
        act.append(self.btn_trash)
        page.append(act)
        self._host.append(page)
        self._refresh()

    # ---------- выбор места / скан ----------
    def _set_root(self, p):
        self.root = p
        self.where_lbl.set_label(describe(p))
        self.where_lbl.set_tooltip_text(p)

    def scan_here(self, path):
        """Вызывается из других вкладок: искать большие файлы в этой папке."""
        self._set_root(path)
        if not self._scanning:
            self._toggle_scan()

    def _pick_root(self):
        dlg = Gtk.FileDialog(title=tr("lg_pick"))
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
        self._scanning = True
        self._stop = False
        self.btn_scan.set_label(tr("lg_stop"))
        self.items, self.checked = [], set()
        root, minsz = self.root, SIZES[self.min_idx][0] * ll.MB
        gen = id(object())
        self._gen = gen
        last = [0.0]

        def prog(n):
            if time.time() - last[0] > 0.4:
                last[0] = time.time()
                GLib.idle_add(lambda: self.info_lbl.set_label(tr("lg_scanning", n=n)) or False)

        def work():
            res = ll.scan(root, minsz, stop=lambda: self._stop, progress=prog)
            GLib.idle_add(self._scan_done, res, gen)
        threading.Thread(target=work, daemon=True).start()
        self._refresh()

    def _scan_done(self, res, gen):
        if gen != self._gen:
            return False
        self._scanning = False
        self.items = res
        self.btn_scan.set_label(tr("lg_scan"))
        self.cat, self.ext = "all", ""
        self._rebuild_formats()
        self._refresh()
        return False

    # ---------- отображение ----------
    def _rebuild_formats(self):
        exts = ll.extensions(self.items)
        self._exts = [""] + exts
        self.fmt_dd.set_model(Gtk.StringList.new([tr("lg_fmt_all")] + exts))

    def _on_fmt(self, dd, _p):
        i = dd.get_selected()
        exts = getattr(self, "_exts", [""])
        new = exts[i] if 0 <= i < len(exts) else ""
        if new != self.ext:
            self.ext = new
            self._refresh()

    def _set_cat(self, c):
        self.cat = c
        self._refresh()

    def _select(self, on):
        self.checked = {f.path for f in self._visible()} if on else set()
        self._refresh()

    def _visible(self):
        return ll.filter_items(self.items, self.cat, self.ext)

    def _refresh(self):
        s = ll.summarize(self.items)
        for c, (b, size, cnt) in self._cat_w.items():
            n, sz = s[c]
            size.set_label(human(sz) if n else "—")
            cnt.set_label(f"{n}")
            (b.add_css_class if c == self.cat else b.remove_css_class)("lg-cat-on")
        vis = self._visible()
        lb = self.listbox
        ch = lb.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            lb.remove(ch)
            ch = nxt
        if self._scanning:
            pass
        elif not vis:
            lb.append(Gtk.Label(label=tr("lg_none"), css_classes=["empty-state"], margin_top=40))
            self.info_lbl.set_label("")
        else:
            self.info_lbl.set_label(tr("lg_found", n=len(vis), size=human(sum(f.size for f in vis))))
            for f in vis[:300]:
                lb.append(self._row(f))
        chosen = [f for f in self.items if f.path in self.checked]
        self.sel_lbl.set_label(tr("lg_selected", n=len(chosen), size=human(sum(f.size for f in chosen))))
        for b in (self.btn_move, self.btn_trash):
            b.set_sensitive(bool(chosen) and not self._busy)

    PREFER = {"vm": "drive-harddisk", "iso": "media-optical", "archive": "package-x-generic",
              "package": "system-software-install"}

    def _icon(self, f):
        """Крупный цветной значок по типу файла: тема системы по MIME, запасной - по категории."""
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        ct, _unc = Gio.content_type_guess(f.name, None)
        img = None
        if f.cats and f.cats[0] in self.PREFER and theme.has_icon(self.PREFER[f.cats[0]]):
            img = Gtk.Image(icon_name=self.PREFER[f.cats[0]])
        else:
            gi = Gio.content_type_get_icon(ct)
            names = gi.get_names() if hasattr(gi, "get_names") else []
            for n in names:
                if theme.has_icon(n):
                    img = Gtk.Image(icon_name=n)
                    break
        if img is None:
            img = Gtk.Image(icon_name="text-x-generic")
        img.set_pixel_size(40)
        img.add_css_class("lg-icon")
        return img

    def _row(self, f):
        card = Gtk.Box(spacing=12, css_classes=["ui-card"])
        chk = Gtk.CheckButton(active=f.path in self.checked, valign=Gtk.Align.CENTER)

        def tg(c, p=f.path):
            (self.checked.add if c.get_active() else self.checked.discard)(p)
            self._update_sel()
        chk.connect("toggled", tg)
        card.append(chk)
        card.append(self._icon(f))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=f.name, xalign=0, ellipsize=3, css_classes=["heading"]))
        for c in f.cats:
            top.append(Gtk.Label(label=tr("lg_c_" + c), css_classes=["ui-badge-system"]))
        mid.append(top)
        when = time.strftime("%d.%m.%Y", time.localtime(f.mtime))
        mid.append(Gtk.Label(label=f"{self._short(f.folder)}  ·  {when}", xalign=0, ellipsize=3,
                             css_classes=["dim-label"], tooltip_text=f.path))
        card.append(mid)
        card.append(Gtk.Label(label=human(f.size), css_classes=["lg-cat-size"]))
        b_f = Gtk.Button(label=tr("lg_folder"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
        b_f.connect("clicked", lambda *_: open_file(f.folder))
        b_r = Gtk.Button(label=tr("lg_remove"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
        b_r.connect("clicked", lambda *_: self._ask_trash([f]))
        card.append(b_f)
        card.append(b_r)
        return card

    def _update_sel(self):
        chosen = [f for f in self.items if f.path in self.checked]
        self.sel_lbl.set_label(tr("lg_selected", n=len(chosen), size=human(sum(f.size for f in chosen))))
        for b in (self.btn_move, self.btn_trash):
            b.set_sensitive(bool(chosen) and not self._busy)

    # ---------- действия ----------
    def _list_box(self, files):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        txt = "\n".join("• " + f"{f.name}  ({human(f.size)})" for f in files[:12])
        if len(files) > 12:
            txt += "\n" + tr("lg_more", n=len(files) - 12)
        box.append(Gtk.Label(label=txt, xalign=0, wrap=True, max_width_chars=60))
        return box

    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _ask_trash(self, files):
        if not files or self._busy:
            return
        total = human(sum(f.size for f in files))
        box = self._list_box(files)
        box.append(Gtk.Label(label=tr("lg_trash_note"), xalign=0, wrap=True, max_width_chars=60, css_classes=["dim-label"]))
        d = Adw.MessageDialog.new(self.win, tr("lg_trash_title", n=len(files), size=total), "")
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("lg_trash_btn"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._do_trash(files))
        d.present()

    def _do_trash(self, files):
        ok, bad = [], []
        for f in files:
            why = ll.is_safe_target(f.path)
            if why:
                bad.append((f, tr("lg_why_" + why)))
                continue
            try:
                Gio.File.new_for_path(f.path).trash(None)
                ok.append(f)
            except GLib.Error as e:
                bad.append((f, e.message))
        self._after(ok, bad, "lg_done_trash")

    def _ask_move(self, files):
        if not files or self._busy:
            return
        dlg = Gtk.FileDialog(title=tr("lg_move_title", n=len(files)))
        dlg.set_initial_folder(Gio.File.new_for_path(os.path.expanduser("~")))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self._confirm_move(files, f.get_path())
        dlg.select_folder(self.win, None, done)

    def _confirm_move(self, files, dest):
        box = self._list_box(files)
        box.append(Gtk.Label(label=tr("lg_move_note"), xalign=0, wrap=True, max_width_chars=60, css_classes=["dim-label"]))
        d = Adw.MessageDialog.new(self.win, tr("lg_move_confirm", n=len(files), size=human(sum(f.size for f in files)),
                                               dest=self._short(dest)), "")
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("lg_move_btn"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._do_move(files, dest))
        d.present()

    def _do_move(self, files, dest):
        self._busy = True
        self.win.set_status(tr("lg_move_btn") + "…")
        self._update_sel()

        def work():
            ok, bad = [], []
            for f in files:
                try:
                    ll.move_file(f.path, dest)
                    ok.append(f)
                except ValueError as e:
                    bad.append((f, tr("lg_why_" + str(e))))
                except OSError as e:
                    bad.append((f, str(e)))
            GLib.idle_add(self._after, ok, bad, "lg_done_move")
        threading.Thread(target=work, daemon=True).start()

    def _after(self, ok, bad, key):
        self._busy = False
        gone = {f.path for f in ok}
        self.items = [f for f in self.items if f.path not in gone]
        self.checked -= gone
        self._rebuild_formats()
        self.ext = ""
        self._refresh()
        msg = tr(key, n=len(ok))
        self.win.set_status(msg)
        if bad:
            lines = "\n".join(f"• {f.name}: {why}" for f, why in bad[:10])
            self._info(msg + "\n" + tr("lg_failed", n=len(bad)) + "\n" + lines)
        return False
