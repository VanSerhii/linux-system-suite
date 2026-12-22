# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Настройки виджета верхней панели: что показывать, текст рядом со значком, как часто обновлять."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from core import widget_ctl as WC  # noqa: E402
from core import widget_status as W  # noqa: E402

from .i18n import get_lang, tr  # noqa: E402

LABELS = {"disks": "wd_disks", "cpu": "wd_cpu", "ram": "wd_ram", "temp": "wd_temp", "battery": "wd_battery", "backup": "wd_backup"}


def show(win, on_change=None):
    cfg = W.load_config()
    d = Adw.Window(transient_for=win, modal=True, default_width=520, default_height=620, title=tr("wd_title"))
    d.add_css_class("dlg-solid")
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=16, margin_start=18, margin_end=18)
    box.append(Gtk.Label(label=tr("wd_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
    box.append(Gtk.Label(label=tr("wd_show"), xalign=0, css_classes=["heading"]))
    checks = {}
    for k in W.ITEMS:
        c = Gtk.CheckButton(label=tr(LABELS[k]), active=bool(cfg["show"].get(k, True)))
        checks[k] = c
        box.append(c)
    notify = Gtk.CheckButton(label=tr("wd_notify"), active=bool(cfg.get("notify", True)))
    box.append(notify)
    box.append(Gtk.Label(label=tr("wd_panel"), xalign=0, css_classes=["heading"], margin_top=6))
    panel = Gtk.DropDown.new_from_strings([tr("wd_panel_" + m) for m in W.PANEL_MODES])
    panel.set_selected(W.PANEL_MODES.index(cfg["panel"]))
    box.append(panel)
    ir = Gtk.Box(spacing=10, margin_top=6)
    ir.append(Gtk.Label(label=tr("wd_interval"), xalign=0, hexpand=True))
    iv = Gtk.SpinButton.new_with_range(10, 300, 5)
    iv.set_value(int(cfg["interval"]))
    ir.append(iv)
    ir.append(Gtk.Label(label=tr("wd_sec")))
    box.append(ir)
    box.append(Gtk.Label(label=tr("wd_colors"), xalign=0, wrap=True, css_classes=["dim-label"], margin_top=6))
    save = Gtk.Button(label=tr("wd_save"), css_classes=["suggested-action", "pill"], halign=Gtk.Align.CENTER, margin_top=8)
    box.append(save)

    def do_save(_b):
        WC.sync_config(get_lang(), show={k: c.get_active() for k, c in checks.items()},
                       panel=W.PANEL_MODES[panel.get_selected()], interval=int(iv.get_value()), notify=notify.get_active())
        if on_change:
            on_change()
        d.close()
    save.connect("clicked", do_save)
    tv.set_content(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER))
    d.set_content(tv)
    d.present()
