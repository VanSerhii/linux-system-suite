# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окно «Образы и клонирование»: снять образ диска/раздела в файл, восстановить образ на диск, клонировать диск на диск.

Запись на диск - только после подробного подтверждения (что было → что станет, имя диска вручную), а сам скрипт
повторяет все проверки и после записи читает цель обратно и сверяет.
"""
from __future__ import annotations

import datetime
import os
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from core import diskimage as di  # noqa: E402
from core import recover_logic as rl  # noqa: E402
from core.disk_model import human  # noqa: E402

from .i18n import tr  # noqa: E402
from .runner import Job  # noqa: E402


def _rd():
    from . import recover_disk
    return recover_disk


class Cand:
    """Устройство, которое можно выбрать: диск целиком или раздел."""

    def __init__(self, path, size, mounted, title, model, whole, fstype=""):
        self.path, self.size, self.mounted, self.title = path, size, mounted, title
        self.model, self.whole, self.fstype = model, whole, fstype

    def line(self):
        st = "  ·  " + tr("di_busy") if self.mounted else ""
        return f"{self.title} — {human(self.size)} ({self.path}){st}"


def load_candidates():
    txt = _rd()._lsblk()
    show = bool(os.environ.get("SUITE_SHOW_LOOP"))
    out, parts = [], rl.parse_lsblk(txt, show)
    for d in rl.parse_disks(txt, show):
        out.append(Cand(d.path, d.size, d.mounted, tr("di_whole", n=_rd()._disk_title(d)), d.model, True))
        for p in parts:
            if p.disk == d.path and p.path != d.path:
                nm = p.label or p.name
                out.append(Cand(p.path, p.size, p.mounted, "    └ " + nm, d.model, False, p.fstype))
    return out, parts


class ImageToolsWindow(Adw.Window):
    def __init__(self, host, mode="create"):
        super().__init__(title=tr("di_title"), transient_for=host.win, modal=False)
        self.set_default_size(900, 760)
        self.h = host
        self.win = host.win
        self.job = None
        self.cands, self.parts = [], []
        self.folder = os.path.expanduser("~")
        self.image = ""
        self._last_out = ""
        self._t0 = 0.0
        self.connect("close-request", self._on_close)
        self.set_content(self._build())
        self.reload()
        self.show_mode(mode)

    # ---------- построение ----------
    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=14,
                       margin_start=16, margin_end=16, vexpand=True)
        bar = Gtk.Box(spacing=8)
        self.mode_btns = {}
        group = None
        for m in ("create", "restore", "clone"):
            b = Gtk.ToggleButton(label=tr("di_m_" + m), css_classes=["btn-std"])
            if group is None:
                group = b
            else:
                b.set_group(group)
            b.connect("toggled", lambda btn, mm=m: btn.get_active() and self.show_mode(mm))
            bar.append(b)
            self.mode_btns[m] = b
        page.append(bar)
        self.sub = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.sub)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["ui-card"])
        # источник: устройство (создать/клон) или файл образа (восстановить)
        self.src_lbl = Gtk.Label(xalign=0, css_classes=["heading"])
        card.append(self.src_lbl)
        self.dd_src = Gtk.DropDown.new_from_strings([""])
        card.append(self.dd_src)
        self.img_row = Gtk.Box(spacing=10)
        self.img_lbl = Gtk.Label(label=tr("di_no_image"), xalign=0, hexpand=True, ellipsize=2)
        self.img_row.append(self.img_lbl)
        b = Gtk.Button(label=tr("di_pick_image"), css_classes=["btn-std"])
        b.connect("clicked", lambda *_: self._pick_image())
        self.img_row.append(b)
        bc = Gtk.Button(label=tr("cli_from_cloud"), css_classes=["btn-std"])
        bc.connect("clicked", lambda *_: self._cloud_down())
        self.img_row.append(bc)
        card.append(self.img_row)
        self.img_info = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        card.append(self.img_info)
        # куда
        self.dst_lbl = Gtk.Label(xalign=0, css_classes=["heading"])
        card.append(self.dst_lbl)
        self.dd_dst = Gtk.DropDown.new_from_strings([""])
        card.append(self.dd_dst)
        self.dd_dst.connect("notify::selected", lambda *_: self._dst_changed())
        self.dst_info = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        card.append(self.dst_info)
        # папка и имя (создание образа)
        self.out_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        fr = Gtk.Box(spacing=10)
        self.folder_lbl = Gtk.Label(xalign=0, hexpand=True, ellipsize=2)
        fr.append(self.folder_lbl)
        fb = Gtk.Button(label=tr("di_pick_folder"), css_classes=["btn-std"])
        fb.connect("clicked", lambda *_: self._pick_folder())
        fr.append(fb)
        self.out_box.append(Gtk.Label(label=tr("di_folder"), xalign=0, css_classes=["heading"]))
        self.out_box.append(fr)
        self.out_box.append(Gtk.Label(label=tr("di_name"), xalign=0, css_classes=["heading"]))
        self.e_name = Gtk.Entry(css_classes=["vw-entry"])
        self.out_box.append(self.e_name)
        sr = Gtk.Box(spacing=10)
        self.sw_gz = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        self.sw_gz.connect("notify::active", lambda *_: self._fix_ext())
        sr.append(self.sw_gz)
        sr.append(Gtk.Label(label=tr("di_gz"), xalign=0, hexpand=True, wrap=True))
        self.out_box.append(sr)
        card.append(self.out_box)
        page.append(card)
        self.dd_src.connect("notify::selected", lambda *_: self._src_changed())

        self.warn = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        page.append(self.warn)
        btns = Gtk.Box(spacing=10)
        self.b_start = Gtk.Button(label=tr("di_start"), css_classes=["btn-accent"])
        self.b_start.connect("clicked", lambda *_: self._start())
        self.b_stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], sensitive=False)
        self.b_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        b_re = Gtk.Button(label=tr("btn_refresh"), css_classes=["btn-std"])
        b_re.connect("clicked", lambda *_: self.reload())
        self.b_cloud = Gtk.Button(label=tr("cli_to_cloud"), css_classes=["btn-std"], visible=False)
        self.b_cloud.connect("clicked", lambda *_: self._cloud_up(self._last_out))
        for w in (self.b_start, self.b_stop, self.b_cloud, b_re):
            btns.append(w)
        page.append(btns)
        self.phase = Gtk.Label(xalign=0, css_classes=["heading"])
        page.append(self.phase)
        self.prog = Gtk.ProgressBar(visible=False, show_text=True, css_classes=["rc-progress"])
        page.append(self.prog)
        self.res = Gtk.Label(xalign=0, wrap=True, selectable=True, css_classes=["heading"])
        page.append(self.res)
        page.append(Gtk.Label(label=tr("di_safe"), xalign=0, wrap=True, css_classes=["dim-label"]))
        root.append(Gtk.ScrolledWindow(child=page, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        return root

    def reload(self):
        if self.job is not None:
            return
        self.cands, self.parts = load_candidates()
        self._fill_dd(self.dd_src, [c.line() for c in self.cands])
        self._fill_dd(self.dd_dst, [c.line() for c in self.cands])
        self._src_changed()

    @staticmethod
    def _fill_dd(dd, items):
        dd.set_model(Gtk.StringList.new(items or [tr("rd_no_parts")]))

    def preselect(self, path):
        """Выбирает диск или раздел источником (когда окно открыли из меню диска)."""
        for i, c in enumerate(self.cands):
            if c.path == path:
                self.dd_src.set_selected(i)
                break

    def show_mode(self, mode):
        self.mode = mode
        if not self.mode_btns[mode].get_active():
            self.mode_btns[mode].set_active(True)
        self.sub.set_label(tr("di_sub_" + mode))
        cr, rs = mode == "create", mode == "restore"
        self.src_lbl.set_label(tr("di_src_image") if rs else tr("di_src_dev"))
        self.dd_src.set_visible(not rs)
        self.img_row.set_visible(rs)
        self.img_info.set_visible(rs)
        self.dst_lbl.set_visible(not cr)
        self.dd_dst.set_visible(not cr)
        self.dst_info.set_visible(not cr)
        self.dst_lbl.set_label(tr("di_dst_restore") if rs else tr("di_dst_clone"))
        self.out_box.set_visible(cr)
        self.b_cloud.set_visible(cr)
        self.b_start.set_label(tr("di_start_" + mode))
        self.res.set_label("")
        self._src_changed()
        self._dst_changed()

    # ---------- выбор ----------
    def _cand(self, dd):
        i = dd.get_selected()
        return self.cands[i] if 0 <= i < len(self.cands) else None

    def _src_changed(self):
        if not hasattr(self, "mode") or self.mode == "restore":
            return
        c = self._cand(self.dd_src)
        if self.mode == "create" and c is not None:
            self._fix_ext(True)

    def _dst_changed(self):
        c = self._cand(self.dd_dst)
        if not hasattr(self, "mode") or self.mode == "create" or c is None:
            self.dst_info.set_label("")
            return
        inside = [p for p in self.parts if p.disk == c.path and p.path != c.path] if c.whole else \
            [p for p in self.parts if p.path == c.path]
        if inside:
            lines = [f"• {p.label or p.name} — {p.fstype or '?'}, {human(p.size)}" for p in inside]
            txt = tr("di_now_on") + "\n" + "\n".join(lines)
        else:
            txt = tr("di_empty_dst")
        self.dst_info.set_label(txt + ("\n" + tr("di_busy_hint") if c.mounted else ""))

    def _fix_ext(self, regen=False):
        c = self._cand(self.dd_src)
        gz = self.sw_gz.get_active()
        cur = self.e_name.get_text().strip()
        if regen or not cur:
            self.e_name.set_text(di.default_name(c.model if c else "", c.size if c else 0,
                                                 datetime.date.today().isoformat(), gz))
        else:
            base = cur[:-3] if cur.endswith(".gz") else cur
            self.e_name.set_text(base + (".gz" if gz else ""))
        self.folder_lbl.set_label(self.folder)

    def _pick_folder(self):
        dlg = Gtk.FileDialog(title=tr("di_pick_folder"))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.folder = f.get_path()
                self.folder_lbl.set_label(self.folder)
        dlg.select_folder(self, None, done)

    def _pick_image(self):
        dlg = Gtk.FileDialog(title=tr("di_pick_image"))
        flt = Gtk.FileFilter()
        flt.set_name("*.img *.img.gz")
        for e in ("*.img", "*.img.gz", "*.raw", "*.iso"):
            flt.add_pattern(e)
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(flt)
        dlg.set_filters(fl)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.set_image(f.get_path())
        dlg.open(self, None, done)

    def set_image(self, path):
        self.image = path
        self.img_lbl.set_label(os.path.basename(path))
        self.img_lbl.set_tooltip_text(path)
        meta = di.read_meta(path)
        if meta:
            self.img_info.set_label(tr("di_img_meta", size=human(int(meta.get("size", 0))),
                                       src=meta.get("model") or meta.get("source", "?"), d=meta.get("created", "?")))
        else:
            try:
                self.img_info.set_label(tr("di_img_nometa", size=human(os.path.getsize(path))))
            except OSError:
                self.img_info.set_label("")

    # ---------- облако ----------
    def _cloud_up(self, path):
        """Отправка в облако: последний созданный образ, а если его нет - файл образа на выбор."""
        from .cloud_dialogs import CloudImageDialog
        if path and os.path.isfile(path):
            return CloudImageDialog(self, "up", path).present()
        dlg = Gtk.FileDialog(title=tr("di_pick_image"))
        flt = Gtk.FileFilter()
        flt.set_name("*.img *.img.gz")
        for e in ("*.img", "*.img.gz", "*.raw", "*.iso"):
            flt.add_pattern(e)
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(flt)
        dlg.set_filters(fl)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                CloudImageDialog(self, "up", f.get_path()).present()
        dlg.open(self, None, done)

    def _cloud_down(self):
        from .cloud_dialogs import CloudImageDialog
        CloudImageDialog(self, "down", on_file=self.set_image).present()

    # ---------- запуск ----------
    def _info(self, text):
        self.h._info(text)

    def _start(self):
        if self.job is not None:
            return
        m = self.mode
        try:
            if m == "create":
                return self._start_create()
            if m == "restore":
                return self._start_restore()
            return self._start_clone()
        except ValueError as e:
            self._info(str(e))

    def _start_create(self):
        c = self._cand(self.dd_src)
        if c is None:
            return self._info(tr("im_need_disk"))
        if c.mounted:
            return self._info(tr("di_src_busy"))
        name = self.e_name.get_text().strip()
        if not name or "/" in name or name.startswith("."):
            return self._info(tr("di_bad_name"))
        out = os.path.join(self.folder, name)
        if os.path.exists(out):
            return self._info(tr("di_exists", n=name))
        self._pending_out = out
        sc = di.script("backup", c.path, out=out, compress=self.sw_gz.get_active(), model=c.model)
        self._go(sc, tr("di_job_create", d=c.path), tr("di_log_create", d=c.path, o=out))

    def _start_restore(self):
        if not self.image or not os.path.isfile(self.image):
            return self._info(tr("di_need_image"))
        t = self._cand(self.dd_dst)
        if t is None:
            return self._info(tr("im_need_disk"))
        meta = di.read_meta(self.image)
        size = int(meta.get("size", 0)) or (os.path.getsize(self.image) if not self.image.endswith(".gz") else 0)
        why = di.plan_restore(size, t.size, t.mounted)
        if why:
            return self._info(tr("di_plan_" + why, need=human(size), have=human(t.size)))
        sc = di.script("restore", self.image, dst=t.path)
        self._confirm(t, tr("di_from_image", n=os.path.basename(self.image), s=human(size)), sc,
                      tr("di_job_restore", d=t.path))

    def _start_clone(self):
        s, t = self._cand(self.dd_src), self._cand(self.dd_dst)
        if s is None or t is None:
            return self._info(tr("im_need_disk"))
        if s.path == t.path:
            return self._info(tr("di_plan_same", need="", have=""))
        if s.mounted:
            return self._info(tr("di_src_busy"))
        why = di.plan_restore(s.size, t.size, t.mounted)
        if why:
            return self._info(tr("di_plan_" + why, need=human(s.size), have=human(t.size)))
        sc = di.script("clone", s.path, dst=t.path)
        self._confirm(t, tr("di_from_dev", d=s.path, s=human(s.size)), sc, tr("di_job_clone", d=s.path, t=t.path))

    def _confirm(self, t, src_txt, script, title):
        """Подтверждение записи: что было → что станет, галочка и ввод имени устройства."""
        name = os.path.basename(t.path)
        inside = [p for p in self.parts if p.disk == t.path and p.path != t.path] if t.whole else \
            [p for p in self.parts if p.path == t.path]
        was = "\n".join(f"   • {p.label or p.name} ({p.fstype or '?'}, {human(p.size)})" for p in inside) or "   " + tr("di_empty_dst")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=tr("di_confirm", src=src_txt, dst=f"{t.title.strip(' └')} ({t.path}, {human(t.size)})",
                                      was=was), xalign=0, wrap=True, max_width_chars=70, selectable=True))
        chk = Gtk.CheckButton(label=tr("di_chk"))
        box.append(chk)
        box.append(Gtk.Label(label=tr("type_confirm", n=name), xalign=0, wrap=True))
        entry = Gtk.Entry()
        box.append(entry)
        dlg = Adw.MessageDialog.new(self, tr("di_confirm_title", d=t.path), "")
        dlg.set_extra_child(box)
        dlg.add_response("no", tr("btn_cancel"))
        dlg.add_response("yes", tr("di_do"))
        dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("no")
        dlg.set_response_enabled("yes", False)

        def upd(*_):
            dlg.set_response_enabled("yes", chk.get_active() and entry.get_text().strip() == name)
        chk.connect("toggled", upd)
        entry.connect("changed", upd)
        dlg.connect("response", lambda _d, r: self._go(script, title, title) if r == "yes" else None)
        dlg.present()

    def _go(self, script, title, log):
        self._rc = None
        self._phase = ""
        self.res.set_label("")
        self.warn.set_label("")
        self.b_start.set_sensitive(False)
        self.b_stop.set_sensitive(True)
        self.prog.set_visible(True)
        self.prog.set_fraction(0)
        self._t0 = time.monotonic()
        self.phase.set_label(log)
        job = Job(title=title, script=script, root=True, quiet=True, on_done=self._done)
        job.line_cb = self._line
        self._tail = []
        self.job = job
        self.win.runner.submit(job)

    def _line(self, line):
        kind, val = di.parse_line(line)
        if kind == "progress":
            try:
                f = min(100, max(0, int(val))) / 100
            except ValueError:
                return
            self.prog.set_fraction(f)
            self.prog.set_text(_rd()._eta_text(f, self._t0))
        elif kind == "phase":
            self.phase.set_label(tr("di_ph_" + val) if val in ("backup", "check_image", "write", "verify", "clone")
                                 else val)
            self._t0 = time.monotonic()
        elif kind == "rc":
            try:
                self._rc = int(val)
            except ValueError:
                self._rc = None
        elif kind == "text" and val:
            self._tail.append(val)

    def _done(self, job):
        from .runner import DONE
        self.job = None
        self.b_start.set_sensitive(True)
        self.b_stop.set_sensitive(False)
        self.prog.set_visible(False)
        self.phase.set_label("")
        rc = self._rc if self._rc is not None else (0 if job.state == DONE else None)
        key = di.result_key(rc)
        extra = ("\n" + "\n".join(self._tail[-3:])) if key != "ok" and self._tail else ""
        self.res.set_label(tr("di_res_" + key) + extra)
        if key == "ok":
            if self.mode == "create" and getattr(self, "_pending_out", "") and os.path.isfile(self._pending_out):
                self._last_out = self._pending_out
                self.res.set_label(self.res.get_label() + "\n" + tr("cli_offer"))
            self.win._disks_event()
            self.reload()

    def _on_close(self, *_a):
        if self.job is not None:
            self.h._info(tr("vw_busy"))
            return True
        self.h._iw = None
        return False
