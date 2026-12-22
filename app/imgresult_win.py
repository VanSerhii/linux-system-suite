# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окно «Содержимое копии»: разделы подключённой копии, открытие папок, копирование, дальнейшие шаги."""
from __future__ import annotations

import os
import shutil

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from core import imgmount as im  # noqa: E402
from core.disk_model import human  # noqa: E402

from .i18n import tr  # noqa: E402
from .runner import DONE, Job  # noqa: E402


def _rd():
    from . import recover_disk
    return recover_disk


class ImageResultWindow(Adw.Window):
    def __init__(self, picker, path, loop, mounts, failed):
        super().__init__(title=tr("mr_title"), transient_for=picker.win, modal=False)
        self.set_default_size(860, 720)
        self.picker = picker
        self.h = picker.h
        self.win = picker.win
        self.path, self.loop, self.mounts, self.failed = path, loop, mounts, failed
        self.job = None
        self._lines = []
        self._copy_dest = ""
        self.connect("close-request", self._on_close)
        self.set_content(self._build())
        self._render()

    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=14,
                       margin_start=16, margin_end=16, vexpand=True)
        row = Gtk.Box(spacing=10, css_classes=["ui-card"])
        row.append(Gtk.Image(icon_name="media-floppy-symbolic", pixel_size=28))
        row.append(Gtk.Label(label=self.path, xalign=0, hexpand=True, ellipsize=2, tooltip_text=self.path,
                             css_classes=["heading"]))
        page.append(row)
        self.state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        page.append(self.state)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.prog = Gtk.ProgressBar(visible=False, show_text=True, css_classes=["rc-progress"])
        page.append(self.prog)
        bar = Gtk.Box(spacing=10)
        self.b_stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], visible=False)
        self.b_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        bar.append(self.b_stop)
        self.b_off = Gtk.Button(label=tr("mo_off"), css_classes=["btn-std"])
        self.b_off.connect("clicked", lambda *_: self._unmount())
        bar.append(self.b_off)
        page.append(bar)
        page.append(Gtk.Label(label=tr("mo_ro"), xalign=0, wrap=True, css_classes=["dim-label"]))
        root.append(page)
        return root

    def _clear(self):
        c = self.list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.list.remove(c)
            c = n

    def _render(self):
        self._clear()
        if self.mounts:
            self.state.set_label(tr("mo_ok", n=len(self.mounts)))
            self.state.set_css_classes(["heading", "success"])
        else:
            self.state.set_label(tr("mo_nomount"))
            self.state.set_css_classes(["heading", "warning"])
        for m in self.mounts:
            self.list.append(self._row(m))
        for dev, why in self.failed:
            self.list.append(Gtk.Label(label=tr("mo_part_fail", d=f"{dev}: {why}" if why else dev), xalign=0, wrap=True,
                                       selectable=True, css_classes=["dim-label"]))
        if self.failed:
            b = Gtk.Button(label=tr("mo_fallback"), css_classes=["btn-accent"], halign=Gtk.Align.START,
                           tooltip_text=tr("mo_fallback_hint"))
            b.connect("clicked", lambda *_: self._fallback())
            self.list.append(b)
            self.list.append(Gtk.Label(label=tr("mo_fallback_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.list.append(self._next_steps(bool(self.mounts)))

    def _fallback(self):
        if self.job is not None or not self.failed:
            return
        try:
            have = {m.device for m in self.mounts}
            script = im.fallback_script([d for d, _w in self.failed if d not in have], _rd()._user())
        except ValueError as e:
            return self.h._info(str(e))
        self._lines = []
        self.state.set_label(tr("mo_working"))
        job = Job(title=tr("mo_job_fb"), script=script, root=True, quiet=True, on_done=self._fallback_done)
        job.line_cb = self._lines.append
        self.job = job
        self.win.runner.submit(job)

    def _fallback_done(self, _job):
        self.job = None
        _l, mounts, fails = im.parse_mount("\n".join(self._lines))
        have = {m.device for m in self.mounts}
        self.mounts += [m for m in mounts if m.device not in have]
        self.failed = fails
        self._render()

    def _row(self, m):
        r = Gtk.Box(spacing=12, css_classes=["ui-card"])
        r.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=28))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=os.path.basename(m.point) or m.point, xalign=0, css_classes=["heading"]))
        v.append(Gtk.Label(label=f"{m.device} → {m.point}", xalign=0, ellipsize=2, css_classes=["dim-label"]))
        r.append(v)
        b = Gtk.Button(label=tr("mo_open"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_b, p=m.point: Gio.AppInfo.launch_default_for_uri("file://" + p, None))
        r.append(b)
        c = Gtk.Button(label=tr("mo_copy_all"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        c.connect("clicked", lambda *_b, mm=m: self._copy_all(mm))
        r.append(c)
        return r

    def _next_steps(self, has_mounts):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["ui-card"])
        box.append(Gtk.Label(label=tr("mo_next_title"), xalign=0, css_classes=["heading"]))
        box.append(Gtk.Label(label=tr("mo_next_ok" if has_mounts else "mo_next_none"), xalign=0, wrap=True,
                             css_classes=["dim-label"]))
        b = Gtk.Button(label=tr("mo_scan_deleted"), css_classes=["btn-accent" if not has_mounts else "btn-std"],
                       halign=Gtk.Align.START)
        b.connect("clicked", lambda *_: self._scan_deleted())
        box.append(b)
        return box

    def _scan_deleted(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            size = 0
        self.h.use_image(self.path, size)
        self.win.goto("tab_rec")
        self.win.present()

    # ---------- копирование всех файлов из копии ----------
    def _copy_all(self, m):
        if self.job is not None:
            return
        dlg = Gtk.FileDialog(title=tr("mo_copy_to"))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self._do_copy(m, f.get_path())
        dlg.select_folder(self, None, done)

    def _do_copy(self, m, dest):
        try:
            st = os.statvfs(m.point)
            used = (st.f_blocks - st.f_bfree) * st.f_frsize
            free = shutil.disk_usage(dest).free
        except OSError:
            return self.h._info(tr("mo_bad_bad"))
        if free < used:
            return self.h._info(tr("mo_copy_space", need=human(used), free=human(free)))
        try:
            script = im.copy_script(m.point, dest, os.path.basename(m.point) or "copy")
        except ValueError as e:
            return self.h._info(str(e))
        self._copy_dest = im.target_dir(dest, os.path.basename(m.point) or "copy")
        self._lines = []
        self.prog.set_visible(True)
        self.prog.set_fraction(0)
        self.prog.set_text("0%")
        self.b_stop.set_visible(True)
        self.state.set_label(tr("mo_copying", n=human(used)))
        self.state.set_css_classes(["heading"])
        job = Job(title=tr("mo_job_copy"), script=script, root=False, quiet=True, on_done=self._copied)
        job.line_cb = self._copy_line
        self.job = job
        self.win.runner.submit(job)

    def _copy_line(self, line):
        self._lines.append(line)
        p = im.parse_progress(line)
        if p is not None:
            self.prog.set_fraction(p / 100)
            self.prog.set_text(f"{p}%")

    def _copied(self, job):
        self.job = None
        self.prog.set_visible(False)
        self.b_stop.set_visible(False)
        ok = any(x.strip() == "RC=0" for x in self._lines)
        if job.state == DONE and ok:
            self.state.set_label(tr("mo_copy_ok", p=self._copy_dest))
            self.state.set_css_classes(["heading", "success"])
            b = Gtk.Button(label=tr("mo_open_result"), css_classes=["btn-accent"], halign=Gtk.Align.START)
            b.connect("clicked", lambda *_b, p=self._copy_dest: Gio.AppInfo.launch_default_for_uri("file://" + p, None))
            self.list.append(b)
        else:
            self.state.set_label(tr("mo_copy_fail"))
            self.state.set_css_classes(["heading", "error"])

    def _unmount(self):
        """Отключение: если есть подключения от администратора - один запрос пароля на всё; иначе пароль не нужен."""
        if self.job is not None or not self.loop:
            return
        try:
            if any(m.root for m in self.mounts):
                script, root = im.teardown_script(self.loop), True
            else:
                script, root = im.unmount_script(self.loop, self.mounts), False
        except ValueError as e:
            return self.h._info(str(e))
        self.b_off.set_sensitive(False)
        self.state.set_label(tr("mo_off_working"))
        self.state.set_css_classes(["heading"])
        self._lines = []
        job = Job(title=tr("mo_job_off"), script=script, root=root, quiet=True, on_done=self._unmounted)
        job.line_cb = self._lines.append
        self.job = job
        self.win.runner.submit(job)

    def _unmounted(self, _job):
        self.job = None
        text = "\n".join(self._lines)
        if any(x.strip() == "RC=0" for x in self._lines):
            self.picker.on_unmounted()
            self.set_visible(False)
            self.close()
        else:
            self.state.set_label(tr("mo_off_fail"))
            self.state.set_css_classes(["heading", "error"])
            self.list.append(Gtk.Label(label=text[-300:], xalign=0, wrap=True, selectable=True,
                                       css_classes=["dim-label"]))
        self.b_off.set_sensitive(True)

    def _on_close(self, *_):
        """Закрытие окна не отключает копию: она остаётся подключённой, вернуться можно из окна «Открыть копию диска»."""
        if self.job is not None:
            return True
        if self.loop:
            self.set_visible(False)
            return True
        return False
