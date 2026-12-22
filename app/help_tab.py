# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Справка»: подробное описание всех функций простыми словами, с рисунками."""
from __future__ import annotations

import os

from gi.repository import Gtk

from core import helpdata as H

from .i18n import get_lang, tr
from .navigate import go
from .window import Tab

IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "help", "img")
MAX_IMG_W = 760  # показываем картинку в половину пикселей файла (файл сделан в 2x)


class HelpTab(Tab):
    key = "tab_help"
    icon = "help-browser-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.query = ""
        self.current = None
        self.topics = []

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build()
        return self._host

    def retranslate(self):
        self._clear(self._host)
        self._build()

    def status(self):
        return tr("help_status")

    def open_topic(self, tid):
        """Открыть статью по идентификатору (кнопка «?» и F1 в окне)."""
        if any(t["id"] == tid for t in self.topics):
            self._show_topic(tid)

    # ---------- каркас ----------
    @staticmethod
    def _clear(box):
        c = box.get_first_child()
        while c:
            n = c.get_next_sibling()
            box.remove(c)
            c = n

    def _build(self):
        self.topics = H.load(get_lang())
        self._scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._host.append(self._scroll)
        ids = [t["id"] for t in self.topics]
        if self.current in ids:
            self._show_topic(self.current)
        else:
            self._show_home()

    def _page(self):
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=16,
                       margin_start=24, margin_end=24)

    def _hero(self, page, title, sub=None):
        hero = Gtk.Box(spacing=16, css_classes=["cl-hero"])
        hero.append(Gtk.Image(icon_name=self.icon, pixel_size=40, css_classes=["wz-ico"]))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=title, xalign=0, wrap=True, css_classes=["title-2"]))
        if sub:
            v.append(Gtk.Label(label=sub, xalign=0, wrap=True, max_width_chars=80, css_classes=["dim-label"]))
        hero.append(v)
        page.append(hero)

    # ---------- главная: карточки статей ----------
    def _show_home(self):
        self.current = None
        page = self._page()
        self._hero(page, tr("help_title"), tr("help_sub"))
        if get_lang() not in H.available():
            page.append(Gtk.Label(label=tr("help_notrans"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.search = Gtk.SearchEntry(placeholder_text=tr("help_search"), text=self.query)
        self.search.connect("search-changed", self._on_search)
        page.append(self.search)
        self.list_holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.list_holder)
        self._fill_list()
        self._scroll.set_child(page)

    def _on_search(self, entry):
        self.query = entry.get_text()
        self._fill_list()

    def _fill_list(self):
        self._clear(self.list_holder)
        found = H.search(self.topics, self.query)
        if not found:
            self.list_holder.append(Gtk.Label(label=tr("help_none"), xalign=0, css_classes=["dim-label"], margin_top=12))
            return
        group = None
        grid = None
        n = 0
        for t in found:
            if t["group"] != group or grid is None:
                group = t["group"]
                if group and not self.query.strip():
                    self.list_holder.append(Gtk.Label(label=group.upper(), xalign=0, css_classes=["hp-group"]))
                grid = Gtk.Grid(column_spacing=12, row_spacing=10, column_homogeneous=True)
                self.list_holder.append(grid)
                n = 0
            grid.attach(self._card(t), n % 2, n // 2, 1, 1)
            n += 1

    def _card(self, t):
        b = Gtk.Button(css_classes=["hp-card"], hexpand=True)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=t["title"], xalign=0, wrap=True, css_classes=["hp-card-t"]))
        v.append(Gtk.Label(label=t["summary"], xalign=0, wrap=True, max_width_chars=40, css_classes=["dim-label"]))
        b.set_child(v)
        b.connect("clicked", lambda *_: self._show_topic(t["id"]))
        return b

    # ---------- статья ----------
    def _show_topic(self, tid):
        t = next((x for x in self.topics if x["id"] == tid), None)
        if t is None:
            return self._show_home()
        self.current = tid
        page = self._page()
        back = Gtk.Button(label="← " + tr("help_back"), halign=Gtk.Align.START, css_classes=["btn-std"])
        back.connect("clicked", lambda *_: self._show_home())
        page.append(back)
        self._hero(page, t["title"], t["summary"])
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for blk in t["blocks"]:
            try:
                w = self._block(blk)
            except Exception:  # одна неудачная картинка не должна ломать всю статью
                w = None
            if w is not None:
                body.append(w)
        page.append(body)
        page.append(self._pager(tid))
        self._scroll.set_child(page)
        vadj = self._scroll.get_vadjustment()
        vadj.set_value(0)

    def _pager(self, tid):
        ids = [x["id"] for x in self.topics]
        i = ids.index(tid)
        row = Gtk.Box(spacing=12, margin_top=8)
        if i > 0:
            b = Gtk.Button(label=tr("help_prev"), css_classes=["btn-std"])
            b.connect("clicked", lambda *_: self._show_topic(ids[i - 1]))
            row.append(b)
        row.append(Gtk.Box(hexpand=True))
        if i < len(ids) - 1:
            b = Gtk.Button(label=tr("help_next"), css_classes=["btn-std"])
            b.connect("clicked", lambda *_: self._show_topic(ids[i + 1]))
            row.append(b)
        return row

    def _label(self, text, classes=None, **kw):
        return Gtk.Label(label=text, xalign=0, wrap=True, selectable=False, css_classes=classes or ["hp-body"], **kw)

    def _block(self, blk):
        kind = blk[0]
        if kind == "h":
            return Gtk.Label(label=blk[1], xalign=0, wrap=True, css_classes=["title-4"], margin_top=8)
        if kind == "p":
            return self._label(blk[1])
        if kind in ("ul", "ol"):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            for i, item in enumerate(blk[1], 1):
                row = Gtk.Box(spacing=10, valign=Gtk.Align.START)
                if kind == "ol":
                    row.append(Gtk.Label(label=str(i), css_classes=["wz-num"], valign=Gtk.Align.START))
                else:
                    row.append(Gtk.Label(label="•", valign=Gtk.Align.START, css_classes=["wz-ico"]))
                row.append(self._label(item, hexpand=True))
                box.append(row)
            return box
        if kind in ("tip", "warn"):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                          css_classes=["wz-warn"] if kind == "warn" else ["hp-tip"])
            title = tr("wz_warn_t") if kind == "warn" else tr("help_tip")
            box.append(Gtk.Label(label=title, xalign=0, css_classes=["wz-warn-t"] if kind == "warn" else ["hp-tip-t"]))
            box.append(self._label(blk[1]))
            return box
        if kind == "img":
            return self._image(blk[1], blk[2])
        if kind == "leg":
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            for num, text in blk[1]:
                row = Gtk.Box(spacing=10, valign=Gtk.Align.START)
                row.append(Gtk.Label(label=str(num), css_classes=["hp-leg-num"], valign=Gtk.Align.START))
                row.append(self._label(text, hexpand=True))
                box.append(row)
            return box
        if kind == "go":
            b = Gtk.Button(label=blk[2], halign=Gtk.Align.START, css_classes=["btn-accent"])
            b.connect("clicked", lambda *_: go(self.win, blk[1]))
            return b
        return None

    def _image(self, name, caption):
        path = os.path.join(IMG_DIR, name + ".png")
        if not os.path.exists(path):
            return None
        size = H.image_size(path)
        w = min(MAX_IMG_W, max(1, size["w"] // 2)) if size["w"] else MAX_IMG_W
        h = max(1, int(size["h"] * w / size["w"])) if size["w"] else 300
        pic = Gtk.Picture.new_for_filename(path)
        pic.set_can_shrink(True)
        pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        pic.set_size_request(w, h)
        pic.set_halign(Gtk.Align.CENTER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["hp-img"])
        box.append(pic)
        if caption:
            box.append(Gtk.Label(label=caption, css_classes=["dim-label", "hp-cap"], wrap=True))
        return box
