# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окно «Сообщить о проблеме»: что войдёт в отчёт и чего в нём нет - простыми словами; сам отчёт виден целиком и правится.
Программа ничего не отправляет сама: она открывает страницу GitHub с подготовленным текстом, а публикует его человек."""
from __future__ import annotations

import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from core import appid  # noqa: E402
from core import bugreport as B  # noqa: E402

from .clip import copy_text  # noqa: E402
from .i18n import get_lang, tr  # noqa: E402


def _extra_lines():
    """Версии библиотек и недостающие компоненты: личного в них нет."""
    out = [f"GTK: {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}",
           f"libadwaita: {Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()}"]
    try:
        from core import deps_logic as D
        miss = [c.id for c in D.missing()]
        out.append("Missing components: " + (", ".join(miss) if miss else "none"))
    except Exception:           # noqa: BLE001
        pass
    return out


def _bold_lead(text: str, sep: str) -> str:
    """Разметка Pango: начало фразы до первого разделителя выделено жирным, остальное обычное (всё экранировано)."""
    head, mid, tail = text.partition(sep)
    esc = GLib.markup_escape_text
    return f"<b>{esc(head + mid)}</b>{esc(tail)}" if mid else esc(text)


def _para(markup: str, **kw) -> Gtk.Label:
    return Gtk.Label(label=markup, use_markup=True, xalign=0, wrap=True, **kw)


def show(win):
    app = appid.DISPLAY
    d = Adw.Window(transient_for=win, modal=True, default_width=720, default_height=780, title=tr("bug_title"))
    d.add_css_class("dlg-solid")
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=16, margin_start=22, margin_end=22)
    box.append(Gtk.Label(label=tr("bug_head", app=app), xalign=0, css_classes=["title-3"]))
    box.append(Gtk.Label(label=tr("bug_intro"), xalign=0, wrap=True))
    for line in tr("bug_has").split("|"):
        box.append(Gtk.Label(label="•  " + line, xalign=0, wrap=True, margin_start=18))
    box.append(_para(_bold_lead(tr("bug_no"), ": "), margin_top=2))
    box.append(_para(_bold_lead(tr("bug_how", app=app), ". ")))

    box.append(Gtk.Label(label=tr("bug_what"), xalign=0, wrap=True, margin_top=4))
    note = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=8, right_margin=8, top_margin=6, bottom_margin=6)
    note_sc = Gtk.ScrolledWindow(child=note, min_content_height=72, hscrollbar_policy=Gtk.PolicyType.NEVER, css_classes=["card"])
    hint = Gtk.Label(label=tr("bug_what_hint"), xalign=0, yalign=0, wrap=True, css_classes=["dim-label"], margin_start=9,
                     margin_top=6, margin_end=9, can_target=False)
    ov = Gtk.Overlay(child=note_sc)
    ov.add_overlay(hint)
    note.get_buffer().connect("changed", lambda b: hint.set_visible(b.get_char_count() == 0))
    box.append(ov)

    box.append(Gtk.Label(label=tr("bug_preview"), xalign=0, margin_top=4))
    buf = Gtk.TextBuffer()
    buf.set_text(tr("bug_collecting"))
    view = Gtk.TextView(buffer=buf, editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=8, right_margin=8,
                        top_margin=6, bottom_margin=6)
    sc = Gtk.ScrolledWindow(child=view, vexpand=True, min_content_height=150, hscrollbar_policy=Gtk.PolicyType.NEVER,
                            css_classes=["card"])
    box.append(sc)
    status = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"], visible=False)
    box.append(status)

    row = Gtk.Box(spacing=8, margin_top=4)
    b_save = Gtk.Button(label=tr("bug_save"), css_classes=["btn-accent"], sensitive=False)
    b_copy = Gtk.Button(label=tr("bug_copy"), css_classes=["btn-std"], sensitive=False)
    b_cancel = Gtk.Button(label=tr("btn_cancel"), css_classes=["btn-std"])
    b_gh = Gtk.Button(label=tr("bug_gh"), css_classes=["btn-accent"], sensitive=False)
    row.append(b_save)
    row.append(b_copy)
    row.append(Gtk.Box(hexpand=True))
    row.append(b_cancel)
    row.append(b_gh)
    box.append(row)
    tv.set_content(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER))
    d.set_content(tv)

    def say(text):
        status.set_label(text)
        status.set_visible(True)

    def report():
        s, e = buf.get_bounds()
        return buf.get_text(s, e, False)

    def note_text():
        nb = note.get_buffer()
        s, e = nb.get_bounds()
        return nb.get_text(s, e, False)

    def full():
        return B.full_text(report(), note_text())

    def clip():
        return copy_text(full())

    def on_copy(_b):
        say(tr("bug_copied") if clip() else tr("bug_copy_fail"))

    def on_save(_b):
        dlg = Gtk.FileDialog(title=tr("bug_save"), initial_name=f"linux-system-suite-bug-{time.strftime('%Y%m%d-%H%M')}.txt")

        def done(dd, res):
            try:
                f = dd.save_finish(res)
            except GLib.Error:
                return
            try:
                with open(f.get_path(), "w", encoding="utf-8") as fh:
                    fh.write(full())
                say(tr("bug_saved", p=f.get_path()))
            except OSError as ex:
                say(str(ex))
        dlg.save(d, None, done)

    def on_github(_b):
        clip()                                   # полный текст всегда ещё и в буфере обмена: в адрес страницы длинный отчёт может не влезть
        try:
            Gio.AppInfo.launch_default_for_uri(B.issue_url(report(), note_text()), None)
            say(tr("bug_opened"))
        except GLib.Error:
            say(tr("bug_no_browser"))

    b_copy.connect("clicked", on_copy)
    b_save.connect("clicked", on_save)
    b_gh.connect("clicked", on_github)
    b_cancel.connect("clicked", lambda _b: d.close())

    def ready(text):
        buf.set_text(text if B.has_problems(text) else text + "\n\n" + tr("bug_clean"))
        view.set_editable(True)                  # можно стереть любую строку перед отправкой
        for b in (b_save, b_copy, b_gh):
            b.set_sensitive(True)
        return False

    def work():
        try:
            text = B.collect(extra=_extra_lines(), lang=get_lang())
        except Exception as ex:      # noqa: BLE001
            text = f"(report failed: {type(ex).__name__})"
        GLib.idle_add(ready, text)
    threading.Thread(target=work, daemon=True).start()
    d.present()
