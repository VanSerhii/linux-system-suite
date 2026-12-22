# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окно «Открыть копию диска»: файл .img подключается как диск только для чтения, файлы можно просматривать."""
from __future__ import annotations

import os
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from core import imgfind  # noqa: E402
from core import imgmount as im  # noqa: E402
from core.disk_model import human  # noqa: E402

from .i18n import tr  # noqa: E402
from .runner import Job  # noqa: E402


def _rd():
    from . import recover_disk
    return recover_disk


class ImageMountWindow(Adw.Window):
    def __init__(self, host, path: str = ""):
        super().__init__(title=tr("mo_title"), transient_for=host.win, modal=False)
        self.set_default_size(780, 680)
        self.h = host
        self.win = host.win
        self.path = ""
        self.loop = ""
        self.mounts = []
        self._lines = []
        self.job = None
        self._searching = False
        self._res = []
        self._roots = 0
        self.failed = []
        self.result = None
        self.connect("close-request", self._on_close)
        self.set_content(self._build())
        if path:
            self.use(path)
        self.search()

    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=14,
                       margin_start=16, margin_end=16, vexpand=True)
        page.append(Gtk.Label(label=tr("mo_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        row = Gtk.Box(spacing=10, css_classes=["ui-card"])
        row.append(Gtk.Image(icon_name="media-floppy-symbolic", pixel_size=28))
        self.lbl = Gtk.Label(label=tr("mo_none"), xalign=0, hexpand=True, ellipsize=2)
        row.append(self.lbl)
        self.b_pick = Gtk.Button(label=tr("mo_pick"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        self.b_pick.connect("clicked", lambda *_: self._pick())
        row.append(self.b_pick)
        page.append(row)
        self.state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        page.append(self.state)
        fh = Gtk.Box(spacing=10)
        fh.append(Gtk.Label(label=tr("mo_found_title"), xalign=0, hexpand=True, css_classes=["heading"]))
        self.spin = Gtk.Spinner()
        fh.append(self.spin)
        self.b_find = Gtk.Button(label=tr("mo_find"), css_classes=["btn-std"])
        self.b_find.connect("clicked", lambda *_: self.search())
        fh.append(self.b_find)
        page.append(fh)
        sw = Gtk.Box(spacing=10)
        self.sw_inst = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.sw_inst.connect("notify::active", lambda *_: self._show_found())
        sw.append(self.sw_inst)
        sw.append(Gtk.Label(label=tr("mo_show_inst"), xalign=0, hexpand=True, wrap=True))
        page.append(sw)
        self.found_msg = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.found_msg)
        self.found = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(Gtk.ScrolledWindow(child=self.found, min_content_height=200, vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(Gtk.ScrolledWindow(child=self.list, min_content_height=0, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.b_show = Gtk.Button(label=tr("mo_show"), css_classes=["btn-accent"], halign=Gtk.Align.START, visible=False)
        self.b_show.connect("clicked", lambda *_: self.result and self.result.present())
        page.append(self.b_show)
        page.append(Gtk.Label(label=tr("mo_ro"), xalign=0, wrap=True, css_classes=["dim-label"]))
        root.append(page)
        return root

    # ---------- автопоиск копий на всех подключённых носителях ----------
    def search(self):
        if self._searching:
            return
        self._searching = True
        self.spin.start()
        self.b_find.set_sensitive(False)
        self.found_msg.set_label(tr("mo_searching"))
        c = self.found.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.found.remove(c)
            c = n

        def work():
            try:
                with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
            except OSError:
                txt = ""
            roots = imgfind.default_roots(txt, os.path.expanduser("~"))
            res = imgfind.find_images(roots)
            GLib.idle_add(self._found, res, roots)
        threading.Thread(target=work, daemon=True).start()

    def _found(self, res, roots):
        self._searching = False
        self.spin.stop()
        self.b_find.set_sensitive(True)
        self._res, self._roots = res, len(roots)
        self._show_found()
        return False

    def _show_found(self):
        c = self.found.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.found.remove(c)
            c = n
        if self._searching:
            return
        allow = self.sw_inst.get_active()
        shown = [f for f in self._res if allow or f.kind == "copy"]
        hidden = len(self._res) - len(shown)
        if not shown:
            self.found_msg.set_label(tr("mo_found_none", n=self._roots) + (" " + tr("mo_hidden", n=hidden) if hidden else ""))
            return
        self.found_msg.set_label(tr("mo_found_n", n=len(shown), m=self._roots) + (" " + tr("mo_hidden", n=hidden) if hidden else ""))
        for f in shown:
            r = Gtk.Box(spacing=12, css_classes=["ui-card"])
            r.append(Gtk.Image(icon_name="media-optical-symbolic" if f.kind == "install" else "media-floppy-symbolic",
                               pixel_size=28))
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
            v.append(Gtk.Label(label=os.path.basename(f.path), xalign=0, ellipsize=3, css_classes=["heading"]))
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(f.mtime))
            tag = (tr("mo_install_tag") + " · ") if f.kind == "install" else ""
            v.append(Gtk.Label(label=f"{tag}{human(f.size)} · {when} · {os.path.dirname(f.path)}", xalign=0, ellipsize=2,
                               tooltip_text=f.path, css_classes=["dim-label"]))
            r.append(v)
            b = Gtk.Button(label=tr("mo_connect"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda *_b, p=f.path: self.use(p))
            r.append(b)
            self.found.append(r)

    def _clear(self):
        c = self.list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.list.remove(c)
            c = n

    def _pick(self):
        if self.job is not None:
            return
        dlg = Gtk.FileDialog(title=tr("mo_pick"))
        flt = Gtk.FileFilter()
        flt.set_name("*.img *.raw *.dd *.iso")
        for e in im.EXTS:
            flt.add_pattern("*" + e)
            flt.add_pattern("*" + e.upper())
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(flt)
        dlg.set_filters(fl)
        dlg.set_default_filter(flt)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.use(f.get_path())
        dlg.open(self, None, done)

    def use(self, path):
        if self.loop:
            if self.result is not None:
                self.result.present()
            return self.h._info(tr("mo_already"))
        why = im.check_image(path)
        if why:
            return self.h._info(tr("mo_bad_" + why))
        try:
            script = im.mount_script(path)
        except ValueError as e:
            return self.h._info(str(e))
        self.path = path
        self.lbl.set_label(path)
        self.state.set_label(tr("mo_working"))
        self.state.set_css_classes(["heading"])
        self._lines = []
        self.b_pick.set_sensitive(False)
        job = Job(title=tr("mo_job", p=os.path.basename(path)), script=script, root=False, quiet=True,
                  on_done=self._mounted)
        job.line_cb = self._lines.append
        self.job = job
        self.win.runner.submit(job)

    def _mounted(self, _job):
        self.job = None
        self.b_pick.set_sensitive(True)
        text = "\n".join(self._lines)
        if "NO_UDISKS" in text:
            self.state.set_label(tr("mo_no_udisks"))
            self.state.set_css_classes(["heading", "error"])
            return
        loop, mounts, fails = im.parse_mount(text)
        self.loop, self.mounts, self.failed = loop, mounts, fails
        if not loop:
            self.state.set_label(tr("mo_fail"))
            self.state.set_css_classes(["heading", "error"])
            tail = "\n".join(x for x in self._lines[-3:] if x.strip())
            self.list.append(Gtk.Label(label=tail, xalign=0, wrap=True, selectable=True, css_classes=["dim-label"]))
            return
        self._open_result()

    def _open_result(self):
        if self.result is None:
            from .imgresult_win import ImageResultWindow
            self.result = ImageResultWindow(self, self.path, self.loop, self.mounts, self.failed)
        self.state.set_label(tr("mo_ok_short", n=len(self.mounts)) if self.mounts else tr("mo_nomount"))
        self.state.set_css_classes(["heading", "success" if self.mounts else "warning"])
        self.b_show.set_visible(True)
        self.result.present()

    def on_unmounted(self):
        """Результат отключил копию: возвращаемся к выбору."""
        self.loop, self.mounts, self.failed, self.result = "", [], [], None
        self.b_show.set_visible(False)
        self.lbl.set_label(tr("mo_none"))
        self.state.set_label(tr("mo_off_ok"))
        self.state.set_css_classes(["heading", "success"])
        self.present()

    def _on_close(self, *_):
        """Окно выбора только прячется: копия остаётся подключённой, окно с содержимым живёт отдельно."""
        if self.job is not None:
            return True
        self.set_visible(False)
        return True
