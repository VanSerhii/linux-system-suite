# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Резервные копии»: задания, запуск копирования с прогрессом, версии и восстановление."""
from __future__ import annotations

import os
import threading
import time

from gi.repository import Adw, GLib, Gtk

from core import actionlog
from core import backup_jobs as J
from core import schedule as S
from core.disk_model import human

from .i18n import tr
from .runner import DONE, Job
from .widgets import fade_in
from .widgets import pic as picture
from .window import Tab

IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img")


def _rd():
    from . import recover_disk
    return recover_disk


class BackupTab(Tab):
    key = "tab_backup"
    icon = "document-save-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.jobs = J.load()
        self.running = None
        self._lines = []
        self._versions = {}
        self._cloud_wins = {}
        self._cloud_phase = False

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build()
        return self._host

    def retranslate(self):
        c = self._host.get_first_child()
        while c:
            n = c.get_next_sibling()
            self._host.remove(c)
            c = n
        self._build()

    def status(self):
        return tr("bk_status", n=len(self.jobs))

    def _build(self):
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=14, margin_bottom=14,
                       margin_start=14, margin_end=14)
        hero = Gtk.Box(spacing=18, css_classes=["bk-hero"])
        badge = Gtk.Box(css_classes=["sx-badge", "sx-c-sys"], valign=Gtk.Align.CENTER)
        badge.append(Gtk.Image(icon_name="document-save-symbolic", pixel_size=30))
        hero.append(badge)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=tr("bk_title"), xalign=0, css_classes=["title-2"]))
        v.append(Gtk.Label(label=tr("bk_sub"), xalign=0, wrap=True, max_width_chars=10, css_classes=["dim-label"]))
        feats = Gtk.Box(spacing=8, margin_top=2)
        for key in ("bk_f_ver", "bk_f_enc", "bk_f_zip", "bk_f_sch"):
            feats.append(Gtk.Label(label="✓ " + tr(key), css_classes=["bk-feat"]))
        v.append(feats)
        hero.append(v)
        b = Gtk.Button(label=tr("bk_new"), css_classes=["btn-accent", "bk-cta"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self._edit(None))
        hero.append(b)
        page.append(hero)
        self.run_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["ui-card"], visible=False)
        self.run_lbl = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        self.run_prog = Gtk.ProgressBar(show_text=True, css_classes=["rc-progress"])
        self.run_stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], halign=Gtk.Align.START)
        self.run_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        for w in (self.run_lbl, self.run_prog, self.run_stop):
            self.run_box.append(w)
        page.append(self.run_box)
        self.msg = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"], visible=False)
        page.append(self.msg)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(self.list)
        tip = Gtk.Box(spacing=10, css_classes=["bk-tip"])
        tip.append(Gtk.Image(icon_name="dialog-information-symbolic", pixel_size=18, valign=Gtk.Align.START))
        tip.append(Gtk.Label(label=tr("bk_note"), xalign=0, wrap=True, max_width_chars=10, hexpand=True))
        page.append(tip)
        page.append(Gtk.Label(label=tr("bk_img_t"), xalign=0, css_classes=["hc-sec"], margin_top=4))
        page.append(Gtk.Label(label=tr("bk_img_d"), xalign=0, wrap=True, max_width_chars=10, css_classes=["dim-label"]))
        tools = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True, valign=Gtk.Align.START)
        specs = (("bk_img_make", "bk_c_make_d", "pic_create", "create"),
                 ("bk_img_restore", "bk_c_restore_d", "pic_restore", "restore"),
                 ("bk_img_clone", "bk_c_clone_d", "pic_clone", "clone"),
                 ("bk_img_b", "bk_c_open_d", "pic_open", None))
        for n, (tk, dk, pic, mode) in enumerate(specs):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["bk-tool"])    # высота у всех одинаковая, кнопки по нижнему краю
            im = Gtk.Picture.new_for_filename(os.path.join(IMG_DIR, pic + ".png"))
            im.set_content_fit(Gtk.ContentFit.CONTAIN)
            im.set_size_request(-1, 104)
            card.append(im)
            card.append(Gtk.Label(label=tr(tk).rstrip("…"), xalign=0, css_classes=["heading"]))
            card.append(Gtk.Label(label=tr(dk), xalign=0, yalign=0, wrap=True, max_width_chars=22, vexpand=True, css_classes=["dim-label"]))
            bb = Gtk.Button(label=tr(tk), css_classes=["btn-accent" if mode else "btn-std"], margin_top=4)
            bb.connect("clicked", (lambda _b, m=mode: self._open_tools(m)) if mode else (lambda *_: self._open_image()))
            card.append(bb)
            fade_in(card, 80 + 70 * n)
            tools.attach(card, n, 0, 1, 1)
        page.append(tools)
        sc.set_child(page)
        self._host.append(sc)
        self._fill()

    def _open_tools(self, mode):
        from .winhost import get_host
        get_host(self.win).open_imagetools(mode)

    def _open_image(self):
        from .winhost import get_host
        get_host(self.win).open_mount()

    def _fill(self):
        c = self.list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.list.remove(c)
            c = n
        if not self.jobs:
            self.list.append(Gtk.Label(label=tr("bk_steps_t"), xalign=0, css_classes=["hc-sec"]))
            steps = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
            for n, picname in enumerate(("pic_step_files", "pic_step_disk", "pic_step_time")):
                card = Gtk.Box(spacing=12, css_classes=["bk-step"])
                card.append(picture(picname, 192, 144))
                col_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True, valign=Gtk.Align.CENTER)
                col_box.append(Gtk.Label(label=f"{n + 1}. " + tr(f"bk_s{n + 1}_t"), xalign=0, css_classes=["heading"]))
                col_box.append(Gtk.Label(label=tr(f"bk_s{n + 1}_d"), xalign=0, wrap=True, max_width_chars=24,
                                         css_classes=["dim-label"]))
                card.append(col_box)
                fade_in(card, 60 + 90 * n)
                steps.attach(card, n, 0, 1, 1)
            self.list.append(steps)
        for j in self.jobs:
            self.list.append(self._card(j))

    def _card(self, j):
        card = Gtk.Box(spacing=14, css_classes=["ui-card"])
        card.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=36, valign=Gtk.Align.CENTER))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=j["name"], xalign=0, css_classes=["heading"]))
        v.append(Gtk.Label(label=tr("bk_from", s=", ".join(os.path.basename(s.rstrip("/")) or s for s in j["sources"])),
                           xalign=0, ellipsize=3, tooltip_text="\n".join(j["sources"]), css_classes=["dim-label"]))
        if j.get("dest"):
            v.append(Gtk.Label(label=tr("bk_to", d=j["dest"], k=j["keep"]), xalign=0, ellipsize=2, css_classes=["dim-label"]))
        from .cloud_dialogs import card_text
        if card_text(j):
            v.append(Gtk.Label(label=card_text(j), xalign=0, ellipsize=3, css_classes=["val-cyan"]))
        v.append(Gtk.Label(label=self._last_text(j), xalign=0, wrap=True, css_classes=["dim-label"]))
        if S.normalize(j.get("schedule"))["mode"] != "off":
            v.append(Gtk.Label(label="⏰ " + self._sch_text(j), xalign=0, wrap=True, css_classes=["val-cyan"]))
        card.append(v)
        bx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        run = Gtk.Button(label=tr("bk_run"), css_classes=["btn-accent"])
        run.connect("clicked", lambda *_b, jj=j: self._run(jj))
        ver = Gtk.Button(label=tr("bk_versions") if j.get("dest") else tr("cld_from"), css_classes=["btn-std"])
        ver.connect("clicked", lambda *_b, jj=j: self._open_versions(jj) if jj.get("dest") else self._open_cloud(jj))
        row = Gtk.Box(spacing=6)
        ed = Gtk.Button(label=tr("bk_edit"), css_classes=["btn-std"])
        ed.connect("clicked", lambda *_b, jj=j: self._edit(jj))
        rm = Gtk.Button(label=tr("bk_delete_job"), css_classes=["btn-std"])
        rm.connect("clicked", lambda *_b, jj=j: self._delete_job(jj))
        row.append(ed)
        row.append(rm)
        widgets = [run, ver, row]
        if j.get("dest") and (j.get("cloud") or {}).get("on"):
            cf = Gtk.Button(label=tr("cld_from"), css_classes=["btn-std"])
            cf.connect("clicked", lambda *_b, jj=j: self._open_cloud(jj))
            widgets.insert(2, cf)
        for w in widgets:
            bx.append(w)
        card.append(bx)
        return card

    # ---------- задания ----------
    def _edit(self, job):
        from .backup_dialogs import JobDialog
        JobDialog(self, job).present()

    def save_job(self, job):
        for i, j in enumerate(self.jobs):
            if j["id"] == job["id"]:
                self.jobs[i] = job
                break
        else:
            self.jobs.append(job)
        J.save(self.jobs)
        self._fill()
        self.win.set_status(self.status())
        self._apply_schedule(job)

    def _apply_schedule(self, job):
        """Создаёт/обновляет/удаляет таймер systemd задания (в потоке: systemctl может отвечать не сразу)."""
        def work():
            ok, msg = S.apply(job)
            GLib.idle_add(self._schedule_done, job, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _schedule_done(self, job, ok, msg):
        mode = S.normalize(job.get("schedule"))["mode"]
        if not ok:
            actionlog.add("schedule", tr("bk_sch_fail_log", n=job["name"]), "fail", msg)
            self._info(tr("bk_sch_fail", e=msg))
        elif mode != "off":
            actionlog.add("schedule", tr("bk_sch_set_log", n=job["name"]), "ok", self._sch_text(job))
        return False

    def _sch_text(self, job):
        key, a = S.describe(job.get("schedule"))
        if "d" in a:
            a = dict(a, d=tr("bk_wd_" + a["d"]))
        return tr(key, **a)

    def _last_text(self, j):
        lr = j.get("last_run")
        if not j.get("dest") and j.get("last_cloud"):
            return tr("cld_last", t=j["last_cloud"])
        if lr:
            return tr("bk_last", t=time.strftime("%d.%m.%Y %H:%M", time.localtime(int(lr.get("t", 0)))),
                      f=lr.get("files", 0), n=human(lr.get("new", 0)), s=human(lr.get("total", 0)))
        return j.get("last") or tr("bk_never")

    def _delete_job(self, job):
        d = Adw.MessageDialog.new(self.win, tr("bk_del_title", n=job["name"]), tr("bk_del_body"))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("bk_delete_job"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")

        def go(_d, r):
            if r == "yes":
                self.jobs = [j for j in self.jobs if j["id"] != job["id"]]
                J.save(self.jobs)
                J.delete_password(job["id"])
                from core import cloud as K
                K.delete_password(job["id"])
                self._fill()
                threading.Thread(target=S.remove, args=(job["id"],), daemon=True).start()
        d.connect("response", go)
        d.present()

    def _open_cloud(self, job):
        from .cloud_dialogs import CloudRestoreWindow
        w = self._cloud_wins.get(job["id"])
        if w is None:
            w = CloudRestoreWindow(self, job)
            self._cloud_wins[job["id"]] = w
        else:
            w.reload()
        w.present()

    def _open_versions(self, job):
        from .backup_dialogs import VersionsWindow
        w = self._versions.get(job["id"])
        if w is None:
            w = VersionsWindow(self, job)
            self._versions[job["id"]] = w
        w.reload()
        w.present()

    # ---------- запуск ----------
    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _run(self, job):
        if self.running is not None:
            return self._info(tr("bk_busy"))
        why = J.validate(job)
        if why:
            return self._info(tr("bk_bad_" + why))
        if not job.get("dest"):                     # копия только в облако: локальных проверок нет
            return self._ask_pw(job)
        try:
            os.makedirs(job["dest"], exist_ok=True)
        except OSError:
            return self._info(tr("bk_bad_dest"))
        dest_disk = (_rd()._dev_of(job["dest"]) or (None, None))[1]
        same = [s for s in job["sources"] if dest_disk and (_rd()._dev_of(s) or (None, None))[1] == dest_disk]
        if same:
            d = Adw.MessageDialog.new(self.win, tr("bk_same_title"), tr("bk_same_body"))
            d.add_response("no", tr("btn_cancel"))
            d.add_response("yes", tr("bk_same_go"))
            d.set_default_response("no")
            d.connect("response", lambda _d, r: self._ask_pw(job) if r == "yes" else None)
            d.present()
        else:
            self._ask_pw(job)

    def _ask_pw(self, job):
        if not job.get("dest"):
            return self._start_cloud(job)
        from .backup_pass import job_password
        job_password(self.win, job, lambda pw: self._start(job, pw))

    def _start_cloud(self, job):
        from .cloud_dialogs import cloud_password
        cloud_password(self.win, job, lambda pw: self._cloud_go(job, pw))

    def _cloud_go(self, job, pw):
        self.running = job
        self._lines = []
        self._inf = None
        self._cloud_phase = True
        self.msg.set_visible(False)
        self.run_box.set_visible(True)
        self.run_lbl.set_label(tr("cld_running", n=job["name"]))
        self.run_prog.set_fraction(0)
        self.run_prog.set_text("0%")
        args = {"job": job}
        if pw:
            args["pwfile"] = J.write_pwfile(pw)
        j = Job(title=tr("cld_running", n=job["name"]), script=J.cli_script("cloud-backup", args), root=False, quiet=True,
                on_done=self._cloud_done)
        j.line_cb = self._line
        self.win.runner.submit(j)

    def _cloud_done(self, jobrun):
        from .cloud_dialogs import err_text
        job, self.running = self.running, None
        self._cloud_phase = False
        self.run_box.set_visible(False)
        r = J.parse_output(self._lines)
        self.msg.set_visible(True)
        if r["cancelled"]:
            self.msg.set_label(tr("bk_cancelled"))
            self.msg.set_css_classes(["heading", "warning"])
        elif r["rc"] != "0":
            self.msg.set_label(tr("cld_fail", e="; ".join(err_text(e) for e in r["errors"][:2]) or "?"))
            self.msg.set_css_classes(["heading", "error"])
        else:
            job["last_cloud"] = time.strftime("%d.%m.%Y %H:%M")
            if not job.get("dest"):                    # копия только в облаке: это и есть последняя копия (для карточки и виджета)
                job["last"] = tr("cld_last", t=job["last_cloud"])
                job["last_run"] = {"t": int(time.time()), "errors": len(r["errors"])}
            J.save(self.jobs)
            self._fill()
            self.msg.set_label(tr("cld_ok") if not r["errors"] else tr("cld_ok_err", n=len(r["errors"])))
            self.msg.set_css_classes(["heading", "success" if not r["errors"] else "warning"])
            if r["errors"]:
                self._info(tr("bk_skipped_list") + "\n\n" + "\n".join(r["errors"][:15]))
        self.win.set_status(self.msg.get_label())

    def _start(self, job, pw=None):
        self._cloud_phase = False
        self.running = job
        self._lines = []
        self.msg.set_visible(False)
        self.run_box.set_visible(True)
        self.run_lbl.set_label(tr("bk_running", n=job["name"]))
        self.run_prog.set_fraction(0)
        self.run_prog.set_text("0%")
        pwfile = J.write_pwfile(pw) if pw else ""
        j = Job(title=tr("bk_job", n=job["name"]), script=J.backup_script(job, pwfile), root=False, quiet=True,
                on_done=self._done)
        j.line_cb = self._line
        self.win.runner.submit(j)

    def _line(self, line):
        self._lines.append(line)
        if line.startswith("INFO "):
            from .cloud_dialogs import parse_info
            self._inf = parse_info(line) or getattr(self, "_inf", None)
            return
        if line.startswith("PROGRESS "):
            try:
                p = int(line[9:])
            except ValueError:
                return
            self.run_prog.set_fraction(p / 100)
            if self._cloud_phase:
                from .cloud_dialogs import progress_text
                self.run_prog.set_text(progress_text(p, getattr(self, "_inf", None)))
            else:
                self.run_prog.set_text(f"{p}%")

    def _done(self, jobrun):
        job, self.running = self.running, None
        self.run_box.set_visible(False)
        r = J.parse_output(self._lines)
        self.msg.set_visible(True)
        if r["cancelled"] or jobrun.state != DONE and r["rc"] != "0":
            self.msg.set_label(tr("bk_cancelled") if r["cancelled"] else tr("bk_failed", e="; ".join(r["errors"][:2])))
            self.msg.set_css_classes(["heading", "warning" if r["cancelled"] else "error"])
        elif r["rc"] != "0":
            self.msg.set_label(tr("bk_wrong_pass") if r.get("badpass") else tr("bk_failed", e="; ".join(r["errors"][:2])))
            self.msg.set_css_classes(["heading", "error"])
        else:
            when = time.strftime("%d.%m.%Y %H:%M")
            job["last"] = tr("bk_last", t=when, f=r.get("files", 0), n=human(r.get("new", 0)), s=human(r.get("total", 0)))
            job["last_run"] = {"t": int(time.time()), "files": r.get("files", 0), "new": r.get("new", 0), "total": r.get("total", 0),
                               "errors": len(r["errors"])}
            J.save(self.jobs)
            self._fill()
            if (job.get("cloud") or {}).get("on"):          # локальная копия готова - теперь дублируем в облако
                self.msg.set_visible(False)
                return self._start_cloud(job)
            self.msg.set_label(tr("bk_ok", f=r.get("files", 0), n=human(r.get("new", 0))) +
                               (" " + tr("bk_skipped", n=len(r["errors"])) if r["errors"] else ""))
            self.msg.set_css_classes(["heading", "success" if not r["errors"] else "warning"])
            if r["errors"]:
                self._info(tr("bk_skipped_list") + "\n\n" + "\n".join(r["errors"][:15]))
        self.win.set_status(self.msg.get_label())
