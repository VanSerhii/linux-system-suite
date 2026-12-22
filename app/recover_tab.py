# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Восстановление»: удалённое в Корзину можно вернуть на прежнее место или удалить навсегда."""
from __future__ import annotations

import os

from gi.repository import Adw, Gio, GLib, Gtk

from core import trash_logic as tl
from core.disk_model import human

from .i18n import tr
from .recover_disk import DiskRecoverPage
from .widgets import fade_in, pic
from .window import Tab

LIMIT = 300


def _mount_tops():
    tops = []
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                p = ln.split()
                if len(p) >= 2:
                    t = p[1].replace("\\040", " ")
                    if t.startswith(("/media/", "/run/media/", "/mnt/")):
                        tops.append(t)
    except OSError:
        pass
    return tops


class RecoverTab(Tab):
    key = "tab_rec"
    icon = "edit-undo-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.items = []
        self.query = ""
        self.view = "disk"
        self._disk_page = None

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
        return tr("rc_note")

    def on_disks_changed(self):
        self.reload()
        if self._disk_page is not None and self._disk_page.job is None:
            self._disk_page.refresh()

    # ---------- построение ----------
    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=20, margin_bottom=20,
                       margin_start=28, margin_end=28, vexpand=True)
        hero = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        self._hero_box = hero
        hp = pic("pic_trash", 120, 84)
        fade_in(hp, 60)
        hero.append(hp)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        self.hero_t = Gtk.Label(label=tr("rc_t_trash"), xalign=0, css_classes=["title-2"])
        self.hero_s = Gtk.Label(label=tr("rc_sub"), xalign=0, wrap=True, max_width_chars=70, css_classes=["dim-label"])
        left.append(self.hero_t)
        left.append(self.hero_s)
        hero.append(left)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=tr("rc_in_trash"), xalign=1, css_classes=["dim-label"]))
        self.count_lbl = Gtk.Label(label="…", xalign=1, css_classes=["cl-size"])
        mid.append(self.count_lbl)
        self.hero_mid = mid
        hero.append(mid)
        btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        self.b_ref = b_ref = Gtk.Button(label=tr("au_refresh"), css_classes=["btn-accent"])
        b_ref.connect("clicked", lambda *_: self.reload())
        self.b_empty = Gtk.Button(label=tr("rc_empty_all"), css_classes=["btn-std"])
        self.b_empty.connect("clicked", lambda *_: self._ask_empty())
        btns.append(b_ref)
        btns.append(self.b_empty)
        hero.append(btns)
        page.append(hero)

        sw = Gtk.Box(spacing=8)
        self.b_trash = Gtk.ToggleButton(label=tr("rc_view_trash"), active=self.view == "trash")
        self.b_disk = Gtk.ToggleButton(label=tr("rc_view_disk"), group=self.b_trash, active=self.view == "disk")
        for b in (self.b_trash, self.b_disk):
            b.add_css_class("btn-std")
            sw.append(b)
        page.append(sw)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)

        tp = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.search = Gtk.SearchEntry(placeholder_text=tr("rc_search"), text=self.query)
        self.search.connect("search-changed", self._on_search)
        tp.append(self.search)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_child(self.listbox)
        tp.append(sc)
        tp.append(Gtk.Label(label=tr("rc_note"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.stack.add_named(tp, "trash")

        if self._disk_page is None:
            self._disk_page = DiskRecoverPage(self.win)
        else:
            self._disk_page = DiskRecoverPage(self.win)         # заново: тексты на новом языке
        self.stack.add_named(self._disk_page.widget, "disk")
        self.stack.set_visible_child_name(self.view)
        self._hero_for(self.view)
        self._disk_page.widget.connect("notify::visible-child-name", lambda *_: self._apply_hero())
        self._apply_hero()
        self.b_trash.connect("toggled", lambda b: self._set_view("trash") if b.get_active() else None)
        self.b_disk.connect("toggled", lambda b: self._set_view("disk") if b.get_active() else None)
        page.append(self.stack)
        self._host.append(page)

    def _set_view(self, v):
        self.view = v
        self.stack.set_visible_child_name(v)
        self._hero_for(v)
        self._apply_hero()
        if v == "disk":
            self._disk_page.refresh()

    def _apply_hero(self):
        """Внутри мастера (копия диска, поиск файлов...) шапка скрыта: так страница помещается на экран без прокрутки."""
        inner = self.view == "disk" and self._disk_page.widget.get_visible_child_name() not in (None, "home")
        self._hero_box.set_visible(not inner)

    def _hero_for(self, v):
        trash = v == "trash"
        self.hero_t.set_label(tr("rc_t_trash") if trash else tr("rc_t_disk"))
        self.hero_s.set_label(tr("rc_sub") if trash else tr("rc_s_disk"))
        self.hero_mid.set_visible(trash)
        self.b_ref.set_visible(trash)
        self.b_empty.set_visible(trash)

    def _on_search(self, entry):
        self.query = entry.get_text()
        self._fill()

    # ---------- данные ----------
    def reload(self):
        items = []
        for trash, top in tl.trash_dirs(_mount_tops(), os.getuid()):
            items.extend(tl.list_items(trash, top))
        items.sort(key=lambda i: i.deleted.timestamp() if i.deleted else 0, reverse=True)
        self.items = items
        self._fill()

    def _fill(self):
        lb = self.listbox
        child = lb.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt
        total = sum(i.size for i in self.items)
        self.count_lbl.set_label(f"{len(self.items)} · {human(total)}" if self.items else "0")
        self.b_empty.set_sensitive(bool(self.items))
        shown = tl.filter_items(self.items, self.query)
        if not shown:
            lb.append(Gtk.Label(label=tr("rc_none" if not self.items else "rc_nomatch"), wrap=True,
                                css_classes=["empty-state"], margin_top=40))
            return
        for it in shown[:LIMIT]:
            lb.append(self._row(it))
        if len(shown) > LIMIT:
            lb.append(Gtk.Label(label=tr("rc_more", n=len(shown) - LIMIT), css_classes=["dim-label"], margin_top=8))

    def _icon(self, it):
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        if it.is_dir:
            img = Gtk.Image(icon_name="folder")
        else:
            ct, _u = Gio.content_type_guess(it.name, None)
            gi = Gio.content_type_get_icon(ct)
            img = None
            for n in (gi.get_names() if hasattr(gi, "get_names") else []):
                if theme.has_icon(n):
                    img = Gtk.Image(icon_name=n)
                    break
            img = img or Gtk.Image(icon_name="text-x-generic")
        img.set_pixel_size(40)
        return img

    def _row(self, it):
        card = Gtk.Box(spacing=14, css_classes=["ui-card"])
        card.append(self._icon(it))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=os.path.basename(it.orig) or it.name, xalign=0, ellipsize=3, css_classes=["heading"]))
        mid.append(Gtk.Label(label=tr("rc_was", p=os.path.dirname(it.orig)), xalign=0, ellipsize=3,
                             css_classes=["dim-label"], tooltip_text=it.orig))
        when = it.deleted.strftime("%d.%m.%Y %H:%M") if it.deleted else "?"
        mid.append(Gtk.Label(label=f"{tr('rc_deleted', d=when)} · {human(it.size)}", xalign=0, css_classes=["dim-label"]))
        card.append(mid)
        b = Gtk.Button(label=tr("rc_restore"), valign=Gtk.Align.CENTER, css_classes=["btn-accent"])
        b.connect("clicked", lambda *_: self._restore(it))
        card.append(b)
        b2 = Gtk.Button(label=tr("rc_purge"), valign=Gtk.Align.CENTER, css_classes=["btn-std"])
        b2.connect("clicked", lambda *_: self._ask_purge(it))
        card.append(b2)
        return card

    # ---------- действия ----------
    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _restore(self, it):
        try:
            target = tl.restore(it)
        except ValueError as e:
            return self._info(tr("rc_refuse_" + str(e)) if str(e) in ("system", "missing") else str(e))
        except OSError as e:
            return self._info(tr("rc_err", err=str(e)))
        self.win.set_status(tr("rc_restored", p=target))
        self.reload()

    def _confirm(self, title, body, yes_label, on_yes):
        d = Adw.MessageDialog.new(self.win, title, body)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", yes_label)
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: on_yes() if r == "yes" else None)
        d.present()

    def _ask_purge(self, it):
        def go():
            try:
                tl.purge(it)
            except (OSError, ValueError) as e:
                return self._info(tr("rc_err", err=str(e)))
            self.win.set_status(tr("rc_purged"))
            self.reload()
        self._confirm(tr("rc_purge_title", name=os.path.basename(it.orig)), tr("rc_purge_body"), tr("rc_purge"), go)

    def _ask_empty(self):
        items = list(self.items)

        def go():
            bad = 0
            for it in items:
                try:
                    tl.purge(it)
                except (OSError, ValueError):
                    bad += 1
            self.win.set_status(tr("rc_emptied", n=len(items) - bad))
            GLib.idle_add(lambda: self.reload() and False)
        self._confirm(tr("rc_empty_title", n=len(items), size=human(sum(i.size for i in items))),
                      tr("rc_purge_body"), tr("rc_empty_all"), go)
