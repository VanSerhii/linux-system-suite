# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Мастер поиска файлов: отдельное окно по шагам (диск -> что и как искать -> поиск -> готово).

Использует ту же логику, что и обычная страница «Удалённые файлы» (PhotoRec / ntfsundelete), но показывает её
пошагово: с подсказками, крупным прогрессом, оставшимся временем и счётчиками найденного. В конце открывает окно результатов."""
from __future__ import annotations

import os
import shutil
import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

from core import recover_logic as rl

from .i18n import tr
from .recover_disk import FAM_KEYS, MODES, _clear, _dev_of, _disk_map, _lsblk, _user
from core import recfiles as rf
from .recover_results import ResultsWindow
from .runner import DONE, Job
from .widgets import pic

STEPS = ("rw_s1", "rw_s2", "rw_s3", "rw_s4")
COUNT_KEYS = ("photo", "video", "audio", "doc", "archive", "other")


def clock(sec: float) -> str:
    """Время как 0:07 или 1:02:15."""
    s = max(0, int(sec))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def eta_text(frac: float, t0: float) -> str:
    """«осталось примерно 12 мин» по доле выполненного и времени с начала."""
    el = time.monotonic() - t0
    if frac < 0.02 or el < 8:
        return tr("rd_eta_calc")
    left = el * (1 - frac) / frac
    if left < 60:
        return tr("rd_eta_less")
    m = int(left // 60) + 1
    t = f"{m // 60} {tr('rd_t_h')} {m % 60:02d} {tr('rd_t_m')}" if m >= 60 else f"{m} {tr('rd_t_m')}"
    return tr("rd_eta", t=t)


class RecoverWizard(Adw.Window):
    def __init__(self, win, page):
        super().__init__(transient_for=win, modal=False, default_width=1020, default_height=740, title=tr("rw_title"))
        self.win = win                  # главное окно: runner, статус
        self.page = page
        self.outdir = page.outdir
        self.res_dir = None                      # папка последнего запуска (с датой)
        self.sel_part = page.sel_part if (page.sel_part and page.sel_part.kind == "image") else None
        self.job = None
        self.step = 0
        self._started = False
        self._t0 = 0.0
        self._timer = 0
        self._counting = False
        self._counts = {}
        self._base = {}                 # сколько файлов уже лежало в папке до этого поиска
        self._pulse = 0
        # поля, которых ждёт start_ntfs() (общий с обычной страницей код NTFS)
        self.b_start = Gtk.Button()
        self.b_stop = Gtk.Button()
        self.prog = Gtk.ProgressBar(css_classes=["rw-prog"])
        self.found = Gtk.Label(xalign=0.5, wrap=True, css_classes=["dim-label"])

        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        tv.set_content(self._build())
        self.set_content(tv)
        self.connect("close-request", self._on_close)
        self._go(0)
        if self.sel_part is None:
            self._load_disks()

    # ------------------------------------------------------------------ каркас
    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=14, margin_bottom=16,
                       margin_start=24, margin_end=24)
        root.append(self._steps_bar())
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               transition_duration=260)
        self.stack.add_named(self._page_disk(), "0")
        self.stack.add_named(self._page_what(), "1")
        self.stack.add_named(self._page_run(), "2")
        self.stack.add_named(self._page_done(), "3")
        root.append(self.stack)
        self.nav = Gtk.Box(spacing=10)
        self.b_back = Gtk.Button(label=tr("wl_back"), css_classes=["btn-std"])
        self.b_back.connect("clicked", lambda *_: self._go(self.step - 1))
        self.hint = Gtk.Label(xalign=0.5, hexpand=True, css_classes=["dim-label"])
        self.b_next = Gtk.Button(label=tr("wl_next"), css_classes=["btn-accent"])
        self.b_next.connect("clicked", lambda *_: self._next())
        for w in (self.b_back, self.hint, self.b_next):
            self.nav.append(w)
        root.append(self.nav)
        return root

    def _steps_bar(self):
        bar = Gtk.Box(spacing=0, halign=Gtk.Align.CENTER, css_classes=["rw-steps"])
        self.dots, self.lines, self.names = [], [], []
        for i, key in enumerate(STEPS):
            if i:
                line = Gtk.Box(valign=Gtk.Align.START, margin_top=17, css_classes=["rw-line"])
                line.set_size_request(70, 3)
                self.lines.append(line)
                bar.append(line)
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            dot = Gtk.Label(label=str(i + 1), halign=Gtk.Align.CENTER, css_classes=["rw-dot"])
            name = Gtk.Label(label=tr(key), css_classes=["rw-step-t"])
            v.append(dot)
            v.append(name)
            self.dots.append(dot)
            self.names.append(name)
            bar.append(v)
        return bar

    def _head(self, picname, title, sub):
        row = Gtk.Box(spacing=16)
        row.append(pic(picname, 150, 56))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER, hexpand=True)
        v.append(Gtk.Label(label=tr(title), xalign=0, css_classes=["title-2"]))
        v.append(Gtk.Label(label=tr(sub), xalign=0, wrap=True, css_classes=["dim-label"]))
        row.append(v)
        return row

    def _go(self, n):
        n = max(0, min(3, n))
        self.step = n
        self.stack.set_visible_child_name(str(n))
        for i, (dot, name) in enumerate(zip(self.dots, self.names)):
            if i < n:
                dot.set_label("✓")
                dot.set_css_classes(["rw-dot", "rw-dot-done"])
            else:
                dot.set_label(str(i + 1))
                dot.set_css_classes(["rw-dot", "rw-dot-on"] if i == n else ["rw-dot"])
        for i, line in enumerate(self.lines):
            line.set_css_classes(["rw-line", "rw-line-done"] if i < n else ["rw-line"])
        self.nav.set_visible(n < 2)
        self.b_back.set_sensitive(n > 0)
        self.b_back.set_visible(n > 0)
        self.b_next.set_label(tr("rd_start") if n == 1 else tr("wl_next"))
        self._sync_nav()

    def _sync_nav(self):
        if not hasattr(self, "b_next") or not hasattr(self, "_out_err"):
            return                      # окно ещё строится
        if self.step == 0:
            ok = self.sel_part is not None
            self.b_next.set_sensitive(ok)
            self.hint.set_label("" if ok else tr("rw_pick"))
        elif self.step == 1:
            ntfs = self._mode() == "ntfs"
            ok = (ntfs or bool(self._fams())) and not self._out_err
            self.b_next.set_sensitive(ok)
            self.hint.set_label("")

    def _next(self):
        if self.step == 0:
            self._go(1)
        elif self.step == 1:
            self._confirm_start()

    # ------------------------------------------------------------------ шаг 1: диск
    def _page_disk(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.append(self._head("pic_rc_parts", "rw_h1", "rw_d1"))
        self.map_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_end=8)
        if self.sel_part is not None:
            self.map_box.append(Gtk.Label(label=tr("rw_src_img", p=self.sel_part.path), xalign=0, wrap=True,
                                          css_classes=["ui-card"]))
        else:
            self.map_box.append(Gtk.Label(label="…", css_classes=["dim-label"], margin_top=30))
        page.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.map_box))
        return page

    def _load_disks(self):
        def work():
            txt = _lsblk()
            GLib.idle_add(self._fill_map, txt)
        threading.Thread(target=work, daemon=True).start()

    def _fill_map(self, txt):
        _clear(self.map_box)
        show_loop = bool(os.environ.get("SUITE_SHOW_LOOP"))
        parts, disks = rl.parse_lsblk(txt, show_loop), rl.parse_disks(txt, show_loop)
        if not parts:
            self.map_box.append(Gtk.Label(label=tr("rd_no_parts"), css_classes=["empty-state"], margin_top=20))
            return
        self.map_box.append(_disk_map(parts, disks, "part", self.sel_part, self._pick))

    def _pick(self, p):
        self.sel_part = p
        if self._mode() == "ntfs" and not self._ntfs_ok():
            self.mode_btns["free"].set_active(True)
        self._sync_modes()
        self._check_out()
        self._sync_nav()

    # ------------------------------------------------------------------ шаг 2: что и как
    def _page_what(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.append(self._head("pic_rc_files", "rw_h2", "rw_d2"))
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_end=8)

        body.append(Gtk.Label(label=tr("rw_types"), xalign=0, css_classes=["heading"]))
        row = Gtk.Box(spacing=8)
        self.fam = {}
        for k in FAM_KEYS:
            b = Gtk.ToggleButton(label=tr("rd_f_" + k), active=k in ("photo", "video", "doc"), css_classes=["rw-type"])
            b.connect("toggled", lambda *_: self._sync_nav())
            self.fam[k] = b
            row.append(b)
        body.append(row)

        body.append(Gtk.Label(label=tr("rw_method"), xalign=0, css_classes=["heading"], margin_top=6))
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self.mode_btns = {}
        first = None
        for i, m in enumerate(MODES):
            btn = Gtk.ToggleButton(css_classes=["rc-diskbtn"])
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.append(Gtk.Label(label=tr("rd_m_" + m), xalign=0, wrap=True, css_classes=["heading"]))
            box.append(Gtk.Label(label=tr("rd_h_" + m), xalign=0, wrap=True, max_width_chars=28, css_classes=["dim-label"]))
            if m == "ntfs":
                box.append(Gtk.Label(label=tr("rw_ntfs_only"), xalign=0, css_classes=["ui-badge-warn"], halign=Gtk.Align.START))
            btn.set_child(box)
            if first is None:
                first = btn
            else:
                btn.set_group(first)
            self.mode_btns[m] = btn
            grid.attach(btn, i, 0, 1, 1)
        self.mode_btns["free"].set_active(True)
        body.append(grid)

        body.append(Gtk.Label(label=tr("rw_out"), xalign=0, css_classes=["heading"], margin_top=6))
        orow = Gtk.Box(spacing=10, css_classes=["ui-card"])
        orow.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=24))
        self.out_lbl = Gtk.Label(xalign=0, hexpand=True, ellipsize=2)
        orow.append(self.out_lbl)
        b_out = Gtk.Button(label=tr("rd_change"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        b_out.connect("clicked", lambda *_: self._pick_out())
        orow.append(b_out)
        body.append(orow)
        self.out_state = Gtk.Label(xalign=0, wrap=True)
        body.append(self.out_state)
        self._out_err = ""
        page.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=body))
        for btn in self.mode_btns.values():           # подключаем после создания всех виджетов, на которые ссылаются обработчики
            btn.connect("toggled", lambda *_: (self._check_out(), self._sync_nav()))
        self._sync_modes()
        self._check_out()
        return page

    def _mode(self):
        for m, b in self.mode_btns.items():
            if b.get_active():
                return m
        return "free"

    def _fams(self):
        return [k for k in FAM_KEYS if self.fam[k].get_active()]

    def _ntfs_ok(self):
        p = self.sel_part
        return bool(p and (p.kind == "image" or p.fstype == "ntfs"))

    def _sync_modes(self):
        self.mode_btns["ntfs"].set_sensitive(self._ntfs_ok())

    def _check_out(self):
        self.out_lbl.set_label(self.outdir)
        self.out_lbl.set_tooltip_text(self.outdir)
        if self.sel_part is None:
            self._out_err = ""
            self.out_state.set_label(tr("rd_out_wait"))
            self.out_state.set_css_classes(["dim-label"])
            return
        why = rl.check_output(self.sel_part, self.outdir, _dev_of)
        self._out_err = why or ""
        if why:
            self.out_state.set_label("✗ " + tr("rd_out_" + why))
            self.out_state.set_css_classes(["error"])
        else:
            self.out_state.set_label("✓ " + tr("rd_out_ok"))
            self.out_state.set_css_classes(["success"])
        self._sync_nav()

    def _pick_out(self):
        dlg = Gtk.FileDialog(title=tr("rd_pick_out"))
        dlg.set_initial_folder(Gio.File.new_for_path(os.path.expanduser("~")))

        def done(d, res):
            try:
                f = d.select_folder_finish(res)
            except GLib.Error:
                return
            if f and f.get_path():
                self.outdir = f.get_path()
                self.page.outdir = self.outdir
                self._check_out()
        dlg.select_folder(self, None, done)

    def _info(self, text, title=None):
        d = Adw.MessageDialog.new(self, title, text)
        d.add_response("ok", tr("ok"))
        d.present()

    # ------------------------------------------------------------------ шаг 3: поиск
    def _page_run(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        page.append(pic("pic_rc_scan", 260, 98))
        self.run_title = Gtk.Label(label=tr("rw_h3"), css_classes=["title-2"])
        page.append(self.run_title)
        page.append(Gtk.Label(label=tr("rw_d3"), wrap=True, max_width_chars=70, justify=Gtk.Justification.CENTER,
                              css_classes=["dim-label"]))
        self.pct = Gtk.Label(label="0%", css_classes=["rw-pct"])
        page.append(self.pct)
        self.prog.set_size_request(640, 18)
        page.append(self.prog)
        self.eta = Gtk.Label(label="", css_classes=["heading"])
        page.append(self.eta)
        self.elapsed = Gtk.Label(label="", css_classes=["dim-label"])
        page.append(self.elapsed)
        tiles = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=6)
        self.tiles = {}
        for k in COUNT_KEYS:
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["rw-tile"])
            n = Gtk.Label(label="0", css_classes=["rw-tile-n"])
            t.append(n)
            t.append(Gtk.Label(label=tr("rd_f_" + k) if k != "other" else tr("rr_f_other"), css_classes=["dim-label"]))
            self.tiles[k] = n
            tiles.append(t)
        page.append(tiles)
        self.total = Gtk.Label(label="", css_classes=["heading"])
        page.append(self.total)
        page.append(self.found)
        self.b_cancel = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], halign=Gtk.Align.CENTER, margin_top=6)
        self.b_cancel.connect("clicked", lambda *_: self.win.runner.cancel_current())
        page.append(self.b_cancel)
        return page

    def _confirm_start(self):
        ntfs = self._mode() == "ntfs"
        if not self.sel_part:
            return self._go(0)
        if not ntfs and not shutil.which(rl.TOOL):
            return self._info(tr("rd_missing"))
        if not ntfs and not self._fams():
            return self._info(tr("rd_need_types"))
        why = rl.check_output(self.sel_part, self.outdir, _dev_of)
        if why:
            return self._info(tr("rd_out_" + why))
        d = Adw.MessageDialog.new(self, tr("rd_confirm_title"), tr("rd_confirm_body", src=self.sel_part.path, out=self.outdir))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("rd_start"))
        d.set_default_response("no")
        d.connect("response", lambda _d, r: self._run() if r == "yes" else None)
        d.present()

    def _new(self, c):
        """Только файлы, найденные этим поиском (без результатов прошлых запусков в той же папке)."""
        return {k: max(0, v - self._base.get(k, 0)) for k, v in c.items()}

    def _run(self):
        if self.job is not None:
            return
        self._counts = {}
        self.res_dir = rf.new_run_dir(self.outdir) if self._mode() != "ntfs" else self.outdir
        self._base = rl.count_recovered(self.res_dir)
        self._t0 = time.monotonic()
        self.pct.set_label("0%")
        self.prog.set_fraction(0)
        self.prog.set_visible(True)
        self.eta.set_label(tr("rd_eta_calc"))
        self.elapsed.set_label(tr("rw_elapsed", t="0:00"))
        self.total.set_label("")
        self.found.set_label("")
        self.run_title.set_label(tr("rw_h3"))
        self.b_cancel.set_sensitive(True)
        for n in self.tiles.values():
            n.set_label("0")
        if self._mode() == "ntfs":
            from .recover_extra import start_ntfs
            self.page.sel_part = self.sel_part
            start_ntfs(self)
            if self.job is None:                    # не запустилось (нет утилиты и т.п.) - остаёмся на шаге 2
                return
            self._pulse = GLib.timeout_add(300, lambda: (self.prog.pulse(), True)[1] if self.job is not None else False)
            self.pct.set_label("…")
        else:
            try:
                script = rl.photorec_script(self.sel_part, self.res_dir, self._fams(), self._mode() == "whole", _user())
            except ValueError as e:
                return self._info(str(e))
            job = Job(title=tr("rd_job", p=self.sel_part.path), script=script, root=True, quiet=True, on_done=self._done)
            job.line_cb = self._line
            self.job = job
            self.win.runner.submit(job)
        self._started = True
        self._go(2)
        self._timer = GLib.timeout_add(1000, self._tick)

    def _line(self, line):
        line = line.strip()
        if line.startswith("PROGRESS "):
            try:
                f = min(1.0, max(0.0, int(line[9:]) / 100))
            except ValueError:
                return
            self.prog.set_fraction(f)
            self.pct.set_label(f"{int(f * 100)}%")
            self.eta.set_label(eta_text(f, self._t0))

    def _tick(self):
        if not self._started:
            self._timer = 0
            return False
        self.elapsed.set_label(tr("rw_elapsed", t=clock(time.monotonic() - self._t0)))
        if self.job is None and self._mode() == "ntfs":       # NTFS-поиск сам сообщил о завершении через host.job = None
            self._timer = 0
            self._finish(None)
            return False
        if self.job is not None and not self._counting and self._mode() != "ntfs":
            self._counting = True

            def work():
                c = rl.count_recovered(self.res_dir)
                GLib.idle_add(self._show_counts, c)
            threading.Thread(target=work, daemon=True).start()
        return True

    def _show_counts(self, c):
        self._counting = False
        c = self._new(c)
        self._counts = c
        for k, lbl in self.tiles.items():
            lbl.set_label(str(c.get(k, 0)))
        n = sum(c.values())
        self.total.set_label(f"{tr('rw_total')}: {n}" if n else "")

    def _done(self, job):
        self.job = None
        self._finish(job)

    # ------------------------------------------------------------------ шаг 4: готово
    def _page_done(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.done_pic = Gtk.Box(halign=Gtk.Align.CENTER)
        self.done_pic.append(pic("pic_rc_files", 260, 98))
        page.append(self.done_pic)
        self.done_title = Gtk.Label(css_classes=["title-1"])
        page.append(self.done_title)
        self.done_text = Gtk.Label(wrap=True, max_width_chars=70, justify=Gtk.Justification.CENTER, css_classes=["dim-label"])
        page.append(self.done_text)
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=10)
        self.b_results = Gtk.Button(label=tr("rd_view"), css_classes=["btn-accent"])
        self.b_results.connect("clicked", lambda *_: ResultsWindow(self.win, self.res_dir or rf.latest_run(self.outdir)).present())
        b_again = Gtk.Button(label=tr("rw_again"), css_classes=["btn-std"])
        b_again.connect("clicked", lambda *_: self._again())
        b_close = Gtk.Button(label=tr("pr_close"), css_classes=["btn-std"])
        b_close.connect("clicked", lambda *_: self.close())
        for b in (self.b_results, b_again, b_close):
            row.append(b)
        page.append(row)
        return page

    def _finish(self, job):
        self._started = False
        if self._pulse:
            GLib.source_remove(self._pulse)
            self._pulse = 0
        ntfs = self._mode() == "ntfs"
        c = self._new(rl.count_recovered(self.res_dir)) if not ntfs else {}
        n = sum(c.values())
        old = sum(self._base.values())
        spent = clock(time.monotonic() - self._t0)
        note = ("\n" + tr("rw_old_note", n=old)) if (old and not ntfs) else ""
        self.b_results.set_visible(False)
        if ntfs:
            text = self.found.get_label()
            none = text == tr("nt_none")
            self.done_title.set_label(tr("rw_h4n") if none else tr("rw_h4"))
            self.done_text.set_label(text + ("\n" + tr("rw_ntfs_hint") if none else ""))
        elif n:
            parts = ", ".join(f"{tr('rd_f_' + k) if k != 'other' else tr('rr_f_other')}: {v}" for k, v in rl.human_summary_keys(c))
            self.done_title.set_label(tr("rw_h4"))
            self.done_text.set_label(f"{tr('rd_done', n=n, s=parts)}\n{tr('rw_elapsed', t=spent)}{note}")
            self.b_results.set_visible(True)
            ResultsWindow(self.win, self.res_dir).present()      # сразу показываем готовое окно результатов
        elif job is not None and job.state == DONE:
            self.done_title.set_label(tr("rw_h4n"))
            self.done_text.set_label(tr("rd_done_none") + note)
            self.b_results.set_visible(old > 0)
        else:
            tail = "\n".join(x for x in (job.tail[-4:] if job is not None else []) if x.strip())
            self.done_title.set_label(tr("rw_h4e"))
            self.done_text.set_label(tr("rd_failed") + ("\n" + tail if tail else ""))
        self.win.set_status(self.done_title.get_label())
        self._go(3)

    def _again(self):
        self._counts = {}
        self._go(1)

    # ------------------------------------------------------------------ закрытие
    def _on_close(self, _w):
        if self.job is None:
            return False
        d = Adw.MessageDialog.new(self, tr("rw_title"), tr("rw_close_q"))
        d.add_response("keep", tr("rw_keep"))
        d.add_response("stop", tr("rw_stopclose"))
        d.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("keep")

        def resp(_d, r):
            if r == "stop":
                self.win.runner.cancel_current()
                self.job = None
                self._started = False
                self.destroy()
        d.connect("response", resp)
        d.present()
        return True
