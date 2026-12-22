# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Анализатор дисков»: карточки дисков, заход в папки, самые тяжёлые сверху, удаление только в Корзину."""
from __future__ import annotations

import os
import subprocess
import threading

from gi.repository import Adw, Gio, GLib, Gtk

from core import analyze_logic as al
from core.disk_model import human
from core import friendly as fr
from core.fsinfo import is_readonly_fs

from . import diskops
from .i18n import tr
from .widgets import pic
from .runner import DONE
from .thumbs import open_file
from .window import Tab

MAX_ROWS = 80


class AnalyzeTab(Tab):
    key = "tab_disk"
    icon = "drive-harddisk-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.disks = []
        self.unmounted = []
        self.groups = []
        self._sel_group = None
        self.base = None          # корень выбранного диска
        self.cur = None           # текущая папка
        self.sizes = {}           # path -> size
        self._gen = 0
        self._cards = {}

    # ---------- построение ----------
    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        GLib.idle_add(self._load_disks)
        return self._host

    # ---------- результаты в отдельном окне ----------
    def _toggle_window(self):
        if self._popwin is not None:
            self._popwin.close()
            return
        win = Adw.Window(title=tr("an_pop_title"), transient_for=self.win, modal=False)
        win.set_default_size(1000, 760)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self._page.remove(self.res_box)
        self._page.append(self._ph)
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=10, margin_bottom=12, margin_start=16,
                       margin_end=16, vexpand=True)
        wrap.append(self.res_box)
        tv.set_content(wrap)
        win.set_content(tv)
        win.connect("close-request", lambda *_: self._pop_in())
        self._popwin = win
        self.btn_win.set_label(tr("an_pop_in"))
        win.present()

    def _pop_in(self):
        win, self._popwin = self._popwin, None
        if win is None:
            return False
        wrap = win.get_content().get_content()
        wrap.remove(self.res_box)
        self._page.remove(self._ph)
        self._page.append(self.res_box)
        self.btn_win.set_label(tr("an_pop_out"))
        return False

    def retranslate(self):
        if self._popwin is not None:
            self._popwin.close()
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()
        self._load_disks()

    def status(self):
        return ""

    def on_disks_changed(self):
        self._load_disks()
        # если открытый диск отключили - возвращаемся к выбору
        if self.base and not os.path.isdir(self.base):
            self.base = self.cur = None
            self._sel_key = None
            self._gen += 1
            self._fill_cards()
            self._show_pick()

    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=20, margin_bottom=16,
                       margin_start=28, margin_end=28, vexpand=True)
        outer = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        outer.append(pic("pic_space", 120, 84))
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        hero.append(Gtk.Label(label=tr("an_title"), xalign=0, css_classes=["title-2"]))
        hero.append(Gtk.Label(label=tr("an_sub"), xalign=0, wrap=True, max_width_chars=90, css_classes=["dim-label"]))
        outer.append(hero)
        page.append(outer)

        # ряды карточек - обычные горизонтальные боксы с прокруткой (FlowBox с переносом строк мог «зависать» при раскладке)
        self.cards_box = Gtk.Box(spacing=10, homogeneous=True)
        page.append(self._hscroll(self.cards_box))
        self.parts_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        self.parts_wrap.append(Gtk.Label(label=tr("an_parts_title"), xalign=0, css_classes=["heading"]))
        # разделы - сетка в 3 колонки (без переноса и без прокрутки: все разделы видны сразу)
        self.parts_box = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self.parts_wrap.append(self.parts_box)
        page.append(self.parts_wrap)

        nav = Gtk.Box(spacing=6)
        self.btn_up = Gtk.Button(label="←  " + tr("an_up"), css_classes=["btn-std"])
        self.btn_up.connect("clicked", lambda *_: self._go_up())
        nav.append(self.btn_up)
        self.crumb_box = Gtk.Box(spacing=0, hexpand=True, valign=Gtk.Align.CENTER, margin_start=8)
        nav.append(self.crumb_box)
        self.btn_big = Gtk.Button(label=tr("an_big_here"), css_classes=["btn-accent"])
        self.btn_big.connect("clicked", lambda *_: self._to_large())
        nav.append(self.btn_big)
        self.btn_re = Gtk.Button(label=tr("an_refresh"), css_classes=["btn-std"])
        self.btn_re.connect("clicked", lambda *_: self._analyze(self.cur) if self.cur else None)
        nav.append(self.btn_re)
        self.btn_win = Gtk.Button(label=tr("an_pop_out"), css_classes=["btn-std"])
        self.btn_win.connect("clicked", lambda *_: self._toggle_window())
        nav.append(self.btn_win)
        # блок результатов (кнопки пути, итог и список) можно вынести в отдельное окно целиком
        self.res_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True)
        self.res_box.append(nav)
        self.total_lbl = Gtk.Label(label="", xalign=0, css_classes=["dim-label"])
        self.res_box.append(self.total_lbl)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(self.listbox)
        self.res_box.append(sc)
        self._page = page
        self._popwin = None
        self._ph = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, vexpand=True, valign=Gtk.Align.CENTER)
        self._ph.append(Gtk.Label(label=tr("an_pop_ph"), css_classes=["empty-state"]))
        pb = Gtk.Button(label=tr("an_pop_in"), css_classes=["btn-accent"], halign=Gtk.Align.CENTER)
        pb.connect("clicked", lambda *_: self._toggle_window())
        self._ph.append(pb)
        page.append(self.res_box)
        self._host.append(page)
        self._show_pick()

    # ---------- диски ----------
    def _load_disks(self):
        try:
            mounts = open("/proc/self/mounts", encoding="utf-8", errors="replace").read()
        except OSError:
            mounts = ""
        info = {}
        try:
            r = subprocess.run(["lsblk", "-Jlb", "-o", al.LSBLK_UNMOUNTED], capture_output=True, text=True, timeout=10)
            info = al.parse_lsblk(r.stdout)
            self.unmounted = al.parse_unmounted(r.stdout)
        except (OSError, subprocess.SubprocessError):
            self.unmounted = []
        self.disks = al.list_disks(mounts, None, info=info)
        self._fill_cards()
        return False

    @staticmethod
    def _hscroll(child):
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                  propagate_natural_height=True, child=child)

    def _clear(self, widget):
        ch = widget.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            widget.remove(ch)
            ch = nxt

    def _fill_cards(self):
        """Верхний ряд: домашняя папка и физические диски. Под ним - разделы выбранного диска."""
        fb = self.cards_box
        while (c := fb.get_first_child()) is not None:
            fb.remove(c)
        self._cards = {}
        self.groups = al.group_by_disk(self.disks, self.unmounted, bool(os.environ.get("SUITE_SHOW_LOOP")))
        home = os.path.expanduser("~")
        try:
            u = os.statvfs(home)
        except OSError:
            u = None
        # домашняя папка
        b = Gtk.Button(css_classes=["an-disk"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Image(icon_name="user-home-symbolic", pixel_size=26))
        top.append(Gtk.Label(label=tr("an_home"), xalign=0, ellipsize=3, hexpand=True, css_classes=["heading"]))
        box.append(top)
        box.append(Gtk.Label(label=tr("an_home_sub"), xalign=0, css_classes=["heading"]))
        if u is not None:
            box.append(Gtk.Label(label=tr("an_free", free=human(u.f_bavail * u.f_frsize), total=human(u.f_blocks * u.f_frsize)),
                                 xalign=0, css_classes=["dim-label"]))
        b.set_child(box)
        b.connect("clicked", lambda _b: self._pick_home(home))
        if getattr(self, "_sel_key", None) == "home":
            b.add_css_class("an-disk-on")
        fb.append(b)
        self._cards["home"] = b
        # физические диски
        for g in self.groups:
            btn = self._group_card(g)
            fb.append(btn)
            self._cards["g:" + g.path] = btn
        self._fill_parts_row()

    def _group_card(self, g):
        b = Gtk.Button(css_classes=["an-disk"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=26))
        top.append(Gtk.Label(label=g.title, xalign=0, ellipsize=3, hexpand=True, css_classes=["heading"]))
        if g.system:
            top.append(Gtk.Label(label=tr("an_system"), css_classes=["ui-badge-system"]))
        box.append(top)
        hw = " · ".join(x for x in (g.media, human(g.disk_size) if g.disk_size else "") if x)
        box.append(Gtk.Label(label=hw or g.path, xalign=0, ellipsize=3, tooltip_text=g.path, css_classes=["heading"]))
        mounted = sum(1 for i in g.items if i.mounted)
        box.append(Gtk.Label(label=tr("an_group_sub", n=len(g.items), m=mounted), xalign=0, css_classes=["dim-label"]))
        b.set_child(box)
        b.connect("clicked", lambda _b, x=g: self._pick_group(x))
        if g.path == getattr(self, "_sel_group", None):
            b.add_css_class("an-disk-on")
        return b

    def _pick_home(self, home):
        self._sel_group = None
        self._choose("home", home)
        self._fill_parts_row()

    def _pick_group(self, g):
        self._sel_group = g.path
        for k, b in self._cards.items():
            (b.add_css_class if k == "g:" + g.path else b.remove_css_class)("an-disk-on")
        self._fill_parts_row()
        mounted = [i for i in g.items if i.mounted]
        if len(mounted) == 1:                 # единственный подключённый раздел открываем сразу
            self._choose(mounted[0].target, mounted[0].target)
        elif not mounted:
            self._show_pick()

    def _fill_parts_row(self):
        box = self.parts_box
        while (c := box.get_first_child()) is not None:
            box.remove(c)
        g = next((x for x in getattr(self, "groups", []) if x.path == getattr(self, "_sel_group", None)), None)
        self.parts_wrap.set_visible(g is not None)
        if g is None:
            return
        for idx, it in enumerate(g.items):
            b = Gtk.Button(css_classes=["an-part"], tooltip_text=f"{it.dev} · {it.fstype}")
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            kind = fr.part_kind(it.fstype, it.size, it.system, it.macos)
            name = it.label or (tr("an_pn_" + kind) if kind != "other" else tr("an_part", dev=it.dev))
            if it.macos and it.fstype.startswith("fuse") and not it.label:
                name = tr("an_apfs_view", dev=it.dev)
            h = Gtk.Box(spacing=6)
            h.append(Gtk.Label(label=name, xalign=0, ellipsize=3, hexpand=True, css_classes=["heading"]))
            h.append(Gtk.Label(label=it.fstype, css_classes=["ui-badge-system"]))
            v.append(h)
            if it.mounted:
                sub = tr("an_free", free=human(max(0, it.size - int(it.size * it.percent / 100))), total=human(it.size)) \
                    if it.size else tr("an_nosize")
                v.append(Gtk.Label(label=sub, xalign=0, css_classes=["dim-label"]))
                if it.size > 0:
                    bar = Gtk.ProgressBar(fraction=min(1.0, it.percent / 100), css_classes=["an-bar"])
                    if it.percent >= 95:
                        bar.add_css_class("an-bar-full")
                    elif it.percent >= 85:
                        bar.add_css_class("an-bar-warn")
                    v.append(bar)
                if it.readonly or it.macos:
                    h.insert_child_after(Gtk.Label(label=tr("an_ro"), css_classes=["ui-badge-service"]), h.get_first_child())
                if it.size > 0 and it.percent >= 90:
                    v.append(Gtk.Label(label=tr("an_full_hint"), xalign=0, ellipsize=3, css_classes=["ui-badge-warn"],
                                       halign=Gtk.Align.START))
                if it.readonly and not it.macos:
                    v.append(Gtk.Label(label=tr("an_ro_hint"), xalign=0, ellipsize=3, tooltip_text=tr("an_ro_hint"),
                                       css_classes=["dim-label"]))
            else:
                v.append(Gtk.Label(label=tr("an_unm_state", size=human(it.size)), xalign=0, ellipsize=3, css_classes=["dim-label"]))
                v.append(Gtk.Label(label=tr("an_connect"), xalign=0, css_classes=["val-cyan"]))
            b.set_child(v)
            if it.target and it.target == getattr(self, "_sel_key", None):
                b.add_css_class("an-disk-on")
            b.connect("clicked", lambda _b, x=it: self._pick_part(x))
            box.attach(b, idx % 3, idx // 3, 1, 1)

    def _pick_part(self, it):
        if it.mounted:
            self._choose(it.target, it.target)
            self._fill_parts_row()
        elif it.unm is not None:
            self._mount_view(it.unm)

    def _mount_view(self, u):
        if u.macos:
            d = Adw.MessageDialog.new(self.win, None, tr("an_use_dm"))
            d.add_response("no", tr("btn_cancel"))
            d.add_response("go", tr("an_use_dm_btn"))
            d.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)
            d.connect("response", lambda _d, r: r == "go" and self.win.goto("tab_diskmgr"))
            d.present()
            return
        self.win.set_status(tr("an_mounting", dev=u.dev))
        self.win.run_job(tr("an_mount_job", dev=u.dev), f"udisksctl mount -b {u.path} -o ro", root=False, quiet=True,
                         on_done=lambda j, x=u: self._mounted_view(x, j))

    def _mounted_view(self, u, job):
        mp = diskops.parse_udisks_mount(job.tail) if job.state == DONE else ""
        if not mp:
            return self._info(tr("an_mount_fail", dev=u.dev, e="\n".join(job.tail[-4:])))
        self._load_disks()
        self.win._disks_event()
        self._choose(mp, mp)
        self._fill_parts_row()

    def _choose(self, key, path):
        for k, b in self._cards.items():
            if not k.startswith("g:"):
                (b.add_css_class if k == key else b.remove_css_class)("an-disk-on")
        self.base = path
        self._sel_key = key
        self._analyze(path)

    # ---------- навигация ----------
    def _show_pick(self):
        self._clear(self.listbox)
        self._clear(self.crumb_box)
        self.total_lbl.set_label("")
        self.btn_up.set_sensitive(False)
        self.btn_re.set_sensitive(False)
        self.btn_big.set_sensitive(False)
        self.listbox.append(Gtk.Label(label=tr("an_pick"), css_classes=["empty-state"], margin_top=40))

    def _to_large(self):
        t = self.win.tab("tab_large")
        if t is not None and self.cur:
            self.win.goto("tab_large")
            t.scan_here(self.cur)

    def _go_up(self):
        par = al.parent_within(self.cur, self.base) if self.cur and self.base else None
        if par:
            self._analyze(par)

    def _update_crumbs(self):
        self._clear(self.crumb_box)
        parts = al.crumbs(self.cur, self.base)
        home = os.path.expanduser("~")
        for i, (name, path) in enumerate(parts):
            if i:
                self.crumb_box.append(Gtk.Label(label="›", css_classes=["an-sep"]))
            label = (tr("an_home") if self.base == home else name.replace(home, "~", 1)) if i == 0 else name
            b = Gtk.Button(label=label, css_classes=["an-crumb"])
            b.connect("clicked", lambda _b, p=path: self._analyze(p))
            self.crumb_box.append(b)
        self.btn_up.set_sensitive(al.parent_within(self.cur, self.base) is not None)
        self.btn_re.set_sensitive(True)
        self.btn_big.set_sensitive(True)

    # ---------- анализ ----------
    def _analyze(self, path):
        if self._popwin is not None:
            self._popwin.present()
        self.cur = path
        self._gen += 1
        gen = self._gen
        self._update_crumbs()
        self._clear(self.listbox)
        self.total_lbl.set_label(tr("an_counting", i=0, n=0))

        def work():
            entries = al.list_entries(path)           # чтение папки - тоже в потоке: на «тяжёлом» диске оно может быть долгим
            if gen != self._gen:
                return
            if not entries:
                GLib.idle_add(self._empty, gen)
                return
            for i, e in enumerate(entries, 1):
                if gen != self._gen:
                    return
                e.size = al.tree_size(e.path, stop=lambda: gen != self._gen) if not e.link else 0
                if i % 3 == 0 or i == len(entries):
                    GLib.idle_add(self._progress, gen, i, len(entries))
            GLib.idle_add(self._done, gen, entries)
        threading.Thread(target=work, daemon=True).start()

    def _empty(self, gen):
        if gen == self._gen:
            self.total_lbl.set_label("")
            self._clear(self.listbox)
            self.listbox.append(Gtk.Label(label=tr("an_empty"), css_classes=["empty-state"], margin_top=40))
        return False

    def _progress(self, gen, i, n):
        if gen == self._gen:
            self.total_lbl.set_label(tr("an_counting", i=i, n=n))
        return False

    def _done(self, gen, entries):
        if gen != self._gen:
            return False
        entries.sort(key=lambda e: -e.size)
        total = sum(e.size for e in entries)
        self.total_lbl.set_label(tr("an_total", size=human(total)))
        self._clear(self.listbox)
        biggest = max((e.size for e in entries), default=0) or 1
        for e in entries[:MAX_ROWS]:
            self.listbox.append(self._row(e, biggest, total))
        if len(entries) > MAX_ROWS:
            self.listbox.append(Gtk.Label(label=tr("an_small", n=len(entries) - MAX_ROWS), css_classes=["dim-label"],
                                          margin_top=8))
        return False

    def _row(self, e, biggest, total):
        card = Gtk.Box(spacing=14, css_classes=["ui-card"])
        icon = "folder" if e.is_dir else ("emblem-symbolic-link" if e.link else "text-x-generic")
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        if not e.is_dir and not e.link:
            ct, _u = Gio.content_type_guess(e.name, None)
            for n in (Gio.content_type_get_icon(ct).get_names() if hasattr(Gio.content_type_get_icon(ct), "get_names") else []):
                if theme.has_icon(n):
                    icon = n
                    break
        if not theme.has_icon(icon):
            icon = "text-x-generic"
        card.append(Gtk.Image(icon_name=icon, pixel_size=36))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=e.name, xalign=0, ellipsize=3, css_classes=["heading"]))
        if e.link:
            top.append(Gtk.Label(label=tr("an_link"), css_classes=["ui-badge-service"]))
        badge, can_trash = fr.folder_badge(e.path, e.name, e.is_dir, os.path.dirname(e.path) == os.path.expanduser("~"))
        if badge:
            bcss = "ui-badge-warn" if badge == "system" else "ui-badge-system"
            top.append(Gtk.Label(label=tr("an_b_" + badge), css_classes=[bcss]))
        mid.append(top)
        bar = Gtk.ProgressBar(fraction=e.size / biggest, css_classes=["an-bar"])
        mid.append(bar)
        card.append(mid)
        pct = int(round(100 * e.size / total)) if total else 0
        sz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        sz.append(Gtk.Label(label=human(e.size), xalign=1, css_classes=["lg-cat-size"]))
        sz.append(Gtk.Label(label=f"{pct}%", xalign=1, css_classes=["dim-label"]))
        card.append(sz)
        if e.is_dir:
            b = Gtk.Button(label=tr("an_open"), valign=Gtk.Align.CENTER, css_classes=["btn-accent"])
            b.connect("clicked", lambda *_: self._analyze(e.path))
            card.append(b)
        b2 = Gtk.Button(label=tr("an_show"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
        b2.connect("clicked", lambda *_: self._show(e))
        card.append(b2)
        if can_trash and not e.link and not is_readonly_fs(e.path):          # на дисках «только чтение» (macOS) удалять нечего - кнопку не показываем
            b3 = Gtk.Button(label=tr("an_trash"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
            b3.connect("clicked", lambda *_: self._ask_trash(e))
            card.append(b3)
        return card

    # ---------- действия ----------
    def _show(self, e):
        target = e.path if e.is_dir else os.path.dirname(e.path)
        open_file(target)

    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _ask_trash(self, e):
        why = al.delete_refusal(e.path)
        if why:
            self._info(f"«{e.name}»: " + tr("an_why_" + why))
            return
        d = Adw.MessageDialog.new(self.win, tr("an_del_title", name=e.name),
                                  tr("an_del_body", size=human(e.size)))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("an_del_btn"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._do_trash(e))
        d.present()

    def _do_trash(self, e):
        def work():
            try:
                Gio.File.new_for_path(e.path).trash(None)
                GLib.idle_add(self._trashed, e, None)
            except GLib.Error as ex:
                GLib.idle_add(self._trashed, e, ex.message)
        self.win.set_status(tr("an_del_btn") + "…")
        threading.Thread(target=work, daemon=True).start()

    def _trashed(self, e, err):
        if err:
            self._info(tr("an_err", err=err))
        else:
            self.win.set_status(tr("an_deleted", name=e.name))
            self._load_disks()
            if self.cur:
                self._analyze(self.cur)
        return False
