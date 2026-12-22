# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окна резервных копий: редактор задания, список версий, обзор версии и восстановление."""
from __future__ import annotations

import os
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from core import backup as B  # noqa: E402
from core import backup_codec as C  # noqa: E402
from core import backup_jobs as J  # noqa: E402
from core import schedule as S  # noqa: E402
from core.disk_model import human  # noqa: E402

from .i18n import tr  # noqa: E402
from .runner import Job  # noqa: E402

COMP_ORDER = ["none", "zlib", "xz"]


def _rd():
    from . import recover_disk
    return recover_disk


def _pick_folder(parent, title, start, cb):
    dlg = Gtk.FileDialog(title=title)
    if start and os.path.isdir(start):
        dlg.set_initial_folder(Gio.File.new_for_path(start))

    def done(d, res):
        try:
            f = d.select_folder_finish(res)
        except GLib.Error:
            return
        if f and f.get_path():
            cb(f.get_path())
    dlg.select_folder(parent, None, done)


def _clear(box):
    c = box.get_first_child()
    while c:
        n = c.get_next_sibling()
        box.remove(c)
        c = n


def _snap_title(name):
    try:
        return time.strftime("%d.%m.%Y %H:%M", time.strptime(name, "%Y-%m-%d_%H-%M-%S"))
    except ValueError:
        return name


# ============================================================ редактор задания
class JobDialog(Adw.Window):
    def __init__(self, tab, job):
        super().__init__(title=tr("bk_edit_title" if job else "bk_new_title"), transient_for=tab.win, modal=True)
        self.set_default_size(620, 640)
        self.tab = tab
        self.job = job
        self.sources = list(job["sources"]) if job else []
        self.dest = job["dest"] if job else ""
        self.set_content(self._build())
        self._fill_sources()
        self._check()

    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=14,
                       margin_start=16, margin_end=16, vexpand=True)
        page.append(Gtk.Label(label=tr("bk_f_name"), xalign=0, css_classes=["heading"]))
        self.name = Gtk.Entry(text=self.job["name"] if self.job else "", placeholder_text=tr("bk_f_name_ph"))
        self.name.connect("changed", lambda *_: self._check())
        page.append(self.name)
        page.append(Gtk.Label(label=tr("bk_f_src"), xalign=0, css_classes=["heading"]))
        self.src_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.append(self.src_box)
        add = Gtk.Button(label=tr("bk_add_folder"), css_classes=["btn-std"], halign=Gtk.Align.START)
        add.connect("clicked", lambda *_: _pick_folder(self, tr("bk_add_folder"), os.path.expanduser("~"), self._add))
        page.append(add)
        self.dest_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.dest_box.append(Gtk.Label(label=tr("bk_f_dest"), xalign=0, css_classes=["heading"]))
        row = Gtk.Box(spacing=10, css_classes=["ui-card"])
        row.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=24))
        self.dest_lbl = Gtk.Label(label=self.dest or tr("bk_dest_none"), xalign=0, hexpand=True, ellipsize=2)
        row.append(self.dest_lbl)
        b = Gtk.Button(label=tr("rd_change"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: _pick_folder(self, tr("bk_f_dest"), self.dest or "/media", self._set_dest))
        row.append(b)
        self.dest_box.append(row)
        self.warn = Gtk.Label(xalign=0, wrap=True)
        self.dest_box.append(self.warn)
        kr = Gtk.Box(spacing=10)
        kr.append(Gtk.Label(label=tr("bk_f_keep"), xalign=0, hexpand=True, wrap=True))
        self.keep = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.keep.set_value(self.job["keep"] if self.job else 10)
        kr.append(self.keep)
        self.dest_box.append(kr)
        self.dest_box.append(Gtk.Label(label=tr("bk_f_keep_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        page.append(self.dest_box)
        page.append(Gtk.Label(label=tr("bk_f_excl"), xalign=0, css_classes=["heading"]))
        self.excl = Gtk.Entry(text=", ".join(self.job["excludes"] if self.job else B.DEFAULT_EXCLUDES))
        page.append(self.excl)
        page.append(Gtk.Label(label=tr("bk_f_excl_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.prot_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._build_protect(self.prot_box)
        page.append(self.prot_box)
        from .cloud_dialogs import CloudSection
        self.cloud = CloudSection(self, self.job)
        page.append(self.cloud.box)
        self._local_vis()
        # расписание
        page.append(Gtk.Label(label=tr("bk_f_sch"), xalign=0, css_classes=["heading"]))
        sch = S.normalize(self.job.get("schedule") if self.job else None)
        sr = Gtk.Box(spacing=10)
        self.sch_mode = Gtk.DropDown.new_from_strings([tr("bk_sch_m_" + m) for m in S.MODES])
        self.sch_mode.set_selected(S.MODES.index(sch["mode"]))
        self.sch_mode.connect("notify::selected", lambda *_: self._sch_vis())
        sr.append(self.sch_mode)
        self.sch_dow = Gtk.DropDown.new_from_strings([tr("bk_wd_%d" % i) for i in range(7)])
        self.sch_dow.set_selected(sch["dow"])
        sr.append(self.sch_dow)
        self.sch_at = Gtk.Label(label=tr("bk_sch_at"))
        sr.append(self.sch_at)
        self.sch_h = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.sch_h.set_value(sch["hour"])
        self.sch_h.set_width_chars(2)
        sr.append(self.sch_h)
        self.sch_colon = Gtk.Label(label=":")
        sr.append(self.sch_colon)
        self.sch_m = Gtk.SpinButton.new_with_range(0, 59, 1)
        self.sch_m.set_value(sch["minute"])
        self.sch_m.set_width_chars(2)
        sr.append(self.sch_m)
        page.append(sr)
        # свой график: дата в календаре, время выше, повтор
        self.sch_custom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.sch_custom.append(Gtk.Label(label=tr("bk_sch_pick_date"), xalign=0, css_classes=["dim-label"]))
        self.cal = Gtk.Calendar()
        if sch["date"]:
            y, m, d = (int(x) for x in sch["date"].split("-"))
            self.cal.select_day(GLib.DateTime.new_local(y, m, d, 0, 0, 0))
        self.sch_custom.append(self.cal)
        from .date_picker import DatePicker
        self.picker = DatePicker(sch["dates"])
        self.sch_custom.append(self.picker)
        self.picker_hint = Gtk.Label(label=tr("bk_sch_dates_hint"), xalign=0, wrap=True, css_classes=["dim-label"])
        self.sch_custom.append(self.picker_hint)
        rr = Gtk.Box(spacing=10)
        rr.append(Gtk.Label(label=tr("bk_sch_repeat")))
        self.sch_rep = Gtk.DropDown.new_from_strings([tr("bk_sch_r_" + r) for r in S.REPEATS])
        self.sch_rep.set_selected(S.REPEATS.index(sch["repeat"]))
        self.sch_rep.connect("notify::selected", lambda *_: self._sch_vis())
        rr.append(self.sch_rep)
        self.sch_ev1 = Gtk.Label(label=tr("bk_sch_every"))
        rr.append(self.sch_ev1)
        self.sch_every = Gtk.SpinButton.new_with_range(1, 365, 1)
        self.sch_every.set_value(sch["every"])
        rr.append(self.sch_every)
        self.sch_ev2 = Gtk.Label(label=tr("bk_sch_days_unit"))
        rr.append(self.sch_ev2)
        self.sch_custom.append(rr)
        self.sch_custom.append(Gtk.Label(label=tr("bk_sch_custom_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        page.append(self.sch_custom)
        page.append(Gtk.Label(label=tr("bk_f_sch_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self._sch_vis()
        self.err = Gtk.Label(xalign=0, wrap=True, css_classes=["error"])
        page.append(self.err)
        bar = Gtk.Box(spacing=10, halign=Gtk.Align.END, margin_top=6)
        c = Gtk.Button(label=tr("btn_cancel"), css_classes=["btn-std"])
        c.connect("clicked", lambda *_: self.close())
        s = Gtk.Button(label=tr("bk_save"), css_classes=["btn-accent"])
        s.connect("clicked", lambda *_: self._save())
        bar.append(c)
        bar.append(s)
        page.append(bar)
        root.append(Gtk.ScrolledWindow(child=page, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        return root

    def _build_protect(self, page):
        """Сжатие и шифрование копий."""
        j = self.job or {}
        page.append(Gtk.Label(label=tr("bk_sec_protect"), xalign=0, css_classes=["heading"]))
        cr = Gtk.Box(spacing=10)
        cr.append(Gtk.Label(label=tr("bk_comp"), xalign=0, hexpand=True))
        self.comp = Gtk.DropDown.new_from_strings([tr("bk_comp_" + c) for c in COMP_ORDER])
        cur = j.get("comp", "none")
        self.comp.set_selected(COMP_ORDER.index(cur) if cur in COMP_ORDER else 0)
        self.comp.connect("notify::selected", lambda *_: self._prot_vis())
        cr.append(self.comp)
        page.append(cr)
        page.append(Gtk.Label(label=tr("bk_comp_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        er = Gtk.Box(spacing=10)
        er.append(Gtk.Label(label=tr("bk_enc"), xalign=0, hexpand=True, wrap=True))
        self.enc = Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(j.get("encrypt")))
        self.enc.connect("notify::active", lambda *_: self._prot_vis())
        er.append(self.enc)
        page.append(er)
        self.enc_hint = Gtk.Label(label=tr("bk_enc_hint"), xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.enc_hint)
        if not C.have_crypto():
            self.enc.set_sensitive(False)
            self.enc.set_active(False)
            page.append(Gtk.Label(label=tr("bk_bad_nocrypto"), xalign=0, wrap=True, css_classes=["warning"]))
        self.only_app = Gtk.Label(label=tr("bk_only_app"), xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.only_app)
        rr = Gtk.Box(spacing=10)
        rr.append(Gtk.Label(label=tr("bk_remember"), xalign=0, hexpand=True, wrap=True))
        self.rem = Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(j.get("remember")))
        self.rem.connect("notify::active", lambda *_: self._prot_vis())
        rr.append(self.rem)
        self.rem_row = rr
        page.append(rr)
        self.rem_hint = Gtk.Label(label=tr("bk_remember_hint"), xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.rem_hint)
        self.pw1 = Gtk.PasswordEntry(show_peek_icon=True)
        self.pw2 = Gtk.PasswordEntry(show_peek_icon=True)
        self.pw_l1 = Gtk.Label(label=tr("bk_pw1"), xalign=0, css_classes=["dim-label"])
        self.pw_l2 = Gtk.Label(label=tr("bk_pw2"), xalign=0, css_classes=["dim-label"])
        for w in (self.pw_l1, self.pw1, self.pw_l2, self.pw2):
            page.append(w)
        self.pw_keep = Gtk.Label(label=tr("bk_pw_keep"), xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.pw_keep)
        self._prot_vis()

    def _local_vis(self):
        """При «только в облако» локальная папка и защита локальных копий не нужны."""
        only = hasattr(self, "cloud") and self.cloud.only_on()
        self.dest_box.set_visible(not only)
        self.prot_box.set_visible(not only)

    def _prot_vis(self):
        if not hasattr(self, "pw_keep"):                # окно ещё достраивается
            return
        enc = self.enc.get_active()
        rem = enc and self.rem.get_active()
        had = bool(self.job and self.job.get("remember") and J.load_password(self.job["id"]))
        self.enc_hint.set_visible(enc)
        self.only_app.set_visible(enc or COMP_ORDER[self.comp.get_selected()] != "none")
        self.rem_row.set_visible(enc)
        self.rem_hint.set_visible(enc)
        for w in (self.pw_l1, self.pw1, self.pw_l2, self.pw2):
            w.set_visible(rem)
        self.pw_keep.set_visible(rem and had)

    def _sch_vis(self):
        mode = S.MODES[self.sch_mode.get_selected()]
        self.sch_dow.set_visible(mode == "weekly")
        for w in (self.sch_at, self.sch_h, self.sch_colon, self.sch_m):
            w.set_visible(mode != "off")
        self.sch_custom.set_visible(mode == "custom")
        rep = S.REPEATS[self.sch_rep.get_selected()]
        many = rep == "dates"
        self.cal.set_visible(not many)
        self.picker.set_visible(many)
        self.picker_hint.set_visible(many)
        days = rep == "days"
        for w in (self.sch_ev1, self.sch_every, self.sch_ev2):
            w.set_visible(days)

    def _fill_sources(self):
        _clear(self.src_box)
        if not self.sources:
            self.src_box.append(Gtk.Label(label=tr("bk_src_none"), xalign=0, css_classes=["dim-label"]))
        for s in self.sources:
            r = Gtk.Box(spacing=8, css_classes=["ui-card"])
            r.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=20))
            r.append(Gtk.Label(label=s, xalign=0, hexpand=True, ellipsize=2, tooltip_text=s))
            x = Gtk.Button(icon_name="window-close-symbolic", css_classes=["btn-std"], tooltip_text=tr("bk_remove"))
            x.connect("clicked", lambda *_b, p=s: self._remove(p))
            r.append(x)
            self.src_box.append(r)

    def _add(self, p):
        if p not in self.sources:
            self.sources.append(p)
        self._fill_sources()
        self._check()

    def _remove(self, p):
        self.sources = [s for s in self.sources if s != p]
        self._fill_sources()
        self._check()

    def _set_dest(self, p):
        self.dest = p
        self.dest_lbl.set_label(p)
        self._check()

    def _check(self):
        """Предупреждение: копия на том же диске, что и источник, не спасёт от поломки диска."""
        self.warn.set_label("")
        if not self.dest or not self.sources:
            return
        dd = (_rd()._dev_of(self.dest) or (None, None))[1]
        if dd and any((_rd()._dev_of(s) or (None, None))[1] == dd for s in self.sources):
            self.warn.set_label("⚠ " + tr("bk_same_warn"))
            self.warn.set_css_classes(["warning"])

    def _save(self):
        excl = [x.strip() for x in self.excl.get_text().split(",") if x.strip()]
        only = self.cloud.only_on()
        enc = self.enc.get_active() and not only
        job = J.new_job(self.name.get_text(), self.sources, "" if only else self.dest, int(self.keep.get_value()), excl,
                        comp="none" if only else COMP_ORDER[self.comp.get_selected()], encrypt=enc,
                        remember=enc and self.rem.get_active())
        dt = self.cal.get_date()
        job["schedule"] = S.normalize({"mode": S.MODES[self.sch_mode.get_selected()], "hour": self.sch_h.get_value(),
                                       "minute": self.sch_m.get_value(), "dow": self.sch_dow.get_selected(),
                                       "date": f"{dt.get_year():04d}-{dt.get_month():02d}-{dt.get_day_of_month():02d}",
                                       "repeat": S.REPEATS[self.sch_rep.get_selected()],
                                       "every": self.sch_every.get_value(), "dates": self.picker.dates()})
        bad = S.check(job["schedule"])
        if bad:
            self.err.set_label(tr("bk_sch_bad_" + bad))
            return
        job["cloud"], bad = self.cloud.value()
        if bad:
            self.err.set_label(tr(bad))
            return
        if self.job:
            job["id"], job["last"] = self.job["id"], self.job.get("last", "")
            for k in ("last_run", "last_cloud"):
                if self.job.get(k):
                    job[k] = self.job[k]
        why = J.validate(job)
        if why:
            self.err.set_label(tr("bk_bad_" + why))
            return
        bad = self._save_password(job) or self.cloud.save_password(job)
        if bad:
            self.err.set_label(tr(bad))
            return
        self.tab.save_job(job)
        self.close()

    def _save_password(self, job):
        """Запоминание пароля для расписания. Возвращает ключ текста ошибки или None."""
        if not (job["encrypt"] and job["remember"]):
            J.delete_password(job["id"])
            return None
        pw = self.pw1.get_text()
        had = bool(self.job and J.load_password(job["id"]))
        if not pw and had:
            return None                                         # пароль не менялся
        if not pw or pw != self.pw2.get_text():
            return "bk_bad_pw_empty" if not pw else "bk_bad_pw_mismatch"
        base = J.base_dir(job)
        if C.has_key(base):                                     # набор уже зашифрован: пароль должен подходить
            try:
                C.open_key(base, pw)
            except C.WrongPassword:
                return "bk_bad_pw_wrong"
            except ValueError:
                return "bk_bad_pw_wrong"
        J.save_password(job["id"], pw)
        return None


# ============================================================ версии
class VersionsWindow(Adw.Window):
    def __init__(self, tab, job):
        super().__init__(title=tr("bk_ver_title", n=job["name"]), transient_for=tab.win, modal=False)
        self.set_default_size(820, 640)
        self.tab = tab
        self.job = job
        self.win = tab.win
        self.busy = None
        self._lines = []
        self._target = ""
        self.set_content(self._build())
        self.connect("close-request", self._on_close)

    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=14,
                       margin_start=16, margin_end=16, vexpand=True)
        page.append(Gtk.Label(label=tr("bk_ver_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        self.prog = Gtk.ProgressBar(show_text=True, visible=False, css_classes=["rc-progress"])
        self.stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], visible=False, halign=Gtk.Align.START)
        self.stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        self.open_btn = Gtk.Button(label=tr("mo_open_result"), css_classes=["btn-accent"], visible=False,
                                   halign=Gtk.Align.START)
        self.open_btn.connect("clicked", lambda *_: Gio.AppInfo.launch_default_for_uri("file://" + self._target, None))
        for w in (self.state, self.prog, self.stop, self.open_btn):
            page.append(w)
        root.append(page)
        return root

    def reload(self):
        _clear(self.list)
        snaps = B.list_snapshots(J.base_dir(self.job))
        if not snaps:
            self.list.append(Gtk.Label(label=tr("bk_ver_none"), css_classes=["empty-state"], wrap=True, margin_top=20))
            return
        for s in snaps:
            self.list.append(self._row(s))

    def _row(self, s):
        m = s.meta
        r = Gtk.Box(spacing=12, css_classes=["ui-card"])
        r.append(Gtk.Image(icon_name="document-open-recent-symbolic", pixel_size=28, valign=Gtk.Align.CENTER))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=_snap_title(s.name), xalign=0, css_classes=["heading"]))
        v.append(Gtk.Label(label=tr("bk_ver_info", f=m.get("files", "?"), s=human(m.get("bytes", 0)),
                                    n=human(m.get("new_bytes", 0))), xalign=0, wrap=True, css_classes=["dim-label"]))
        tags = []
        if m.get("enc"):
            tags.append("🔒 " + tr("bk_tag_enc"))
        if m.get("comp", "none") != "none":
            tags.append(tr("bk_tag_comp", s=human(m.get("stored_bytes", 0))))
        if tags:
            v.append(Gtk.Label(label=" · ".join(tags), xalign=0, wrap=True, css_classes=["dim-label"]))
        if m.get("errors"):
            v.append(Gtk.Label(label=tr("bk_skipped", n=m["errors"]), xalign=0, css_classes=["warning"]))
        r.append(v)
        main_cls = ["btn-accent"]
        for key, fn in (("bk_browse", self._browse), ("bk_restore_all", self._restore_all), ("bk_verify", self._verify),
                        ("bk_ver_delete", self._delete)):
            b = Gtk.Button(label=tr(key), css_classes=main_cls, valign=Gtk.Align.CENTER)
            main_cls = ["btn-std"]
            b.connect("clicked", lambda *_b, ss=s, f=fn: f(ss))
            r.append(b)
        return r

    # ---------- операции ----------
    def _run(self, title, script, on_done, show_open=False):
        if self.busy is not None:
            return
        self._lines = []
        self.open_btn.set_visible(False)
        self.prog.set_visible(True)
        self.prog.set_fraction(0)
        self.prog.set_text("0%")
        self.stop.set_visible(True)
        self.state.set_label(title)
        self.state.set_css_classes(["heading"])
        job = Job(title=title, script=script, root=False, quiet=True, on_done=lambda j: self._finish(j, on_done))
        job.line_cb = self._line
        self.busy = job
        self.win.runner.submit(job)

    def _line(self, line):
        self._lines.append(line)
        if line.startswith("PROGRESS "):
            try:
                p = int(line[9:])
            except ValueError:
                return
            self.prog.set_fraction(p / 100)
            self.prog.set_text(f"{p}%")

    def _finish(self, job, on_done):
        self.busy = None
        self.prog.set_visible(False)
        self.stop.set_visible(False)
        on_done(job, J.parse_output(self._lines))

    def _browse(self, s):
        BrowseWindow(self, s).present()

    def _restore_all(self, s):
        self.restore(s, "")

    def restore(self, s, sub):
        """Выбор папки назначения и запуск восстановления выбранной версии (целиком или её части)."""
        if self.busy is not None:
            return
        start = os.path.expanduser("~")

        def go(base):
            label = os.path.basename(sub.rstrip("/")) if sub else self.job["name"]
            target = os.path.join(base, tr("bk_restored_dir", n=label, d=_snap_title(s.name).replace(":", "-")
                                          .replace(" ", "_")))
            self._target = target
            from .backup_pass import snapshot_password

            def run(pw):
                if self.busy is not None:
                    return
                args = {"snap": s.path, "target": target, "sub": sub}
                if pw:
                    args["pwfile"] = J.write_pwfile(pw)
                self._run(tr("bk_restoring"), J.cli_script("restore", args), self._restored)
            snapshot_password(self, self.job, s.path, run)
        _pick_folder(self, tr("bk_restore_to"), start, go)

    def _restored(self, job, r):
        if r["rc"] == "0":
            self.state.set_label(tr("bk_restore_ok", n=r.get("files", 0), p=self._target) +
                                 (" " + tr("bk_skipped", n=len(r["errors"])) if r["errors"] else ""))
            self.state.set_css_classes(["heading", "success"])
            self.open_btn.set_visible(True)
        else:
            self.state.set_label(tr("bk_wrong_pass") if r.get("badpass") else
                                 tr("bk_failed", e="; ".join(r["errors"][:2])) if not r["cancelled"] else tr("bk_cancelled"))
            self.state.set_css_classes(["heading", "error"])

    def _verify(self, s):
        from .backup_pass import snapshot_password

        def run(pw):
            if self.busy is not None:
                return
            args = {"snap": s.path, "deep": True}
            if pw:
                args["pwfile"] = J.write_pwfile(pw)
            self._run(tr("bk_verifying"), J.cli_script("verify", args), self._verified)
        snapshot_password(self, self.job, s.path, run)

    def _verified(self, job, r):
        if r.get("badpass"):
            self.state.set_label(tr("bk_wrong_pass"))
            self.state.set_css_classes(["heading", "error"])
        elif r["cancelled"]:
            self.state.set_label(tr("bk_cancelled"))
            self.state.set_css_classes(["heading", "warning"])
        elif r["problems"]:
            self.state.set_label(tr("bk_verify_bad", n=len(r["problems"])) + "\n" + "\n".join(r["problems"][:8]))
            self.state.set_css_classes(["heading", "error"])
        else:
            self.state.set_label(tr("bk_verify_ok", n=r.get("verified", 0)))
            self.state.set_css_classes(["heading", "success"])

    def _delete(self, s):
        if self.busy is not None:
            return
        d = Adw.MessageDialog.new(self, tr("bk_ver_del_title", d=_snap_title(s.name)), tr("bk_ver_del_body"))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("bk_ver_delete"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")

        def go(_d, resp):
            if resp != "yes":
                return
            try:
                B.delete_snapshot(s.path)
            except (ValueError, OSError) as e:
                self.state.set_label(str(e))
                return
            self.reload()
        d.connect("response", go)
        d.present()

    def _on_close(self, *_):
        if self.busy is not None:
            return True
        self.set_visible(False)
        return True


# ============================================================ обзор версии
class BrowseWindow(Adw.Window):
    def __init__(self, versions, snap):
        super().__init__(title=tr("bk_browse_title", d=_snap_title(snap.name)), transient_for=versions, modal=False)
        self.set_default_size(700, 560)
        self.v = versions
        self.snap = snap
        self.rel = ""
        self.man = B.load_manifest(snap.path)           # настоящие размеры (у зашифрованной версии списка без пароля нет)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=12,
                       margin_start=14, margin_end=14, vexpand=True)
        self.path = Gtk.Label(xalign=0, css_classes=["heading"], ellipsize=2)
        page.append(self.path)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        page.append(Gtk.Label(label=tr("bk_browse_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        root.append(page)
        self.set_content(root)
        self._show()

    def _show(self):
        self.path.set_label("/" + self.rel)
        _clear(self.list)
        if self.rel:
            up = Gtk.Button(label="↑  " + tr("bk_up"), css_classes=["btn-std"], halign=Gtk.Align.START)
            up.connect("clicked", lambda *_: self._go(os.path.dirname(self.rel)))
            self.list.append(up)
        items = B.tree(self.snap.path, self.rel, self.man)
        if not items:
            self.list.append(Gtk.Label(label=tr("bk_folder_empty"), css_classes=["dim-label"], xalign=0))
        for name, isdir, size in items[:500]:
            r = Gtk.Box(spacing=10, css_classes=["ui-card"])
            r.append(Gtk.Image(icon_name="folder-symbolic" if isdir else "text-x-generic-symbolic", pixel_size=22))
            if isdir:
                ob = Gtk.Button(label=name, css_classes=["btn-std"], hexpand=True, halign=Gtk.Align.FILL)
                ob.get_child().set_halign(Gtk.Align.START) if ob.get_child() else None
                ob.connect("clicked", lambda *_b, n=name: self._go(os.path.join(self.rel, n)))
                r.append(ob)
            else:
                r.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3))
                if self.man or not self.snap.meta.get("enc"):
                    r.append(Gtk.Label(label=human(size), css_classes=["dim-label"]))
            rb = Gtk.Button(label=tr("bk_restore_this"), css_classes=["btn-accent"])
            rb.connect("clicked", lambda *_b, n=name: self._restore(n))
            r.append(rb)
            self.list.append(r)
        if len(items) > 500:
            self.list.append(Gtk.Label(label=tr("bk_more", n=len(items) - 500), css_classes=["dim-label"], xalign=0))

    def _go(self, rel):
        self.rel = rel
        self._show()

    def _restore(self, name):
        self.v.restore(self.snap, os.path.join(self.rel, name))
        self.close()
