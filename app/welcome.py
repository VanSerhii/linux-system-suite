# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Приветствие при первом запуске: три коротких экрана (что умеет программа, с чего начать, компоненты и справка)."""
from __future__ import annotations

from gi.repository import Adw, Gtk

from .i18n import tr

PAGES = (("wl_p1_t", "wl_p1_d", "drive-harddisk-symbolic"),
         ("wl_p2_t", "wl_p2_d", "dialog-question-symbolic"),
         ("wl_p3_t", "wl_p3_d", "emblem-system-symbolic"))


def show(win, on_done=None):
    d = Adw.Window(transient_for=win, modal=True, default_width=620, default_height=520, title=tr("title"))
    d.add_css_class("dlg-solid")
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False))
    stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vexpand=True)
    for i, (t, txt, icon) in enumerate(PAGES):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, valign=Gtk.Align.CENTER,
                       margin_start=36, margin_end=36, margin_top=12, margin_bottom=12)
        page.append(Gtk.Image(icon_name=icon, pixel_size=72, css_classes=["wz-ico"]))
        page.append(Gtk.Label(label=tr(t), wrap=True, justify=Gtk.Justification.CENTER, css_classes=["title-1"]))
        page.append(Gtk.Label(label=tr(txt), wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=60))
        if i == len(PAGES) - 1:
            from . import deps_dialog
            btns = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=8)
            b1 = Gtk.Button(label=tr("wl_install"), css_classes=["btn-std"])
            b1.connect("clicked", lambda *_: deps_dialog.show(win))
            b2 = Gtk.Button(label=tr("wl_help"), css_classes=["btn-std"])
            b2.connect("clicked", lambda *_: (win.goto("tab_help"), finish()))
            btns.append(b1)
            btns.append(b2)
            page.append(btns)
        stack.add_named(page, str(i))
    dots = Gtk.Label(css_classes=["dim-label"], margin_bottom=4)
    skip = Gtk.Button(label=tr("wl_skip"), css_classes=["flat"])
    back = Gtk.Button(label=tr("wl_back"), css_classes=["btn-std"])
    nxt = Gtk.Button(label=tr("wl_next"), css_classes=["btn-accent"])
    bar = Gtk.Box(spacing=10, margin_start=18, margin_end=18, margin_bottom=16)
    bar.append(skip)
    bar.append(Gtk.Box(hexpand=True))
    bar.append(back)
    bar.append(nxt)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box.append(stack)
    box.append(dots)
    box.append(bar)
    tv.set_content(box)
    d.set_content(tv)
    state = {"i": 0, "done": False}

    def refresh():
        i = state["i"]
        stack.set_visible_child_name(str(i))
        dots.set_label("  ".join("●" if k == i else "○" for k in range(len(PAGES))))
        back.set_visible(i > 0)
        skip.set_visible(i < len(PAGES) - 1)
        nxt.set_label(tr("wl_start") if i == len(PAGES) - 1 else tr("wl_next"))

    def finish(*_a):
        if state["done"]:
            return
        state["done"] = True
        d.close()
        if on_done:
            on_done()

    def go_next(*_a):
        if state["i"] >= len(PAGES) - 1:
            finish()
        else:
            state["i"] += 1
            refresh()

    def go_back(*_a):
        state["i"] = max(0, state["i"] - 1)
        refresh()

    nxt.connect("clicked", go_next)
    back.connect("clicked", go_back)
    skip.connect("clicked", finish)
    d.connect("close-request", lambda *_: (finish(), False)[1])
    refresh()
    d.present()
