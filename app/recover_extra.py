# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Дополнительные пути спасения: копия диска со SMART, починка диска (GPT/NTFS/ext), удалённые файлы NTFS с именами."""
from __future__ import annotations

import os
import shutil
import time

from gi.repository import Adw, Gio, GLib, Gtk

from core import imaging as im
from core import ntfsrec as nt
from core import recfiles as rf
from core import recover_logic as rl
from core import repair as rp
from core.disk_model import human

from .i18n import tr
from .runner import DONE, Job

SHOW = 300


def _rd():
    from . import recover_disk
    return recover_disk


def _show_loop():
    return bool(os.environ.get("SUITE_SHOW_LOOP"))


def _folder_row(host, get_dir, set_dir):
    """Строка «папка + Изменить…»; возвращает (строка, метка пути)."""
    row = Gtk.Box(spacing=10, css_classes=["ui-card"])
    row.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=24))
    lbl = Gtk.Label(label=get_dir(), xalign=0, hexpand=True, ellipsize=2, tooltip_text=get_dir())
    row.append(lbl)
    b = Gtk.Button(label=tr("rd_change"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)

    def pick(*_):
        dlg = Gtk.FileDialog(title=tr("rd_change"))
        dlg.set_initial_folder(Gio.File.new_for_path(get_dir() if os.path.isdir(get_dir()) else os.path.expanduser("~")))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                set_dir(f.get_path())
                lbl.set_label(f.get_path())
                lbl.set_tooltip_text(f.get_path())
        dlg.select_folder(host.win, None, done)
    b.connect("clicked", pick)
    row.append(b)
    return row


# =====================================================================  копия диска
class ImagePage:
    def __init__(self, host):
        self.h = host
        self.win = host.win
        self.sel = None
        self.job = None
        self.outdir = os.path.expanduser("~/Disk_Images")
        self._paths = {}
        self._hl = []
        self._res = {}
        self._t0 = 0.0
        self.img_path = None
        self._dir_lbl = None
        self.widget = self._build()

    def _build(self):
        h = self.h
        page = h._page()
        page.append(h._head(tr("im_title"), tr("im_sub")))
        page.append(Gtk.Label(label=tr("rd_resc_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        page.append(Gtk.Label(label=tr("im_step1"), xalign=0, css_classes=["heading"]))
        self.disk_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(self.disk_box)
        hb = Gtk.Box(spacing=10)
        self.b_health = Gtk.Button(label=tr("im_health"), css_classes=["btn-std"])
        self.b_health.connect("clicked", lambda *_: self._health())
        hb.append(self.b_health)
        page.append(hb)
        self.health = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["heading"])
        self.health_d = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["dim-label"])
        page.append(self.health)
        page.append(self.health_d)

        page.append(Gtk.Label(label=tr("im_step2"), xalign=0, css_classes=["heading"]))
        row = _folder_row(h, lambda: self.outdir, self._set_dir)
        self._dir_lbl = row.get_first_child().get_next_sibling()
        page.append(row)
        self.out_state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        page.append(self.out_state)
        self.sugg = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.append(self.sugg)
        rr = Gtk.Box(spacing=10)
        self.retry = Gtk.Switch(valign=Gtk.Align.CENTER)
        rr.append(self.retry)
        rr.append(Gtk.Label(label=tr("im_retry"), xalign=0, hexpand=True, wrap=True))
        page.append(rr)
        page.append(Gtk.Label(label=tr("im_retry_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))

        btns = Gtk.Box(spacing=10, margin_top=4)
        self.b_start = Gtk.Button(label=tr("im_start"), css_classes=["btn-accent"])
        self.b_start.connect("clicked", lambda *_: self._start())
        self.b_stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], sensitive=False)
        self.b_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        self.b_search = Gtk.Button(label=tr("im_search"), css_classes=["btn-std"], visible=False)
        self.b_search.connect("clicked", lambda *_: self.h.use_image(self.img_path, self._res.get("total", 0)))
        self.b_open = Gtk.Button(label=tr("im_open_disk"), css_classes=["btn-std"], visible=False)
        self.b_open.connect("clicked", lambda *_: self.h.open_mount(self.img_path or ""))
        for b in (self.b_start, self.b_stop, self.b_search, self.b_open):
            btns.append(b)
        page.append(btns)
        self.prog = Gtk.ProgressBar(visible=False, show_text=True, css_classes=["rc-progress"])
        page.append(self.prog)
        self.res = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["heading"])
        self.res_d = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["dim-label"], selectable=True)
        page.append(self.res)
        page.append(self.res_d)
        return h._scroll(page)

    def _set_dir(self, p):
        self.outdir = p
        self._check_out()

    def refresh(self, txt):
        rd = _rd()
        disks = rl.parse_disks(txt, _show_loop())
        parts = rl.parse_lsblk(txt, _show_loop())
        keep = self.sel.path if self.sel else None
        self.sel = next((d for d in disks if d.path == keep), None)
        rd._clear(self.disk_box)
        if not disks:
            self.disk_box.append(Gtk.Label(label=tr("rd_no_parts"), css_classes=["empty-state"], margin_top=20,
                                           margin_bottom=20))
        else:
            self.disk_box.append(rd._disk_map(parts, disks, "disk", self.sel, self._pick))
        self._check_out()

    def _pick(self, d):
        self.sel = d
        self.health.set_visible(False)
        self.health_d.set_visible(False)
        self._check_out()

    def _check_out(self):
        _rd()._clear(self.sugg)
        if not self.sel:
            self.out_state.set_label(tr("im_out_wait"))
            self.out_state.set_css_classes(["dim-label"])
            return
        why = im.check_dest(self.sel.path, self.sel.size, self.outdir, _rd()._dev_of)
        if not why:
            self.out_state.set_label("✓ " + tr("im_out_ok"))
            self.out_state.set_css_classes(["heading", "success"])
            return
        try:
            free = shutil.disk_usage(self.outdir if os.path.isdir(self.outdir) else "/").free
        except OSError:
            free = 0
        self.out_state.set_label("✗ " + tr("im_out_" + why, d=self.sel.path, need=human(self.sel.size), free=human(free)))
        self.out_state.set_css_classes(["heading", "error"])
        if why in ("same_disk", "no_space"):
            self._suggest()

    def _suggest(self):
        try:
            with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
                mounts = im.read_mounts(fh.read())
        except OSError:
            mounts = []
        cands = im.dest_candidates(self.sel.path, self.sel.size, mounts, _rd()._dev_of,
                                   lambda p: shutil.disk_usage(p).free)
        if not cands:
            self.sugg.append(Gtk.Label(label=tr("im_no_cand", need=human(self.sel.size)), xalign=0, wrap=True,
                                       css_classes=["dim-label"]))
            return
        self.sugg.append(Gtk.Label(label=tr("im_cand"), xalign=0, css_classes=["dim-label"]))
        for mp, fr in cands[:4]:
            b = Gtk.Button(label=f"{mp} · {tr('im_free', f=human(fr))}", css_classes=["btn-std"], halign=Gtk.Align.START)
            b.connect("clicked", lambda _b, m=mp: self._use_dir(m))
            self.sugg.append(b)

    def _use_dir(self, m):
        self.outdir = m
        if self._dir_lbl:
            self._dir_lbl.set_label(m)
            self._dir_lbl.set_tooltip_text(m)
        self._check_out()

    # ---------- здоровье ----------
    def _health(self):
        if not self.sel:
            return self.h._info(tr("im_need_disk"))
        self._hl = []
        self.health.set_visible(True)
        self.health.set_label(tr("im_health_run"))
        self.health_d.set_visible(False)
        self.b_health.set_sensitive(False)
        job = Job(title=tr("im_job_health", d=self.sel.path), script=im.smart_script(self.sel.path), root=True,
                  quiet=True, on_done=self._health_done)
        job.line_cb = self._hl.append
        self.win.runner.submit(job)

    def _health_done(self, job):
        self.b_health.set_sensitive(True)
        info = im.parse_smart("\n".join(self._hl))
        if self.sel and self.sel.path.startswith("/dev/loop"):
            self.health.set_label(tr("im_h_loop"))
            self.health.set_css_classes(["heading", "success"])
            self.health_d.set_visible(False)
            return
        if info["nosmart"]:
            self.health.set_label(tr("im_h_nosmart"))
            self.health.set_css_classes(["heading", "error"])
            return
        v = info["verdict"]
        self.health.set_label(tr("im_h_" + v))
        self.health.set_css_classes(["heading", {"ok": "success", "warn": "warning", "bad": "error"}.get(v, "dim-label")])
        det = []
        if v != "unknown":
            det.append(tr("im_h_det", r=info["realloc"], p=info["pending"], u=info["uncorr"]))
            if info["temp"] is not None:
                det.append(tr("im_h_temp", t=info["temp"]))
            if info["hours"] is not None:
                det.append(tr("im_h_hours", h=info["hours"]))
        self.health_d.set_label(" · ".join(det))
        self.health_d.set_visible(bool(det))

    # ---------- копирование ----------
    def _start(self):
        if self.job is not None:
            return
        d = self.sel
        if not d:
            return self.h._info(tr("im_need_disk"))
        why = im.check_dest(d.path, d.size, self.outdir, _rd()._dev_of)
        if why:
            return self.h._info(tr("im_out_" + why))
        if not shutil.which("ddrescue"):
            return self.h._info(tr("im_missing"))
        old = self._paths.get(d.path)
        if old and old[0] == self.outdir and os.path.exists(old[2]):
            img, mp = old[1], old[2]
        else:
            img, mp = im.image_paths(d.model or os.path.basename(d.path), d.path, self.outdir)
        self._paths[d.path] = (self.outdir, img, mp)
        try:
            script = im.image_script(d.path, img, mp, d.sector, _rd()._user(), self.retry.get_active())
        except ValueError as e:
            return self.h._info(str(e))
        self._res = {}
        self.img_path = img
        self.b_start.set_sensitive(False)
        self.b_stop.set_sensitive(True)
        self.b_search.set_visible(False)
        self.b_open.set_visible(False)
        self.res.set_visible(True)
        self.res.set_label(tr("im_path", p=img))
        self.res.set_css_classes(["heading"])
        self.res_d.set_visible(False)
        self.prog.set_visible(True)
        self.prog.set_fraction(0)
        self._t0 = time.monotonic()
        self.prog.set_text(_rd()._eta_text(0, self._t0))
        job = Job(title=tr("im_job", d=d.path), script=script, root=True, quiet=True, on_done=self._done)
        job.line_cb = self._line
        self.job = job
        self.win.runner.submit(job)

    def _line(self, line):
        line = line.strip()
        if line.startswith("PROGRESS "):
            try:
                f = min(1.0, max(0.0, int(line[9:]) / 100))
            except ValueError:
                return
            self.prog.set_fraction(f)
            self.prog.set_text(_rd()._eta_text(f, self._t0))
        else:
            for k in ("RESCUED", "TOTAL"):
                if line.startswith(k + " "):
                    try:
                        self._res[k.lower()] = int(line.split()[1])
                    except (ValueError, IndexError):
                        pass
            if line.startswith("RC="):
                self._res["rc"] = line[3:]

    def _done(self, job):
        self.job = None
        self.b_start.set_sensitive(True)
        self.b_stop.set_sensitive(False)
        self.prog.set_visible(False)
        ok, total = self._res.get("rescued", 0), self._res.get("total", 0)
        if job.state == DONE and total:
            pct = int(ok * 100 / total)
            self.res.set_label(tr("im_done", ok=human(ok), total=human(total), pct=pct))
            self.res.set_css_classes(["heading", "success"])
            bad = total - ok
            self.res_d.set_label((tr("im_done_bad", bad=human(bad)) + "\n" if bad > 0 else "") + tr("im_path", p=self.img_path))
            self.res_d.set_visible(True)
            self.b_search.set_visible(ok > 0)
            self.b_open.set_visible(ok > 0)
            if bad <= 0:
                self._paths.pop(self.sel.path if self.sel else "", None)
        elif job.state != DONE and (ok or os.path.exists(self.img_path or "")):
            self.res.set_label(tr("im_resume"))
            self.res.set_css_classes(["heading", "warning"])
            self.res_d.set_visible(False)
        else:
            tail = "\n".join(x for x in job.tail[-4:] if x.strip())
            self.res.set_label(tr("im_failed"))
            self.res.set_css_classes(["heading", "error"])
            self.res_d.set_label(tail)
            self.res_d.set_visible(bool(tail))
        self.win.set_status(self.res.get_label().split("\n")[0])


# =====================================================================  починка диска
def _finding(title, state, text, fix=None, target=""):
    return {"title": title, "state": state, "text": text, "fix": fix, "target": target}


class RepairPage:
    def __init__(self, host):
        self.h = host
        self.win = host.win
        self.sel = None
        self.job = None
        self._txt = ""
        self._lines = []
        self.widget = self._build()

    def _build(self):
        h = self.h
        page = h._page()
        page.append(h._head(tr("rf_title"), tr("rf_sub")))
        page.append(Gtk.Label(label=tr("rf_step1"), xalign=0, css_classes=["heading"]))
        self.disk_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(self.disk_box)
        self.b_check = Gtk.Button(label=tr("rf_check"), css_classes=["btn-accent"], halign=Gtk.Align.START)
        self.b_check.connect("clicked", lambda *_: self._check())
        page.append(self.b_check)
        self.state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"], visible=False)
        page.append(self.state)
        self.res_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.res_box)
        return h._scroll(page)

    def refresh(self, txt):
        rd = _rd()
        self._txt = txt
        disks = rl.parse_disks(txt, _show_loop())
        parts = rl.parse_lsblk(txt, _show_loop())
        keep = self.sel.path if self.sel else None
        self.sel = next((d for d in disks if d.path == keep), None)
        rd._clear(self.disk_box)
        if not disks:
            self.disk_box.append(Gtk.Label(label=tr("rd_no_parts"), css_classes=["empty-state"], margin_top=20,
                                           margin_bottom=20))
        else:
            self.disk_box.append(rd._disk_map(parts, disks, "disk", self.sel, self._pick))

    def _pick(self, d):
        self.sel = d

    def _check(self):
        if self.job is not None:
            return
        d = self.sel
        if not d:
            return self.h._info(tr("rf_need_disk"))
        parts = [p for p in rl.parse_lsblk(self._txt, _show_loop()) if p.disk == d.path and p.kind == "part"]
        self._pre, checks = [], []
        for p in parts:
            kind = "ntfs" if p.fstype == "ntfs" else ("ext" if p.fstype in ("ext2", "ext3", "ext4") else None)
            if not kind and not p.fstype and p.size > (1 << 20):
                kind = "probe"            # файловую систему определить не удалось: возможно, повреждён заголовок
            if not kind:
                continue
            if p.mounted:
                self._pre.append(_finding(tr("rf_part", n=p.name.replace("/dev/", ""), fs=p.fstype.upper()), "info", tr("rf_mounted")))
            else:
                checks.append((kind, p.path))
        has_gpt = d.pttype == "gpt"
        self._parts = {p.path: p for p in parts}
        if not has_gpt and not checks and not self._pre:
            return self.h._info(tr("rf_none"))
        self._lines = []
        _rd()._clear(self.res_box)
        self.state.set_visible(True)
        self.state.set_label(tr("rd_running"))
        self.b_check.set_sensitive(False)
        self._cur = d
        job = Job(title=tr("rf_job", d=d.path), script=rp.diag_script(d.path, has_gpt, checks), root=True, quiet=True,
                  on_done=self._checked)
        job.line_cb = self._lines.append
        self.job = job
        self.win.runner.submit(job)

    def _checked(self, job):
        self.job = None
        self.b_check.set_sensitive(True)
        d = self._cur
        finds = list(self._pre)
        for kind, path, text in rp.split_sections(self._lines):
            if kind == "gpt":
                finds.append(self._gpt_finding(d, rp.parse_gpt(text)))
            elif kind == "ntfs":
                finds.append(self._ntfs_finding(path, rp.parse_ntfs(text)))
            elif kind == "ext":
                finds.append(self._ext_finding(path, rp.parse_ext(text)))
            elif kind == "probe":
                finds.append(self._probe_finding(path, rp.parse_probe(text)))
        rd = _rd()
        rd._clear(self.res_box)
        bad = sum(1 for f in finds if f["state"] == "bad")
        self.state.set_visible(True)
        self.state.set_label(tr("rf_ok") if not bad and finds else (tr("rf_bad") + f": {bad}" if bad else tr("rf_none")))
        self.state.set_css_classes(["heading", "success" if not bad else "warning"])
        for f in finds:
            self.res_box.append(self._card(f))
        self.win.set_status(self.state.get_label())

    def _gpt_finding(self, d, g):
        t = tr("rf_gpt")
        st = g["state"]
        if st == "notool":
            return _finding(t, "info", tr("rf_notool", c="gdisk"))
        if st == "ok":
            return _finding(t, "ok", tr("rf_gpt_ok"))
        if st == "problem":
            txt = tr("rf_gpt_main") if g["main_bad"] else tr("rf_gpt_backup")
            if d.mounted:
                return _finding(t, "bad", txt + "\n" + tr("rf_disk_mounted"))
            return _finding(t, "bad", txt, ("gpt", d.path, g["main_bad"], g["backup_bad"]), d.path)
        return _finding(t, "info", tr("rf_gpt_nogpt") if st == "nogpt" else tr("rf_gpt_unknown"))

    def _title_of(self, path):
        p = self._parts.get(path)
        return tr("rf_part", n=os.path.basename(path), fs=(p.fstype if p else "").upper())

    def _ntfs_finding(self, path, n):
        t = self._title_of(path)
        st = n["state"]
        if st == "notool":
            return _finding(t, "info", tr("rf_notool", c="ntfs-3g"))
        if n["hibernated"]:
            return _finding(t, "info", tr("rf_ntfs_hib"))
        if st == "ok":
            return _finding(t, "ok", tr("rf_ntfs_ok"))
        if st == "dirty":
            return _finding(t, "info", tr("rf_ntfs_dirty"))
        if st == "problem":
            return _finding(t, "bad", tr("rf_ntfs_bad"), ("ntfs", path), path)
        return _finding(t, "info", tr("rf_unknown"))

    def _probe_finding(self, path, found):
        t = tr("rf_part_raw", n=os.path.basename(path))
        if found == "ext":
            return _finding(t, "bad", tr("rf_raw_ext"), ("ext", path, True), path)
        if found == "ntfs":
            return _finding(t, "bad", tr("rf_raw_ntfs"), ("ntfs", path), path)
        return _finding(t, "info", tr("rf_raw_none"))

    def _ext_finding(self, path, e):
        t = self._title_of(path)
        st = e["state"]
        if st == "notool":
            return _finding(t, "info", tr("rf_notool", c="e2fsprogs"))
        if st == "ok":
            return _finding(t, "ok", tr("rf_ext_ok"))
        if st == "problem":
            return _finding(t, "bad", tr("rf_ext_sb") if e["sb_bad"] else tr("rf_ext_bad"), ("ext", path, e["sb_bad"]), path)
        return _finding(t, "info", tr("rf_unknown"))

    def _card(self, f):
        card = Gtk.Box(spacing=12, css_classes=["ui-card"])
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=f["title"], xalign=0, css_classes=["heading"]))
        v.append(Gtk.Label(label=f["text"], xalign=0, wrap=True, css_classes=["dim-label"]))
        card.append(v)
        badge = {"ok": ("rf_ok", "ui-badge-ok"), "bad": ("rf_bad", "ui-badge-warn"), "info": ("rf_info", "ui-badge-new")}[f["state"]]
        card.append(Gtk.Label(label=tr(badge[0]), css_classes=[badge[1]], valign=Gtk.Align.CENTER))
        if f["fix"]:
            b = Gtk.Button(label=tr("rf_fix"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda *_: self._ask_fix(f))
            card.append(b)
        return card

    # ---------- исправление ----------
    def _script_for(self, fix):
        if fix[0] == "gpt":
            return rp.gpt_repair_script(fix[1], fix[2], fix[3])
        if fix[0] == "ntfs":
            return rp.ntfs_repair_script(fix[1])
        return rp.ext_repair_script(fix[1], fix[2])

    def _ask_fix(self, f):
        if self.job is not None:
            return
        try:
            script = self._script_for(f["fix"])
        except ValueError as e:
            return self.h._info(str(e))
        name = os.path.basename(f["target"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=tr("rf_confirm_body"), xalign=0, wrap=True, max_width_chars=60))
        box.append(Gtk.Label(label=tr("type_confirm", n=name), xalign=0, wrap=True))
        entry = Gtk.Entry()
        box.append(entry)
        dlg = Adw.MessageDialog.new(self.win, tr("rf_confirm_title", t=f["title"]), "")
        dlg.set_extra_child(box)
        dlg.add_response("no", tr("btn_cancel"))
        dlg.add_response("img", tr("rf_confirm_img"))
        dlg.add_response("yes", tr("rf_confirm_go"))
        dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("no")
        dlg.set_response_enabled("yes", False)
        entry.connect("changed", lambda e: dlg.set_response_enabled("yes", e.get_text().strip() == name))

        def go(_d, r):
            if r == "img":
                return self.h._go("image")
            if r != "yes":
                return
            self._lines = []
            self.b_check.set_sensitive(False)
            job = Job(title=tr("rf_fixjob", t=f["title"]), script=script, root=True, quiet=True, on_done=self._fixed)
            job.line_cb = self._lines.append
            self.job = job
            self.win.runner.submit(job)
        dlg.connect("response", go)
        dlg.present()

    def _fixed(self, job):
        self.job = None
        self.b_check.set_sensitive(True)
        text = "\n".join(self._lines)
        okrc = "RC=0" in text
        bk = next((x[7:].strip() for x in self._lines if x.startswith("BACKUP ")), "—")
        if job.state == DONE and okrc:
            self.h._info(tr("rf_fix_done_body", b=bk), tr("rf_fixed"))
        else:
            tail = "\n".join(x for x in self._lines[-6:] if x.strip()) or "\n".join(job.tail[-4:])
            self.h._info(tail, tr("rf_fix_failed"))
        self.h.refresh()
        self._check()


# =====================================================================  удалённые файлы NTFS с именами
def start_ntfs(host):
    p = host.sel_part
    if p.kind != "image" and p.fstype != "ntfs":
        return host._info(tr("nt_not_ntfs"))
    if not shutil.which("ntfsundelete"):
        return host._info(tr("nt_notool"))
    lines = []
    force = bool(p.mounted)
    host.b_start.set_sensitive(False)
    host.b_stop.set_sensitive(True)
    host.prog.set_visible(True)
    host.found.set_visible(True)
    host.found.set_label(tr("rd_running"))
    timer = [GLib.timeout_add(300, lambda: (host.prog.pulse(), True)[1])]

    def done(job):
        if timer[0]:
            GLib.source_remove(timer[0])
            timer[0] = 0
        host.job = None
        host.b_start.set_sensitive(True)
        host.b_stop.set_sensitive(False)
        host.prog.set_visible(False)
        why = nt.scan_failed(lines)
        items = nt.parse_scan(lines)
        if job.state != DONE and not items:
            host.found.set_label(tr("rd_failed"))
        elif why and not items:
            host.found.set_label(tr("nt_" + why))
        elif not items:
            host.found.set_label(tr("nt_none"))
        else:
            host.found.set_label(tr("nt_found", n=len(items)))
            NtfsWindow(host.win, p, items, host.outdir, force).present()
        host.win.set_status(host.found.get_label())
    job = Job(title=tr("nt_job", p=p.path), script=nt.scan_script(p.path, force), root=True, quiet=True, on_done=done)
    job.line_cb = lines.append
    host.job = job
    host.win.runner.submit(job)


class NtfsWindow(Adw.Window):
    FAMS = ["all", "photo", "video", "audio", "doc", "archive", "other"]

    def __init__(self, win, src, items, outdir, force):
        super().__init__(transient_for=win, modal=False, default_width=980, default_height=700, title=tr("nt_title"))
        self.win, self.src, self.items, self.outdir, self.force = win, src, items, outdir, force
        self.family, self.query, self.whole = "all", "", True
        self.checked = set()
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        tv.set_content(self._build())
        self.set_content(tv)
        self._fill()

    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=12,
                       margin_start=14, margin_end=14)
        root.append(Gtk.Label(label=tr("nt_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        bar = Gtk.Box(spacing=8)
        self.dd = Gtk.DropDown.new_from_strings([tr("rr_f_" + f) for f in self.FAMS])
        self.dd.connect("notify::selected", self._on_family)
        bar.append(self.dd)
        self.search = Gtk.SearchEntry(placeholder_text=tr("nt_filter"), hexpand=True)
        self.search.connect("search-changed", self._on_search)
        bar.append(self.search)
        self.chk_whole = Gtk.CheckButton(label=tr("nt_whole"), active=True)
        self.chk_whole.connect("toggled", self._on_whole)
        bar.append(self.chk_whole)
        root.append(bar)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        root.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.listbox))
        foot = Gtk.Box(spacing=8)
        b_all = Gtk.Button(label=tr("rr_select_all"), css_classes=["btn-std"])
        b_all.connect("clicked", lambda *_: self._select(True))
        b_none = Gtk.Button(label=tr("rr_select_none"), css_classes=["btn-std"])
        b_none.connect("clicked", lambda *_: self._select(False))
        self.sel_lbl = Gtk.Label(xalign=0, hexpand=True, css_classes=["dim-label"])
        self.b_rest = Gtk.Button(label=tr("nt_restore"), css_classes=["btn-accent"], sensitive=False)
        self.b_rest.connect("clicked", lambda *_: self._restore())
        for w in (b_all, b_none, self.sel_lbl, self.b_rest):
            foot.append(w)
        root.append(foot)
        return root

    def _visible(self):
        return nt.filter_items(self.items, self.family, self.query, self.whole)

    def _fill(self):
        lb = self.listbox
        child = lb.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt
        vis = self._visible()
        if not vis:
            lb.append(Gtk.Label(label=tr("rr_none"), wrap=True, css_classes=["empty-state"], margin_top=30, margin_bottom=30))
        for it in vis[:SHOW]:
            lb.append(self._row(it))
        if len(vis) > SHOW:
            lb.append(Gtk.Label(label=tr("nt_more", n=len(vis) - SHOW), css_classes=["dim-label"], margin_top=8))
        self._upd()

    def _row(self, it):
        h = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6, margin_start=8, margin_end=8)
        chk = Gtk.CheckButton(active=it.inode in self.checked, valign=Gtk.Align.CENTER)
        chk.connect("toggled", lambda c, i=it: self._toggle(i, c.get_active()))
        h.append(chk)
        h.append(Gtk.Image(icon_name="text-x-generic-symbolic", pixel_size=24))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=it.name, xalign=0, ellipsize=3))
        v.append(Gtk.Label(label=f"{tr('rr_f_' + it.family)} · {it.date} · {human(it.size)}", xalign=0, css_classes=["dim-label"]))
        h.append(v)
        if it.pct >= 100:
            h.append(Gtk.Label(label=tr("nt_whole_b"), css_classes=["ui-badge-ok"], valign=Gtk.Align.CENTER))
        else:
            h.append(Gtk.Label(label=tr("nt_part_b", p=it.pct), css_classes=["ui-badge-warn"], valign=Gtk.Align.CENTER))
        row = Gtk.ListBoxRow()
        row.set_child(h)
        row._chk = chk
        row._it = it
        return row

    def _on_family(self, dd, _p):
        self.family = self.FAMS[dd.get_selected()]
        self._fill()

    def _on_search(self, e):
        self.query = e.get_text()
        self._fill()

    def _on_whole(self, c):
        self.whole = c.get_active()
        self._fill()

    def _toggle(self, it, on):
        (self.checked.add if on else self.checked.discard)(it.inode)
        self._upd()

    def _select(self, on):
        for it in self._visible()[:SHOW]:
            (self.checked.add if on else self.checked.discard)(it.inode)
        child = self.listbox.get_first_child()
        while child is not None:
            if hasattr(child, "_chk"):
                child._chk.set_active(on)
            child = child.get_next_sibling()
        self._upd()

    def _sel(self):
        return [i for i in self.items if i.inode in self.checked]

    def _upd(self):
        sel = self._sel()
        self.sel_lbl.set_label(tr("nt_sel", n=len(sel), size=human(sum(i.size for i in sel))))
        self.b_rest.set_sensitive(bool(sel))

    def _restore(self):
        sel = self._sel()
        try:
            script = nt.restore_script(self.src.path, sel, self.outdir, _rd()._user(), self.force)
        except ValueError as e:
            return self._msg(str(e))
        self.b_rest.set_sensitive(False)
        lines = []

        def done(job):
            self.b_rest.set_sensitive(True)
            n = sum(1 for x in lines if x.startswith("OK "))
            dest = self.outdir.rstrip("/") + "/NTFS_restored"
            d = Adw.MessageDialog.new(self, tr("nt_done", n=n, t=len(sel)), tr("nt_done_body", p=dest))
            d.add_response("ok", tr("ok"))
            d.add_response("open", tr("nt_open"))
            d.connect("response", lambda _d, r: rf_open(dest) if r == "open" else None)
            d.present()
        job = Job(title=tr("nt_restore_job"), script=script, root=True, quiet=True, on_done=done)
        job.line_cb = lines.append
        self.win.runner.submit(job)

    def _msg(self, text):
        d = Adw.MessageDialog.new(self, None, text)
        d.add_response("ok", tr("ok"))
        d.present()


def rf_open(path):
    try:
        Gio.AppInfo.launch_default_for_uri("file://" + path, None)
    except GLib.Error:
        pass


_ = rf
