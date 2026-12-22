# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окно «Компоненты»: что нужно программе, что уже есть и кнопка «Установить недостающее»."""
from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from core import deps_logic as D  # noqa: E402
from core import gnome_ext as G  # noqa: E402
from core import widget_ctl as WC  # noqa: E402

from . import widget_dialog  # noqa: E402
from core import appid  # noqa: E402
from .i18n import get_lang, tr  # noqa: E402
from .runner import DONE, Job  # noqa: E402

LEVEL_KEY = {D.REQUIRED: "dep_lv_required", D.RECOMMENDED: "dep_lv_recommended", D.OPTIONAL: "dep_lv_optional"}
LEVEL_CSS = {D.REQUIRED: "ui-badge-warn", D.RECOMMENDED: "ui-badge-new", D.OPTIONAL: "ui-badge-old"}


def _state_file():
    return os.path.join(appid.state_dir(), "deps_seen")


def _seen():
    try:
        with open(_state_file(), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _remember(ids):
    try:
        os.makedirs(os.path.dirname(_state_file()), exist_ok=True)
        with open(_state_file(), "w", encoding="utf-8") as fh:
            fh.write(",".join(ids))
    except OSError:
        pass


def check_on_start(win):
    """Один раз (для данного набора недостающего) предложить установить важные компоненты."""
    need = [c for c in D.missing() if c.level in (D.REQUIRED, D.RECOMMENDED)]
    if not need:
        return False
    key = ",".join(c.id for c in need)
    if _seen() == key:
        return False
    _remember([c.id for c in need])
    show(win)
    return False


def show(win):
    d = Adw.Window(transient_for=win, modal=True, default_width=680, default_height=700,
                   title=tr("dep_title"))
    d.add_css_class("dlg-solid")
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=16,
                  margin_start=18, margin_end=18)
    intro = Gtk.Label(label=tr("dep_intro"), xalign=0, wrap=True)
    box.append(intro)
    box.append(Gtk.Label(label=tr("dep_pick_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
    summary = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
    box.append(summary)
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
    sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=lst)
    box.append(sc)
    prog = Gtk.ProgressBar(visible=False)
    box.append(prog)
    logl = Gtk.Label(xalign=0, wrap=True, ellipsize=3, lines=2, css_classes=["dim-label"], visible=False)
    box.append(logl)
    result = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"], visible=False)
    box.append(result)
    btn = Gtk.Button(label=tr("dep_install_sel"), css_classes=["suggested-action", "pill"], halign=Gtk.Align.CENTER)
    box.append(btn)
    tv.set_content(box)
    d.set_content(tv)

    home = os.path.expanduser("~")
    picked = {}                               # что отмечено галочкой: id компонента -> bool (выбор сохраняется при обновлении списка)
    ws = {"info": G.detect(), "busy": False, "kind": WC.kind()}  # состояние виджета: найденный рабочий стол

    def say(text):
        result.set_label(text)
        result.set_visible(True)

    def widget_row():
        info = ws["info"]
        kind = ws["kind"]
        row = Adw.ActionRow(title=tr("dep_cin" if kind == "cinnamon" else "dep_gnome"), subtitle=tr("dep_gnome_why"))
        if not kind:
            found = ("GNOME " + info["version"]) if info["gnome"] and info["version"] else (os.environ.get("XDG_CURRENT_DESKTOP") or "?")
            row.set_subtitle(tr("dep_gnome_why") + "\n" + tr("dep_widget_na", found=found))
            row.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
            row.add_suffix(Gtk.Label(label=tr("dep_na"), valign=Gtk.Align.CENTER, css_classes=["ui-badge-old"]))
            return row
        if WC.is_installed(kind, home):
            st = WC.widget_state(kind)
            row.add_prefix(Gtk.Image(icon_name="emblem-ok-symbolic"))
            if st["blocked"]:
                row.set_subtitle(tr("dep_gnome_why") + "\n" + tr("dep_gnome_blocked"))
            elif st["enabled"] and not st["active"]:
                row.set_subtitle(tr("dep_gnome_why") + "\n" + tr("dep_gnome_relogin"))
            sw = Gtk.Switch(active=st["enabled"], valign=Gtk.Align.CENTER, tooltip_text=tr("dep_gnome_on"))

            def toggled(_s, _p):
                if ws["busy"]:
                    return
                res = WC.set_on(kind, sw.get_active())
                say(tr("dep_gnome_relogin") if res == "pending" else tr("dep_gnome_err", e="") if res == "error"
                    else tr("dep_gnome_toggled"))
            sw.connect("notify::active", toggled)
            cfgb = Gtk.Button(icon_name="emblem-system-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("dep_gnome_cfg"),
                              css_classes=["flat"])
            cfgb.connect("clicked", lambda *_b: widget_dialog.show(win))
            rm = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("dep_gnome_remove"),
                            css_classes=["flat"])

            def remove(*_b):
                def go():
                    ok, err = WC.uninstall_for(kind, home)
                    say(tr("dep_gnome_removed") if ok else tr("dep_gnome_err", e=err))
                    refresh()
                win.confirm(tr("dep_gnome_remove_q"), go, destructive=True)
            rm.connect("clicked", remove)
            for w in (sw, cfgb, rm):
                row.add_suffix(w)
            return row
        chk = Gtk.CheckButton(active=picked.setdefault("gnome", False), valign=Gtk.Align.CENTER)
        chk.connect("toggled", lambda c: picked.__setitem__("gnome", c.get_active()))
        row.add_prefix(chk)
        row.add_suffix(Gtk.Label(label=tr("dep_lv_optional"), valign=Gtk.Align.CENTER, css_classes=["ui-badge-old"]))
        return row

    def refresh():
        if hasattr(win, "refresh_deps_banner"):
            win.refresh_deps_banner()
        while (r := lst.get_row_at_index(0)) is not None:
            lst.remove(r)
        miss = D.missing()
        ids = {c.id for c in miss}
        for c in D.COMPONENTS:
            if c.kind == "widget":
                lst.append(widget_row())
                continue
            ok = c.id not in ids
            row = Adw.ActionRow(title=tr("dep_" + c.id), subtitle=tr("dep_" + c.id + "_why"))
            if ok:
                row.add_prefix(Gtk.Image(icon_name="emblem-ok-symbolic"))
            else:                                                       # недостающее можно отметить галочкой
                chk = Gtk.CheckButton(active=picked.setdefault(c.id, c.level != D.OPTIONAL), valign=Gtk.Align.CENTER)
                chk.connect("toggled", lambda b, cid=c.id: picked.__setitem__(cid, b.get_active()))
                row.add_prefix(chk)
            tag = Gtk.Label(label=tr("dep_ok") if ok else tr(LEVEL_KEY[c.level]), valign=Gtk.Align.CENTER,
                            css_classes=["ui-badge-ok" if ok else LEVEL_CSS[c.level]])
            row.add_suffix(tag)
            lst.append(row)
        if miss:
            summary.set_label(tr("dep_missing", n=len(miss)))
        else:
            summary.set_label(tr("dep_all_ok"))
        btn.set_sensitive(not ws["busy"])
        return miss

    state = {"pulse": 0}

    def pulse():
        if not state["pulse"]:
            return False
        prog.pulse()
        return True

    def install_widget():
        """Виджет ставится самой программой в профиль пользователя (без прав администратора)."""
        res, err = WC.install_for(ws["kind"], get_lang(), home)
        msg = {"done": tr("dep_gnome_done_now"), "pending": tr("dep_gnome_relogin"), "blocked": tr("dep_gnome_blocked"),
               "na": tr("dep_gnome_err", e=""), "error": tr("dep_gnome_err", e=err)}.get(res, "")
        picked["gnome"] = False
        return msg

    def install(_b):
        apt = [c for c in D.missing() if picked.get(c.id, c.level != D.OPTIONAL)]
        want_widget = bool(picked.get("gnome")) and bool(ws["kind"]) and not WC.is_installed(ws["kind"], home)
        if not apt and not want_widget:
            say(tr("dep_pick_none"))
            return
        names = ", ".join(c.pkg for c in apt)
        before = len(D.missing())
        widget_msg = []

        def after_apt(job=None):
            state["pulse"] = 0
            prog.set_visible(False)
            logl.set_visible(False)
            if want_widget:
                widget_msg.append(install_widget())
            left = D.missing()
            fixed = before - len(left)
            if job is None:
                text = ""
            elif job.state == DONE and not [c for c in apt if c in left]:
                text = tr("dep_done_ok")
            elif fixed > 0:
                text = tr("dep_done_part", n=fixed, m=len(left))
            else:
                errs = [x for x in job.tail if " error" in x.lower() or "ошибк" in x.lower() or "fatal" in x.lower()
                        or x.startswith("E:")]
                tail = "\n".join((errs or job.tail)[-5:])[-500:]
                text = tr("dep_done_fail") + ("\n\n" + tail if tail else "")
            say("\n".join(x for x in (text, *widget_msg) if x))
            ws["busy"] = False
            refresh()
            win.set_status(result.get_label().split("\n")[0])

        def go():
            ws["busy"] = True
            btn.set_sensitive(False)
            result.set_visible(False)
            if not apt:                                              # только виджет: быстро и без прав администратора
                after_apt(None)
                return
            prog.set_visible(True)
            logl.set_label(tr("dep_running"))
            logl.set_visible(True)
            state["pulse"] = 1
            GLib.timeout_add(120, pulse)
            job = Job(title=tr("dep_job"), script=D.install_script(apt), root=True, quiet=True, on_done=after_apt)
            job.line_cb = lambda line: logl.set_label(line.strip()[:160] or tr("dep_running"))
            win.runner.submit(job)

        wkey = "dep_cin_confirm" if ws["kind"] == "cinnamon" else "dep_gnome_confirm"
        text = tr("dep_confirm", pkgs=names) if apt else tr(wkey)
        if apt and want_widget:
            text += "\n" + tr(wkey)
        win.confirm(text, go, destructive=False)

    btn.connect("clicked", install)
    refresh()
    d.connect("close-request", lambda *_a: (win.refresh_deps_banner(), False)[1] if hasattr(win, "refresh_deps_banner") else False)
    d.present()
