# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Раздел вкладки «Восстановление»: что именно вернуть? Файлы (PhotoRec) или пропавший раздел (поиск по подписям)."""
from __future__ import annotations

import json
import os
import pwd
import shutil
import subprocess
import time

from gi.repository import Adw, Gio, GLib, Gtk

from core import partrestore as pr
from core import partscan as ps
from core import recfiles as rf
from core import recover_logic as rl
from core import settings_logic
from core.disk_model import human

from .i18n import tr
from .recover_results import ResultsWindow
from .runner import DONE, Job
from .widgets import fade_in, pic

FAM_KEYS = ["photo", "video", "audio", "doc", "archive"]
MODES = ["free", "whole", "ntfs"]
LSBLK = "PATH,NAME,TYPE,PKNAME,SIZE,FSTYPE,LABEL,MODEL,MOUNTPOINTS,PTTYPE,START,LOG-SEC,TRAN"


def _lsblk():
    try:
        txt = subprocess.run(["lsblk", "-Jbp", "-o", LSBLK], capture_output=True, text=True, timeout=15).stdout
        try:
            lo = subprocess.run(["losetup", "-lJ", "-O", "NAME,BACK-FILE"], capture_output=True, text=True,
                                timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            lo = ""
        return rl.inject_backfiles(txt, lo) if lo else txt
    except (OSError, subprocess.SubprocessError):
        return ""


def _dev_of(path):
    """(раздел, диск целиком) для папки; None, если определить не удалось."""
    try:
        p = path
        while p and not os.path.exists(p):
            p = os.path.dirname(p)
        src = subprocess.run(["findmnt", "-no", "SOURCE", "-T", p or "/"], capture_output=True, text=True,
                             timeout=10).stdout.strip().split("[")[0]
        if not src.startswith("/dev/"):
            return None
        pk = subprocess.run(["lsblk", "-no", "PKNAME", src], capture_output=True, text=True,
                            timeout=10).stdout.strip().splitlines()
        return src, ("/dev/" + pk[0].strip()) if pk and pk[0].strip() else src
    except (OSError, subprocess.SubprocessError):
        return None


def _clear(box):
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def _user():
    return os.environ.get("SUDO_USER") or pwd.getpwuid(os.getuid()).pw_name


FS_CLASS = {"ntfs": "rc-fs-ntfs", "ext2": "rc-fs-ext", "ext3": "rc-fs-ext", "ext4": "rc-fs-ext", "xfs": "rc-fs-ext",
            "btrfs": "rc-fs-ext", "vfat": "rc-fs-fat", "exfat": "rc-fs-fat", "apfs": "rc-fs-mac", "hfsplus": "rc-fs-mac"}


def _disk_title(d):
    if d.path.startswith("/dev/loop"):
        return tr("rd_test_disk")
    return d.model or tr("rd_disk_generic")


def _disk_map(parts, disks, mode, selected, on_pick):
    """Карточки дисков: заголовок (название, размер, таблица) и разделы плитками. mode: part - выбирается плитка,
    disk - выбирается карточка целиком."""
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    groups = {}
    for p in parts:
        groups.setdefault(p.disk, []).append(p)
    first = [None]

    def toggle(widget, obj):
        if first[0] is None:
            first[0] = widget
        else:
            widget.set_group(first[0])
        if selected is not None and obj.path == selected.path:
            widget.set_active(True)
        widget.connect("toggled", lambda w: on_pick(obj) if w.get_active() else None)

    for d in disks:
        head = Gtk.Box(spacing=12)
        head.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=36))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=_disk_title(d), xalign=0, ellipsize=3, max_width_chars=10, css_classes=["heading"]))
        state = tr("rp_table", n=d.parts, t=d.pttype.upper()) if d.pttype else tr("rp_notable")
        v.append(Gtk.Label(label=f"{human(d.size)} · {d.path} · {state}", xalign=0, ellipsize=3, max_width_chars=10,
                           css_classes=["dim-label"]))
        head.append(v)
        if d.mounted:
            head.append(Gtk.Label(label=tr("rp_in_use"), css_classes=["ui-badge-warn"], valign=Gtk.Align.CENTER))
        if mode == "disk":
            btn = Gtk.ToggleButton(css_classes=["rc-diskbtn"])
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(head)
            ps_ = groups.get(d.path, [])
            if ps_:
                txt = " · ".join(f"{p.label or p.name.replace('/dev/', '')} ({human(p.size)})" for p in ps_)
                box.append(Gtk.Label(label=txt, xalign=0, ellipsize=3, max_width_chars=10, hexpand=True,
                                     tooltip_text=txt, css_classes=["dim-label"]))
            btn.set_child(box)
            toggle(btn, d)
            root.append(btn)
            continue
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["rc-disk"])
        card.append(head)
        flow = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)   # сетка в 4 колонки: FlowBox мог зависать
        whole = rl.Part(d.path, d.path, d.size, "", tr("rd_whole_disk"), d.path, d.model, d.mounted, "disk")
        for ci, p in enumerate([whole] + groups.get(d.path, [])):
            chip = Gtk.ToggleButton(css_classes=["rc-chip", FS_CLASS.get(p.fstype, "rc-fs-other")])
            cv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            cv.append(Gtk.Label(label=p.label or tr("rd_part", n=p.name.replace("/dev/", "")), xalign=0, ellipsize=3,
                                max_width_chars=22, css_classes=["heading"]))
            cv.append(Gtk.Label(label=(f"{tr('rd_whole_hint')} · {human(p.size)}" if p.kind == "disk" else f"{(p.fstype or '?').upper()} · {human(p.size)}"), xalign=0,
                                css_classes=["dim-label"]))
            if p.mounted:
                cv.append(Gtk.Label(label=tr("rd_mounted"), xalign=0, css_classes=["ui-badge-warn"]))
            chip.set_child(cv)
            toggle(chip, p)
            flow.attach(chip, ci % 4, ci // 4, 1, 1)
        card.append(flow)
        root.append(card)
    return root


def _eta_text(frac, t0):
    """«37% · осталось примерно 12 мин» по доле выполненного и времени с начала."""
    pct = int(frac * 100)
    el = time.monotonic() - t0
    if frac < 0.02 or el < 8:
        eta = tr("rd_eta_calc")
    else:
        left = el * (1 - frac) / frac
        if left < 60:
            eta = tr("rd_eta_less")
        else:
            m = int(left // 60) + 1
            t = f"{m // 60} {tr('rd_t_h')} {m % 60:02d} {tr('rd_t_m')}" if m >= 60 else f"{m} {tr('rd_t_m')}"
            eta = tr("rd_eta", t=t)
    return tr("rd_prog", p=pct, eta=eta)


def _seg_bar(disk_size, segs):
    """Полоса диска: segs - [(start, size, заголовок, подпись, css)]; промежутки показываются как «Свободно»."""
    total = 100        # мало колонок: у однородной сетки ширина = колонки × самая «тесная» ячейка
    grid = Gtk.Grid(column_homogeneous=True, hexpand=True, column_spacing=4, css_classes=["rc-bar"])

    def cell(title, sub, css, span):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER,
                      css_classes=["rc-seg", css], tooltip_text=f"{title} · {sub}" if sub else title)
        wide = span >= 9
        box.append(Gtk.Label(label=title if wide else "", xalign=0, ellipsize=3, max_width_chars=1,
                             css_classes=["rc-seg-name"]))
        box.append(Gtk.Label(label=sub if wide else "", xalign=0, ellipsize=3, max_width_chars=1,
                             css_classes=["rc-seg-sub"]))
        return box

    pos = 0
    for start, size, title, sub, css in sorted(segs, key=lambda x: x[0]):
        a = max(pos, min(total, round(start / disk_size * total)))
        b = max(a + 5, min(total, round((start + size) / disk_size * total)))
        if b <= a or a >= total:
            continue
        if a > pos:
            gap = (a - pos) / total * disk_size
            grid.attach(cell(tr("rp_free"), human(gap), "rc-seg-free", a - pos), pos, 0, a - pos, 1)
        grid.attach(cell(title, sub, css, b - a), a, 0, b - a, 1)
        pos = b
    if pos < total - 1:
        grid.attach(cell(tr("rp_free"), human((total - pos) / total * disk_size), "rc-seg-free", total - pos),
                    pos, 0, total - pos, 1)
    return grid


class DiskRecoverPage:
    def __init__(self, win):
        self.win = win
        self.job = None
        self._timer = 0
        self.outdir = os.path.expanduser("~/Recovered_Files")
        self.run_dir = self.outdir
        self.sel_part = None
        self.sel_disk = None
        self.found_parts = []          # [(Found, status)]
        self.part_checks = {}
        self.widget = self._build()
        self.refresh()

    # ================= каркас =================
    def _build(self):
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.add_named(self._home(), "home")
        self.stack.add_named(self._files_page(), "files")
        self.stack.add_named(self._parts_page(), "parts")
        from .recover_extra import ImagePage, RepairPage
        self.image = ImagePage(self)
        self.repair = RepairPage(self)
        self.stack.add_named(self.image.widget, "image")
        self.stack.add_named(self.repair.widget, "repair")
        self.stack.set_visible_child_name("home")
        return self.stack

    def _scroll(self, box):
        return Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=box)

    def _page(self):
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=8, margin_bottom=14)

    def _head(self, title, sub):
        h = Gtk.Box(spacing=12)
        b = Gtk.Button(label=tr("rd_back"), css_classes=["btn-std"], valign=Gtk.Align.START)
        b.connect("clicked", lambda *_: self._go("home"))
        h.append(b)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        v.append(Gtk.Label(label=title, xalign=0, css_classes=["title-3"]))
        v.append(Gtk.Label(label=sub, xalign=0, wrap=True, css_classes=["dim-label"]))
        h.append(v)
        return h

    def _on_wizard_toggle(self, chk):
        self.win._cfg["rc_wizard"] = chk.get_active()
        settings_logic.save(self.win._cfg)

    def _go(self, name):
        if self.job is not None and name == "home":
            return
        if name == "files" and self.win._cfg.get("rc_wizard"):
            from .recover_wizard import RecoverWizard
            RecoverWizard(self.win, self).present()
            return
        if name in ("surface", "mount"):                    # это отдельные окна, а не страницы стека
            from .winhost import get_host
            host = get_host(self.win)
            host.open_surface() if name == "surface" else host.open_mount()
            return
        self.stack.set_visible_child_name(name)
        if name != "home":
            self.refresh()

    def _info(self, text, title=None):
        d = Adw.MessageDialog.new(self.win, title, text)
        d.add_response("ok", tr("ok"))
        d.present()

    # ================= выбор: файлы или раздел =================
    def _home(self):
        page = self._page()
        page.append(Gtk.Label(label=tr("rd_ask"), xalign=0, css_classes=["title-3"]))
        grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True, row_homogeneous=True)
        # открыть готовую копию диска можно на вкладке «Резервные копии» - здесь эту функцию не дублируем
        cards = (("pic_rc_files", "files", "files"), ("pic_rc_parts", "parts", "parts"), ("pic_rc_fix", "fix", "repair"),
                 ("pic_rc_rescue", "img", "image"), ("pic_rc_scan", "surface", "surface"))
        for i, (picname, key, target) in enumerate(cards):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["bk-tool"])
            card.append(pic(picname, 250, 94))
            card.append(Gtk.Label(label=tr("rd_c_" + key + "_t"), xalign=0, wrap=True, css_classes=["heading"]))
            card.append(Gtk.Label(label=tr("rd_c_" + key + "_d"), xalign=0, yalign=0, wrap=True, max_width_chars=10,
                                  vexpand=True, css_classes=["dim-label"]))
            if key == "files":                      # «Режим мастера» - над кнопкой, в свободном месте карточки
                chk = Gtk.CheckButton(label=tr("rw_wizard"), tooltip_text=tr("rw_wizard_tip"), css_classes=["heading"])
                chk.set_active(bool(self.win._cfg.get("rc_wizard")))
                chk.connect("toggled", self._on_wizard_toggle)
                card.append(chk)
            b = Gtk.Button(label=tr("rd_c_" + key + "_b"), css_classes=["btn-accent"], margin_top=2)
            b.connect("clicked", lambda _b, t=target: self._go(t))
            card.append(b)
            fade_in(card, 40 + 60 * i)
            grid.attach(card, i % 3, i // 3, 1, 1)
        tip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["bk-tip"], valign=Gtk.Align.FILL)
        tip.append(Gtk.Image(icon_name="dialog-information-symbolic", pixel_size=28, halign=Gtk.Align.START))
        tip.append(Gtk.Label(label=tr("rd_home_tip"), xalign=0, wrap=True, max_width_chars=10, css_classes=["heading"]))
        tip.append(Gtk.Label(label=tr("rd_safe"), xalign=0, yalign=0, wrap=True, max_width_chars=10, vexpand=True, css_classes=["dim-label"]))
        fade_in(tip, 40 + 60 * 5)
        grid.attach(tip, 2, 1, 1, 1)
        page.append(grid)
        return self._scroll(page)

    def open_mount(self, path=""):
        """Окно «Открыть копию диска» (общее для программы; кнопка также есть на вкладке «Резервные копии»)."""
        from .winhost import get_host
        get_host(self.win).open_mount(path)

    def use_image(self, path, size):
        """Файл-образ как источник для поиска файлов."""
        self.sel_part = rl.Part(path, os.path.basename(path), size or 0, "", "", "", "", False, "image")
        self._go("files")

    def _image_banner(self, img):
        row = Gtk.Box(spacing=10, css_classes=["ui-card"])
        row.append(Gtk.Image(icon_name="media-floppy-symbolic", pixel_size=28))
        row.append(Gtk.Label(label=tr("rd_src_image", n=img.name), xalign=0, hexpand=True, ellipsize=3,
                             tooltip_text=img.path, css_classes=["heading"]))
        b = Gtk.Button(label=tr("rd_src_reset"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)

        def reset(*_):
            self.sel_part = None
            self.refresh()
        b.connect("clicked", reset)
        row.append(b)
        return row

    # ================= файлы =================
    def _files_page(self):
        page = self._page()
        page.append(self._head(tr("rd_files_title"), tr("rd_files_sub")))
        page.append(Gtk.Label(label=tr("rd_step1"), xalign=0, css_classes=["heading"]))
        self.part_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(self.part_box)

        page.append(Gtk.Label(label=tr("rd_step2"), xalign=0, css_classes=["heading"]))
        typ = Gtk.Box(spacing=16)
        self.fam = {}
        for k in FAM_KEYS:
            cb = Gtk.CheckButton(label=tr("rd_f_" + k), active=k in ("photo", "video", "doc"))
            self.fam[k] = cb
            typ.append(cb)
        page.append(typ)

        page.append(Gtk.Label(label=tr("rd_step3"), xalign=0, css_classes=["heading"]))
        self.mode = Gtk.DropDown.new_from_strings([tr("rd_m_" + m) for m in MODES])
        self.mode.connect("notify::selected", lambda *_: self._sync())
        page.append(self.mode)
        self.mode_hint = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.mode_hint)

        page.append(Gtk.Label(label=tr("rd_step4"), xalign=0, css_classes=["heading"]))
        orow = Gtk.Box(spacing=10, css_classes=["ui-card"])
        orow.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=24))
        self.out_lbl = Gtk.Label(xalign=0, hexpand=True, ellipsize=2)
        orow.append(self.out_lbl)
        b_out = Gtk.Button(label=tr("rd_change"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        b_out.connect("clicked", lambda *_: self._pick_out())
        orow.append(b_out)
        page.append(orow)
        self.out_state = Gtk.Label(xalign=0, wrap=True)
        page.append(self.out_state)

        btns = Gtk.Box(spacing=10, margin_top=6)
        self.b_start = Gtk.Button(label=tr("rd_start"), css_classes=["btn-accent"])
        self.b_start.connect("clicked", lambda *_: self._start_files())
        self.b_stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], sensitive=False)
        self.b_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        self.b_view = Gtk.Button(label=tr("rd_view"), css_classes=["btn-std"], visible=False)
        self.b_view.connect("clicked", lambda *_: ResultsWindow(self.win, rf.latest_run(self.outdir)).present())
        for b in (self.b_start, self.b_stop, self.b_view):
            btns.append(b)
        page.append(btns)
        self.prog = Gtk.ProgressBar(visible=False, show_text=True, css_classes=["rc-progress"])
        page.append(self.prog)
        self.found = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"], visible=False)
        page.append(self.found)
        self._sync()
        return self._scroll(page)

    def _sync(self):
        self.mode_hint.set_label(tr("rd_h_" + MODES[self.mode.get_selected()]))
        self.out_lbl.set_label(self.outdir)
        self.out_lbl.set_tooltip_text(self.outdir)
        self._check_out()

    def _check_out(self):
        if not self.sel_part:
            self.out_state.set_label(tr("rd_out_wait"))
            self.out_state.set_css_classes(["dim-label"])
            return
        why = rl.check_output(self.sel_part, self.outdir, _dev_of)
        if why:
            self.out_state.set_label("✗ " + tr("rd_out_" + why))
            self.out_state.set_css_classes(["error"])
        else:
            self.out_state.set_label("✓ " + tr("rd_out_ok"))
            self.out_state.set_css_classes(["success"])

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
                self._sync()
        dlg.select_folder(self.win, None, done)

    def _fill_parts(self, txt):
        keep = self.sel_part.path if self.sel_part else None
        img = self.sel_part if (self.sel_part and self.sel_part.kind == "image") else None
        parts = rl.parse_lsblk(txt, bool(os.environ.get("SUITE_SHOW_LOOP")))
        disks = rl.parse_disks(txt, bool(os.environ.get("SUITE_SHOW_LOOP")))
        self.sel_part = img or next((p for p in parts if p.path == keep), None)
        _clear(self.part_box)
        if img:
            # источник — файл-копия: карту дисков не показываем, чтобы случайно не выбрать настоящий диск
            self.part_box.append(self._image_banner(img))
            self._check_out()
            return
        if not parts:
            self.part_box.append(Gtk.Label(label=tr("rd_no_parts"), css_classes=["empty-state"], margin_top=20,
                                           margin_bottom=20))
            self._check_out()
            return
        self.part_box.append(_disk_map(parts, disks, "part", self.sel_part, self._pick_part))
        self._check_out()

    def _pick_part(self, p):
        self.sel_part = p
        self._check_out()

    def _start_files(self):
        if self.job is not None:
            return
        if not self.sel_part:
            return self._info(tr("rd_need_part"))
        ntfs = MODES[self.mode.get_selected()] == "ntfs"
        if not ntfs and not shutil.which(rl.TOOL):
            return self._info(tr("rd_missing"))
        fams = [k for k in FAM_KEYS if self.fam[k].get_active()]
        if not fams and not ntfs:
            return self._info(tr("rd_need_types"))
        why = rl.check_output(self.sel_part, self.outdir, _dev_of)
        if why:
            return self._info(tr("rd_out_" + why))
        d = Adw.MessageDialog.new(self.win, tr("rd_confirm_title"),
                                  tr("rd_confirm_body", src=self.sel_part.path, out=self.outdir))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("rd_start"))
        d.set_default_response("no")
        d.connect("response", lambda _d, r: self._run_files(fams) if r == "yes" else None)
        d.present()

    def _run_files(self, fams):
        if MODES[self.mode.get_selected()] == "ntfs":
            from .recover_extra import start_ntfs
            return start_ntfs(self)
        self.run_dir = rf.new_run_dir(self.outdir)       # каждый запуск - в своей папке с датой, старые результаты не смешиваются
        try:
            script = rl.photorec_script(self.sel_part, self.run_dir, fams, MODES[self.mode.get_selected()] == "whole",
                                        _user())
        except ValueError as e:
            return self._info(str(e))
        self.b_start.set_sensitive(False)
        self.b_stop.set_sensitive(True)
        self.b_view.set_visible(True)
        self.prog.set_visible(True)
        self.found.set_visible(True)
        self.found.set_label(tr("rd_running"))
        job = Job(title=tr("rd_job", p=self.sel_part.path), script=script, root=True, quiet=True,
                  on_done=self._files_done)
        job.line_cb = self._files_line
        self._t0 = time.monotonic()
        self.prog.set_fraction(0)
        self.prog.set_text(_eta_text(0, self._t0))
        self.job = job
        self.win.runner.submit(job)
        self._timer = GLib.timeout_add(1500, self._tick)

    def _summary(self):
        c = rl.count_recovered(self.run_dir)
        parts = [f"{tr('rd_f_' + k)}: {v}" for k, v in rl.human_summary_keys(c)]
        return ", ".join(parts), sum(c.values())

    def _files_line(self, line):
        line = line.strip()
        if line.startswith("PROGRESS "):
            try:
                f = min(1.0, max(0.0, int(line[9:]) / 100))
            except ValueError:
                return
            self.prog.set_fraction(f)
            self.prog.set_text(_eta_text(f, self._t0))

    def _tick(self):
        if self.job is None:
            self._timer = 0
            return False
        text, n = self._summary()
        self.found.set_label(tr("rd_found", n=n, s=text) if n else tr("rd_running"))
        return True

    def _files_done(self, job):
        self.job = None
        self.b_start.set_sensitive(True)
        self.b_stop.set_sensitive(False)
        self.prog.set_visible(False)
        text, n = self._summary()
        if n:
            self.found.set_label(tr("rd_done", n=n, s=text))
            ResultsWindow(self.win, self.run_dir).present()
        elif job.state == DONE:
            log = [x[4:].strip() for x in job.tail if x.startswith("LOG ") and x[4:].strip()]
            self.found.set_label(tr("rd_done_none") + ("\n" + tr("rd_log") + "\n" + "\n".join(log[-6:]) if log else ""))
        else:
            tail = "\n".join(x for x in job.tail[-4:] if x.strip())
            self.found.set_label(tr("rd_failed") + ("\n" + tail if tail else ""))
        self.win.set_status(self.found.get_label().split("\n")[0])

    # ================= разделы =================
    def _parts_page(self):
        page = self._page()
        page.append(self._head(tr("rp_title"), tr("rp_sub")))
        page.append(Gtk.Label(label=tr("rp_step1"), xalign=0, css_classes=["heading"]))
        self.disk_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.append(self.disk_box)

        page.append(Gtk.Label(label=tr("rp_step2"), xalign=0, css_classes=["heading"]))
        row = Gtk.Box(spacing=10)
        self.deep = Gtk.Switch(valign=Gtk.Align.CENTER)
        row.append(self.deep)
        row.append(Gtk.Label(label=tr("rp_deep"), xalign=0, hexpand=True, wrap=True))
        page.append(row)
        page.append(Gtk.Label(label=tr("rp_deep_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))

        btns = Gtk.Box(spacing=10, margin_top=4)
        self.p_start = Gtk.Button(label=tr("rp_scan"), css_classes=["btn-accent"])
        self.p_start.connect("clicked", lambda *_: self._scan_parts())
        self.p_stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], sensitive=False)
        self.p_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        btns.append(self.p_start)
        btns.append(self.p_stop)
        page.append(btns)
        self.p_prog = Gtk.ProgressBar(visible=False, show_text=True, css_classes=["rc-progress"])
        page.append(self.p_prog)
        self.p_state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"], visible=False)
        page.append(self.p_state)
        self.p_hint = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"], visible=False)
        page.append(self.p_hint)
        self.res_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.res_box)
        self.cmp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["ui-card"], visible=False)
        page.append(self.cmp_box)
        self.b_rest = Gtk.Button(label=tr("rp_restore"), css_classes=["btn-accent"], halign=Gtk.Align.START,
                                 visible=False, sensitive=False)
        self.b_rest.connect("clicked", lambda *_: self._ask_restore())
        page.append(self.b_rest)
        return self._scroll(page)

    def _fill_disks(self, txt):
        keep = self.sel_disk.path if self.sel_disk else None
        disks = rl.parse_disks(txt, bool(os.environ.get("SUITE_SHOW_LOOP")))
        parts = rl.parse_lsblk(txt, bool(os.environ.get("SUITE_SHOW_LOOP")))
        self.sel_disk = next((d for d in disks if d.path == keep), None)
        _clear(self.disk_box)
        if not disks:
            self.disk_box.append(Gtk.Label(label=tr("rd_no_parts"), css_classes=["empty-state"], margin_top=20,
                                           margin_bottom=20))
        else:
            self.disk_box.append(_disk_map(parts, disks, "disk", self.sel_disk, self._pick_disk))
        self._lsblk_txt = txt

    def _pick_disk(self, d):
        self.sel_disk = d

    def refresh(self):
        txt = _lsblk()
        self._fill_parts(txt)
        self._fill_disks(txt)
        self.image.refresh(txt)
        self.repair.refresh(txt)
        self._sync()

    def _scan_parts(self):
        if self.job is not None:
            return
        d = self.sel_disk
        if not d:
            return self._info(tr("rp_need_disk"))
        kind, table = pr.table_from_lsblk(self._lsblk_txt, d.path, d.sector)
        seeds = [s + z for s, z in table]
        try:
            script = pr.scan_command(d.path, self.deep.get_active(), seeds)
        except pr.PlanError as e:
            return self._info(str(e))
        self._scan_ctx = (d, kind, table)
        self.found_parts = []
        self.part_checks = {}
        _clear(self.res_box)
        self.cmp_box.set_visible(False)
        self.p_hint.set_visible(False)
        self.b_rest.set_visible(False)
        self.p_start.set_sensitive(False)
        self.p_stop.set_sensitive(True)
        self.p_prog.set_visible(True)
        self.p_prog.set_fraction(0)
        self._t0 = time.monotonic()
        self.p_prog.set_text(_eta_text(0, self._t0))
        self.p_state.set_visible(True)
        self.p_state.set_label(tr("rp_found_n", n=0))

        job = Job(title=tr("rp_job", d=d.path), script=script, root=True, quiet=True, on_done=self._scan_done)
        job.line_cb = self._scan_line
        self.job = job
        self.win.runner.submit(job)

    def _scan_line(self, line):
        line = line.strip()
        if line.startswith("PROGRESS "):
            try:
                f = min(1.0, max(0.0, int(line[9:]) / 100))
                self.p_prog.set_fraction(f)
                self.p_prog.set_text(_eta_text(f, self._t0))
            except ValueError:
                pass
        elif line.startswith("FOUND "):
            try:
                f = ps.Found(**json.loads(line[6:]))
            except (ValueError, TypeError):
                return
            _d, _k, table = self._scan_ctx
            st = ps.classify([f], table)[0][1]
            self.found_parts.append((f, st))
            self.p_state.set_label(tr("rp_found_n", n=len(self.found_parts)))
            self.res_box.append(self._part_card(f, st))

    def _scan_done(self, job):
        self.job = None
        self.p_start.set_sensitive(True)
        self.p_stop.set_sensitive(False)
        self.p_prog.set_visible(False)
        n = len(self.found_parts)
        if job.state != DONE:
            tail = "\n".join(x for x in job.tail[-3:] if x.strip())
            self.p_state.set_label(tr("rd_failed") + ("\n" + tail if tail else ""))
        elif n == 0:
            self.p_state.set_label(tr("rp_none"))
        else:
            lost = sum(1 for _f, s in self.found_parts if s == "lost")
            self.p_state.set_label(tr("rp_done", n=n, lost=lost))
        self.win.set_status(self.p_state.get_label().split("\n")[0])
        self._upd_restore()

    def _part_card(self, f, st):
        card = Gtk.Box(spacing=12, css_classes=["ui-card"])
        chk = Gtk.CheckButton(valign=Gtk.Align.CENTER, sensitive=st == "lost", active=st == "lost")
        chk.connect("toggled", lambda *_: self._upd_restore())
        self.part_checks[f.start] = chk
        card.append(chk)
        card.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=36))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        title = f"{f.fs.upper()} · {human(f.size)}" + (f" · «{f.label}»" if f.label else "")
        v.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
        v.append(Gtk.Label(label=tr("rp_where", s=human(f.start), e=human(f.end)), xalign=0, css_classes=["dim-label"]))
        v.append(Gtk.Label(label=tr("rp_st_" + st + "_d"), xalign=0, wrap=True, css_classes=["dim-label"]))
        card.append(v)
        badge = {"lost": "ui-badge-new", "present": "ui-badge-ok", "conflict": "ui-badge-warn"}[st]
        card.append(Gtk.Label(label=tr("rp_st_" + st), valign=Gtk.Align.CENTER, css_classes=[badge]))
        b = Gtk.Button(label=tr("rp_inside"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self._preview(f))
        card.append(b)
        return card

    def _upd_restore(self):
        done = self.job is None and bool(self.found_parts)
        sel = [f for f, st in self.found_parts if st == "lost" and self.part_checks[f.start].get_active()]
        lost = any(st == "lost" for _f, st in self.found_parts)
        self.b_rest.set_visible(done)
        self.b_rest.set_sensitive(bool(sel))
        self.b_rest.set_label(tr("rp_restore_n", n=len(sel)) if sel else tr("rp_restore"))
        self.p_hint.set_visible(done and not sel)
        self.p_hint.set_label(tr("rp_pick_hint") if lost else tr("rp_nothing_hint"))
        self._fill_compare(sel)

    def _fill_compare(self, sel):
        _clear(self.cmp_box)
        if not self.found_parts or self.job is not None or not getattr(self, "_scan_ctx", None):
            self.cmp_box.set_visible(False)
            return
        d, _kind, table = self._scan_ctx
        self.cmp_box.set_visible(True)
        self.cmp_box.append(Gtk.Label(label=tr("rp_cmp_title"), xalign=0, css_classes=["title-4"]))
        have = []
        for i, (st, sz) in enumerate(sorted(table)):
            fnd = next((f for f, _s in self.found_parts if abs(f.start - st) < 1 << 20), None)
            title = (fnd.label if fnd and fnd.label else tr("rp_part_n", n=i + 1))
            sub = " · ".join(x for x in ((fnd.fs.upper() if fnd else ""), human(sz)) if x)
            have.append((st, sz, title, sub, "rc-seg-have"))
        self.cmp_box.append(Gtk.Label(label=tr("rp_before"), xalign=0, css_classes=["heading"]))
        if have:
            self.cmp_box.append(_seg_bar(d.size, have))
        else:
            self.cmp_box.append(Gtk.Label(label=tr("rp_empty_table"), css_classes=["dim-label", "rc-seg", "rc-seg-free"],
                                          hexpand=True))
        new = [(f.start, f.size, f.label or f"{f.fs.upper()}", f"{f.fs.upper()} · {human(f.size)}", "rc-seg-new")
               for f in sel]
        after = [h for h in have if not any(h[0] < f.end and f.start < h[0] + h[1] for f in sel)] + new
        self.cmp_box.append(Gtk.Label(label=tr("rp_after"), xalign=0, css_classes=["heading"], margin_top=8))
        self.cmp_box.append(_seg_bar(d.size, after))
        scale = Gtk.Box(margin_top=2)
        scale.append(Gtk.Label(label=tr("rp_scale_start"), xalign=0, hexpand=True, css_classes=["dim-label"]))
        scale.append(Gtk.Label(label=tr("rp_scale_end", size=human(d.size)), xalign=1, css_classes=["dim-label"]))
        self.cmp_box.append(scale)
        leg = Gtk.Box(spacing=14, margin_top=4)
        leg.append(Gtk.Label(label="■ " + tr("rp_leg_have"), css_classes=["rc-leg-have"]))
        leg.append(Gtk.Label(label="■ " + tr("rp_leg_new"), css_classes=["rc-leg-new"]))
        leg.append(Gtk.Label(label="■ " + tr("rp_leg_free"), css_classes=["dim-label"]))
        self.cmp_box.append(leg)

    def _preview(self, f):
        d = self._scan_ctx[0]
        try:
            script = pr.preview_script(d.path, f)
        except pr.PlanError:
            return self._info(tr("rp_no_preview"))

        def done(job):
            if job.state != DONE:
                return self._info(tr("rp_preview_fail") + "\n" + "\n".join(job.tail[-3:]))
            info = pr.parse_preview(job.tail)
            self._show_preview(f, info)
        self.win.runner.submit(Job(title=tr("rp_job_prev"), script=script, root=True, quiet=True, on_done=done))

    def _show_preview(self, f, info):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        head = Gtk.Box(spacing=12)
        head.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=40))
        hv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        hv.append(Gtk.Label(label=(f.label or f.fs.upper()), xalign=0, css_classes=["title-4"]))
        hv.append(Gtk.Label(label=f"{f.fs.upper()} · {human(f.size)}", xalign=0, css_classes=["dim-label"]))
        head.append(hv)
        box.append(head)
        if info["usage"]:
            total, used = info["usage"]
            frac = min(1.0, used / total) if total else 0
            bar = Gtk.ProgressBar(fraction=frac, show_text=False, css_classes=["rc-usage"])
            box.append(bar)
            box.append(Gtk.Label(label=tr("rp_pv_used", used=human(used), total=human(total), pct=int(frac * 100)),
                                 xalign=0, css_classes=["dim-label"]))
        box.append(Gtk.Label(label=tr("rp_pv_top"), xalign=0, css_classes=["heading"], margin_top=4))
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        items = info["items"]
        for it in items[:200]:
            name = it.rstrip("/")
            is_dir = it.endswith("/") or "." not in name
            r = Gtk.Box(spacing=10, margin_top=5, margin_bottom=5, margin_start=8, margin_end=8)
            r.append(Gtk.Image(icon_name="folder-symbolic" if is_dir else "text-x-generic-symbolic"))
            r.append(Gtk.Label(label=name, xalign=0, ellipsize=3, hexpand=True))
            lb.append(r)
        if not items:
            lb.append(Gtk.Label(label=tr("rp_empty"), css_classes=["dim-label"], margin_top=12, margin_bottom=12))
        if len(items) > 200:
            lb.append(Gtk.Label(label=tr("rp_pv_more", n=len(items) - 200), css_classes=["dim-label"], margin_top=6))
        box.append(Gtk.ScrolledWindow(min_content_height=300, min_content_width=520, vexpand=True, child=lb))
        dlg = Adw.MessageDialog.new(self.win, tr("rp_pv_title"), tr("rp_pv_note"))
        dlg.set_extra_child(box)
        dlg.add_response("ok", tr("ok"))
        dlg.present()

    def _ask_restore(self):
        d, kind, table = self._scan_ctx
        sel = [f for f, st in self.found_parts if st == "lost" and self.part_checks[f.start].get_active()]
        try:
            script = pr.restore_script(d.path, d.size, d.sector, sel, table, kind or d.pttype or None, not d.pttype)
        except pr.PlanError as e:
            return self._info(str(e))
        lab = Gtk.Label(label=tr("rp_confirm_body", n=len(sel), d=d.path), xalign=0, wrap=True, max_width_chars=60)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(lab)
        box.append(Gtk.Label(label=tr("type_confirm", n=os.path.basename(d.path)), xalign=0, wrap=True))
        entry = Gtk.Entry()
        box.append(entry)
        dlg = Adw.MessageDialog.new(self.win, tr("rp_confirm_title"), "")
        dlg.set_extra_child(box)
        dlg.add_response("no", tr("btn_cancel"))
        dlg.add_response("yes", tr("rp_restore_btn"))
        dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("no")
        dlg.set_response_enabled("yes", False)
        entry.connect("changed", lambda e: dlg.set_response_enabled("yes", e.get_text().strip() == os.path.basename(d.path)))

        def go(_d, r):
            if r != "yes":
                return
            self.p_start.set_sensitive(False)
            self.b_rest.set_sensitive(False)
            job = Job(title=tr("rp_job_rest", d=d.path), script=script, root=True, quiet=True, on_done=self._restored)
            self.job = job
            self.win.runner.submit(job)
        dlg.connect("response", go)
        dlg.present()

    def _restored(self, job):
        self.job = None
        self.p_start.set_sensitive(True)
        self.win.set_status(tr("rp_restored") if job.state == DONE else tr("rd_failed"))
        if job.state == DONE:
            self._info(tr("rp_restored_body"), tr("rp_restored"))
            self.refresh()
            self.found_parts = []
            _clear(self.res_box)
            self.b_rest.set_visible(False)
            self.cmp_box.set_visible(False)
            self.p_hint.set_visible(False)
            self.p_state.set_visible(False)
        else:
            self._info("\n".join(x for x in job.tail[-6:] if x.strip()), tr("rd_failed"))
            self._upd_restore()
