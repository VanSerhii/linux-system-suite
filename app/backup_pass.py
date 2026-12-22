# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Запрос пароля для зашифрованных копий: свой пароль задания, запомненный или введённый сейчас."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from core import backup_codec as C  # noqa: E402
from core import backup_jobs as J  # noqa: E402

from .i18n import tr  # noqa: E402


def ask_password(parent, title: str, body: str, confirm: bool, cb) -> None:
    """Окно с полем пароля (и повтором, если пароль придумывается впервые). cb(пароль) - только по кнопке «Продолжить»."""
    d = Adw.MessageDialog.new(parent, title, body)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    e1 = Gtk.PasswordEntry(show_peek_icon=True)
    box.append(Gtk.Label(label=tr("bk_pw1"), xalign=0, css_classes=["dim-label"]))
    box.append(e1)
    e2 = None
    if confirm:
        e2 = Gtk.PasswordEntry(show_peek_icon=True)
        box.append(Gtk.Label(label=tr("bk_pw2"), xalign=0, css_classes=["dim-label"]))
        box.append(e2)
    err = Gtk.Label(xalign=0, wrap=True, css_classes=["error"])
    box.append(err)
    d.set_extra_child(box)
    d.add_response("no", tr("btn_cancel"))
    d.add_response("ok", tr("bk_pw_ok"))
    d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("ok")
    d.set_response_enabled("ok", False)

    def changed(*_a):
        t1 = e1.get_text()
        ok = bool(t1) and (e2 is None or e2.get_text() == t1)
        d.set_response_enabled("ok", ok)
        err.set_label(tr("bk_bad_pw_mismatch") if e2 is not None and e2.get_text() and e2.get_text() != t1 else "")
    e1.connect("changed", changed)
    if e2 is not None:
        e2.connect("changed", changed)

    def resp(_d, r):
        if r == "ok" and e1.get_text():
            cb(e1.get_text())
    d.connect("response", resp)
    d.present()
    e1.grab_focus()


def job_password(parent, job: dict, cb) -> None:
    """Пароль для задания: запомненный берётся сам, иначе спрашиваем. У нового набора копий просим придумать и повторить.
    Для незашифрованного задания cb(None) вызывается сразу."""
    if not job.get("encrypt"):
        cb(None)
        return
    saved = J.load_password(job["id"]) if job.get("remember") else ""
    if saved:
        cb(saved)
        return
    new = not C.has_key(J.base_dir(job))
    ask_password(parent, tr("bk_pw_title", n=job["name"]), tr("bk_pw_new" if new else "bk_pw_ask"), new, cb)


def snapshot_password(parent, job: dict, snap_path: str, cb) -> None:
    """Пароль для открытия версии (проверка, восстановление): нужен только если версия зашифрована."""
    from core import backup as B
    if not B.is_encrypted(snap_path):
        cb(None)
        return
    saved = J.load_password(job["id"]) if job.get("remember") else ""
    if saved:
        cb(saved)
        return
    ask_password(parent, tr("bk_pw_title", n=job["name"]), tr("bk_pw_ask"), False, cb)
