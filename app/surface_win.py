# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Отдельное окно «Проверка диска» в стиле утилит вроде Victoria: вкладки Стандартно / SMART / Тесты."""
from __future__ import annotations

import os
import subprocess
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from core import imaging as im  # noqa: E402
from core import recover_logic as rl  # noqa: E402
from core import surface as sf  # noqa: E402
from core import units
from core.disk_model import human  # noqa: E402

from .i18n import tr  # noqa: E402
from .runner import DONE, Job  # noqa: E402

COLORS = ("sf-c0", "sf-c1", "sf-c2", "sf-c3", "sf-c4", "sf-c5", "sf-c6")
LABELS = ("8", "25", "75", "250", "1000", ">1000", "Err")
BLOCKS = (128, 256, 512, 1024, 4096)
BARS = 100
GRAPH_H = 150


def _rd():
    from . import recover_disk
    return recover_disk


class SurfaceWindow(Adw.Window):
    def __init__(self, host):
        super().__init__(title=tr("vw_title"), transient_for=host.win, modal=False)
        self.set_default_size(1040, 760)
        self.h = host
        self.win = host.win
        self.disks = []
        self.job = None
        self._hist = [0] * 7
        self._speeds = [0.0] * BARS
        self._t0 = 0.0
        self._lines = []
        self._sm = {"before": [], "after": []}
        self._sec = None
        self._fixed = self._still = 0
        self._mode = "verify"
        self._lastpct = 0
        self.connect("close-request", self._on_close)
        self.set_content(self._build())
        self.reload()

    # ---------------------------------------------------------------- построение
    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        hb = Adw.HeaderBar()
        root.append(hb)
        top = Gtk.Box(spacing=10, margin_top=10, margin_start=14, margin_end=14, margin_bottom=6)
        top.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=26))
        top.append(Gtk.Label(label=tr("vw_device"), css_classes=["heading"]))
        self.dd = Gtk.DropDown.new_from_strings([""])
        self.dd.set_hexpand(True)
        self.dd.set_tooltip_text(tr("vw_pick_hint"))
        self.dd.add_css_class("vw-picker")
        self.dd.connect("notify::selected", lambda *_: self._disk_changed())
        top.append(self.dd)
        b = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("vw_reload"), css_classes=["btn-std"])
        b.connect("clicked", lambda *_: self.reload())
        top.append(b)
        self.led = Gtk.Label(label="—", css_classes=["vw-led", "vw-led-none"], width_request=110)
        top.append(self.led)
        root.append(top)
        root.append(Gtk.Label(label="▼ " + tr("vw_pick_hint"), xalign=0, margin_start=16, margin_bottom=4,
                              css_classes=["dim-label"]))
        nb = Gtk.Notebook(vexpand=True, margin_start=10, margin_end=10)
        nb.append_page(self._tab_std(), Gtk.Label(label=tr("vw_tab_std")))
        nb.append_page(self._tab_smart(), Gtk.Label(label=tr("vw_tab_smart")))
        nb.append_page(self._tab_tests(), Gtk.Label(label=tr("vw_tab_tests")))
        nb.set_current_page(2)
        root.append(nb)
        self.log = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                css_classes=["vw-log"], left_margin=8, top_margin=4)
        sc = Gtk.ScrolledWindow(child=self.log, min_content_height=130, margin_start=10, margin_end=10,
                                margin_bottom=10, margin_top=6)
        self._sc = sc
        root.append(sc)
        return root

    def _kv(self, grid, row, key):
        grid.attach(Gtk.Label(label=tr("vw_i_" + key), xalign=0, css_classes=["dim-label"]), 0, row, 1, 1)
        v = Gtk.Label(label="—", xalign=0, hexpand=True, selectable=True, wrap=True, css_classes=["heading"])
        grid.attach(v, 1, row, 1, 1)
        return v

    def _tab_std(self):
        g = Gtk.Grid(column_spacing=24, row_spacing=10, margin_top=16, margin_start=16, margin_end=16)
        self.std = {}
        for i, k in enumerate(("model", "serial", "firmware", "capacity", "lba", "sector", "rotation", "transport", "path",
                               "table")):
            self.std[k] = self._kv(g, i, k)
        return Gtk.ScrolledWindow(child=g, hscrollbar_policy=Gtk.PolicyType.NEVER)

    def _tab_smart(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_start=8, margin_end=8)
        bar = Gtk.Box(spacing=10)
        self.b_smart = Gtk.Button(label=tr("vw_get_smart"), css_classes=["btn-accent"])
        self.b_smart.connect("clicked", lambda *_: self._read_smart())
        bar.append(self.b_smart)
        self.smart_msg = Gtk.Label(xalign=0, hexpand=True, wrap=True, css_classes=["dim-label"])
        bar.append(self.smart_msg)
        box.append(bar)
        self.smart_grid = Gtk.Grid(column_spacing=18, row_spacing=6, margin_bottom=10)
        box.append(Gtk.ScrolledWindow(child=self.smart_grid, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        return box

    def _tab_tests(self):
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        wrap.append(self._tab_tests_body())
        wrap.append(Gtk.Label(label=tr("sf_not_wipe"), xalign=0, wrap=True, margin_start=6,
                              css_classes=["dim-label"]))
        return wrap

    def _tab_tests_body(self):
        outer = Gtk.Box(spacing=14, margin_top=10, margin_start=6, margin_end=6)
        # слева: карта блоков и график скорости
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True)
        self.map = Gtk.Grid(column_spacing=2, row_spacing=2, column_homogeneous=True, css_classes=["vw-panel"])
        self.cell_w = []
        for i in range(sf.CELLS):
            w = Gtk.Box(css_classes=["sf-cell", "sf-none"], hexpand=True)
            self.cell_w.append(w)
            self.map.attach(w, i % 25, i // 25, 1, 1)
        left.append(Gtk.Label(label=tr("vw_map"), xalign=0, css_classes=["dim-label"]))
        left.append(self.map)
        gh = Gtk.Box(spacing=8)
        gh.append(Gtk.Label(label=tr("vw_graph"), xalign=0, hexpand=True, css_classes=["dim-label"]))
        self.gmax = Gtk.Label(label="", css_classes=["dim-label"])
        gh.append(self.gmax)
        left.append(gh)
        self.graph = Gtk.Box(homogeneous=True, spacing=1, css_classes=["vw-panel"], height_request=GRAPH_H + 12)
        self.bars = []
        for _ in range(BARS):
            b = Gtk.Box(css_classes=["vw-bar"], valign=Gtk.Align.END, vexpand=True)
            b.set_size_request(-1, 1)
            self.bars.append(b)
            self.graph.append(b)
        left.append(self.graph)
        self.info = Gtk.Label(xalign=0, css_classes=["heading"], wrap=True)
        left.append(self.info)
        outer.append(left)
        # справа: панель управления
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, width_request=330)
        g = Gtk.Grid(column_spacing=8, row_spacing=6)
        g.attach(Gtk.Label(label=tr("vw_start_lba"), xalign=0), 0, 0, 1, 1)
        self.e_lo = Gtk.Entry(text="0", hexpand=True, css_classes=["vw-entry"])
        g.attach(self.e_lo, 1, 0, 1, 1)
        g.attach(Gtk.Label(label=tr("vw_end_lba"), xalign=0), 0, 1, 1, 1)
        self.e_hi = Gtk.Entry(text="0", hexpand=True, css_classes=["vw-entry"])
        g.attach(self.e_hi, 1, 1, 1, 1)
        bm = Gtk.Button(label="MAX", css_classes=["btn-std"])
        bm.connect("clicked", lambda *_: self._set_range_max())
        g.attach(bm, 2, 1, 1, 1)
        g.attach(Gtk.Label(label=tr("vw_block"), xalign=0), 0, 2, 1, 1)
        self.blk = Gtk.DropDown.new_from_strings([units.label(b) for b in BLOCKS])
        self.blk.set_selected(3)
        g.attach(self.blk, 1, 2, 2, 1)
        right.append(g)
        btns = Gtk.Box(spacing=10)
        self.b_start = Gtk.Button(label="▶  " + tr("vw_start"), css_classes=["btn-accent"], hexpand=True)
        self.b_start.connect("clicked", lambda *_: self._start())
        self.b_stop = Gtk.Button(label="■  " + tr("vw_stop"), css_classes=["btn-danger"], hexpand=True, sensitive=False)
        self.b_stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        btns.append(self.b_start)
        btns.append(self.b_stop)
        right.append(btns)
        self.prog = Gtk.ProgressBar(show_text=True, css_classes=["rc-progress"])
        right.append(self.prog)
        # счётчики по времени чтения
        right.append(Gtk.Label(label=tr("vw_counters"), xalign=0, css_classes=["dim-label"], wrap=True))
        cg = Gtk.Grid(column_spacing=10, row_spacing=4, css_classes=["vw-panel"])
        self.cnt = []
        self.logchk = []
        for i in range(7):
            cg.attach(Gtk.Box(css_classes=["sf-cell", COLORS[i]], width_request=18, height_request=18), 0, i, 1, 1)
            cg.attach(Gtk.Label(label=LABELS[i], xalign=1, width_chars=6, css_classes=["vw-mono"]), 1, i, 1, 1)
            c = Gtk.Label(label="0", xalign=1, hexpand=True, css_classes=["vw-count"])
            self.cnt.append(c)
            cg.attach(c, 2, i, 1, 1)
            k = Gtk.CheckButton(active=i >= 4, tooltip_text=tr("vw_tolog"))
            self.logchk.append(k)
            cg.attach(k, 3, i, 1, 1)
        right.append(cg)
        # режимы
        right.append(Gtk.Label(label=tr("vw_mode"), xalign=0, css_classes=["dim-label"]))
        mg = Gtk.Grid(column_spacing=14, row_spacing=6, css_classes=["vw-panel"])
        self.mode_btn = {}
        first = None
        for i, m in enumerate(sf.MODES):
            r = Gtk.CheckButton(label=tr("vw_m_" + m), tooltip_text=tr("sf_h_" + m))
            if first is None:
                first = r
                r.set_active(True)
            else:
                r.set_group(first)
            self.mode_btn[m] = r
            mg.attach(r, i % 2, i // 2, 1, 1)
        right.append(mg)
        self.mode_hint = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        right.append(self.mode_hint)
        for m, r in self.mode_btn.items():
            r.connect("toggled", lambda w, m=m: self._mode_changed() if w.get_active() else None)
        self._mode_changed()
        outer.append(right)
        return outer

    # ---------------------------------------------------------------- диски
    def reload(self):
        if self.job is not None:
            return
        self.disks = rl.parse_disks(_rd()._lsblk(), bool(os.environ.get("SUITE_SHOW_LOOP")))
        keep = self.cur().path if self.cur() else None
        names = [f"{_rd()._disk_title(d)} — {human(d.size)} ({d.path})" for d in self.disks] or [tr("rd_no_parts")]
        self.dd.set_model(Gtk.StringList.new(names))
        idx = next((i for i, d in enumerate(self.disks) if d.path == keep), 0)
        self.dd.set_selected(idx)
        self._disk_changed()

    def cur(self):
        i = self.dd.get_selected() if hasattr(self, "dd") else 0
        return self.disks[i] if 0 <= i < len(self.disks) else None

    def _disk_changed(self):
        d = self.cur()
        self._set_range_max()
        self.led.set_label("—")
        self.led.set_css_classes(["vw-led", "vw-led-none"])
        for k, v in self.std.items():
            v.set_label("—")
        if not d:
            return
        lba = d.size // d.sector
        vals = {"model": _rd()._disk_title(d), "capacity": f"{human(d.size)} ({d.size:,} байт)".replace(",", " "),
                "lba": f"{lba:,}".replace(",", " "), "sector": f"{d.sector} байт", "path": d.path,
                "table": (d.pttype or "—").upper()}
        vals.update(self._media(d))
        for k, v in vals.items():
            self.std[k].set_label(v)
        self._clear_smart()

    @staticmethod
    def _media(d):
        """Тип носителя и интерфейс без root: из lsblk (ROTA, TRAN)."""
        try:
            o = subprocess.run(["lsblk", "-dno", "ROTA,TRAN", d.path], capture_output=True, text=True,
                               timeout=8).stdout.split()
        except (OSError, subprocess.SubprocessError):
            o = []
        rota = o[0] if o else ""
        tran = (o[1] if len(o) > 1 else "").lower()
        path = d.path
        if path.startswith("/dev/loop"):
            kind, iface = tr("vw_k_loop"), tr("vw_t_file")
        else:
            kind = tr("vw_k_hdd") if rota == "1" else (tr("vw_k_ssd") if rota == "0" else "—")
            if path.startswith("/dev/nvme") or tran == "nvme":
                kind, iface = (tr("vw_k_nvme"), "NVMe (PCIe)")
            else:
                iface = {"sata": "SATA", "usb": "USB", "ata": "SATA", "sas": "SAS", "mmc": "MMC / SD"}.get(tran, tran.upper() or "—")
                if path.startswith("/dev/mmcblk"):
                    iface = "MMC / SD"
                if tran == "usb" and rota == "0":
                    kind = tr("vw_k_usb")
        return {"rotation": kind, "transport": iface}

    def _set_range_max(self):
        d = self.cur()
        self.e_lo.set_text("0")
        self.e_hi.set_text(str(max(0, d.size // d.sector - 1)) if d else "0")

    # ---------------------------------------------------------------- SMART
    def _clear_smart(self):
        c = self.smart_grid.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.smart_grid.remove(c)
            c = n
        self.smart_msg.set_label(tr("vw_smart_hint"))

    def _read_smart(self):
        d = self.cur()
        if not d:
            return
        if d.path.startswith("/dev/loop"):
            self.smart_msg.set_label(tr("im_h_loop"))
            return
        self._lines = []
        self.b_smart.set_sensitive(False)
        self.smart_msg.set_label(tr("im_health_run"))
        job = Job(title=tr("im_job_health", d=d.path), script=sf.info_script(d.path), root=True, quiet=True,
                  on_done=self._smart_done)
        job.line_cb = self._lines.append
        self.win.runner.submit(job)

    def _smart_done(self, _job):
        self.b_smart.set_sensitive(True)
        text = "\n".join(self._lines)
        if "NO_SMARTCTL" in text:
            self.smart_msg.set_label(tr("im_h_nosmart"))
            return
        info = sf.parse_info(text)
        rows = sf.parse_attrs(text)
        if not info and not rows:
            self.smart_msg.set_label(tr("im_h_unknown"))
            return
        for k in ("model", "serial", "firmware", "rotation", "transport"):
            if k in info:
                self.std[k].set_label(info[k])
        h = info.get("health", "")
        worst = "bad" if any(r["health"] == "bad" for r in rows) else ("warn" if any(r["health"] == "warn" for r in rows) else "ok")
        if h == "FAILED":
            worst = "bad"
        if h or rows:
            self.led.set_label({"ok": tr("vw_good"), "warn": tr("vw_warn"), "bad": tr("vw_bad")}[worst])
            self.led.set_css_classes(["vw-led", "vw-led-" + worst])
        self.smart_msg.set_label(tr("vw_smart_ok", n=len(rows)))
        self._clear_smart_cells()
        self._fill_smart(rows)
        self.smart_msg.set_label(tr("vw_smart_ok", n=len(rows)))

    def _clear_smart_cells(self):
        c = self.smart_grid.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.smart_grid.remove(c)
            c = n

    def _fill_smart(self, rows):
        heads = ("ID", tr("vw_a_name"), tr("vw_a_val"), tr("vw_a_worst"), tr("vw_a_thr"), "RAW", tr("vw_a_health"))
        for j, t in enumerate(heads):
            self.smart_grid.attach(Gtk.Label(label=t, xalign=0, css_classes=["vw-th"]), j, 0, 1, 1)
        dots = {"ok": "●●●●●", "warn": "●●●○○", "bad": "●○○○○"}
        for i, r in enumerate(rows, 1):
            vals = (str(r["id"]), r["name"], str(r["value"]) if r["value"] else "", str(r["worst"]) if r["worst"] else "",
                    str(r["thresh"]) if r["thresh"] else "", r["raw"], dots[r["health"]])
            for j, t in enumerate(vals):
                cls = ["vw-mono"]
                if j == 6:
                    cls.append("vw-h-" + r["health"])
                self.smart_grid.attach(Gtk.Label(label=t, xalign=0, css_classes=cls, selectable=(j == 5)), j, i, 1, 1)

    # ---------------------------------------------------------------- тесты
    def _mode_name(self):
        return next((m for m, r in self.mode_btn.items() if r.get_active()), "verify")

    def _mode_changed(self):
        m = self._mode_name()
        self.mode_hint.set_label(tr("sf_h_" + m))
        self.mode_hint.set_css_classes(["dim-label"] if m == "verify" else ["error"])

    def _say(self, text):
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), f"{time.strftime('%H:%M:%S')}  {text}\n")
        GLib.idle_add(lambda: self._sc.get_vadjustment().set_value(self._sc.get_vadjustment().get_upper()) or False)

    def _start(self):
        if self.job is not None:
            return
        d = self.cur()
        if not d:
            return self.h._info(tr("im_need_disk"))
        try:
            lo, hi = int(self.e_lo.get_text().strip()), int(self.e_hi.get_text().strip())
        except ValueError:
            return self.h._info(tr("vw_bad_range"))
        last = d.size // d.sector - 1
        if lo < 0 or hi < lo or hi > last:
            return self.h._info(tr("vw_bad_range"))
        m = self._mode_name()
        try:
            script = sf.surface_script(d.path, BLOCKS[self.blk.get_selected()], mode=m, sector=d.sector, lo_lba=lo,
                                       hi_lba=hi if hi < last else -1)
        except ValueError as e:
            return self.h._info(str(e))
        if m == "verify":
            return self._go(script, m, d, lo, hi)
        if d.mounted:
            return self.h._info(tr("sf_mounted"))
        self._confirm_write(script, m, d, lo, hi)

    def _confirm_write(self, script, m, d, lo, hi):
        name = os.path.basename(d.path)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=tr("sf_w_" + m), xalign=0, wrap=True, max_width_chars=60))
        chk = Gtk.CheckButton(label=tr("sf_w_chk"))
        box.append(chk)
        box.append(Gtk.Label(label=tr("type_confirm", n=name), xalign=0, wrap=True))
        entry = Gtk.Entry()
        box.append(entry)
        dlg = Adw.MessageDialog.new(self, tr("sf_w_title", d=d.path), "")
        dlg.set_extra_child(box)
        dlg.add_response("no", tr("btn_cancel"))
        dlg.add_response("yes", tr("sf_start_w"))
        dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("no")
        dlg.set_response_enabled("yes", False)

        def upd(*_):
            dlg.set_response_enabled("yes", chk.get_active() and entry.get_text().strip() == name)
        chk.connect("toggled", upd)
        entry.connect("changed", upd)
        dlg.connect("response", lambda _d, r: self._go(script, m, d, lo, hi) if r == "yes" else None)
        dlg.present()

    def _go(self, script, m, d, lo, hi):
        self._mode = m
        self._hist = [0] * 7
        self._speeds = [0.0] * BARS
        self._lastpct = 0
        self._fixed = self._still = 0
        self._sm = {"before": [], "after": []}
        self._sec = None
        for w in self.cell_w:
            w.set_css_classes(["sf-cell", "sf-none"])
        self._draw_graph()
        self._counters()
        self.info.set_label("")
        self.b_start.set_sensitive(False)
        self.b_stop.set_sensitive(True)
        self.prog.set_fraction(0)
        self._t0 = time.monotonic()
        self.prog.set_text(_rd()._eta_text(0, self._t0))
        self._say(tr("vw_log_start", d=d.path, lo=lo, hi=hi, m=tr("vw_m_" + m)))
        job = Job(title=tr("sf_job", d=d.path), script=script, root=True, quiet=True, on_done=self._done)
        job.line_cb = self._line
        self.job = job
        self.win.runner.submit(job)

    def _counters(self):
        for i, c in enumerate(self.cnt):
            c.set_label(str(self._hist[i]))

    def _draw_graph(self):
        mx = max(self._speeds) or 1.0
        for b, v in zip(self.bars, self._speeds):
            b.set_size_request(-1, max(1, int(GRAPH_H * v / mx)) if v else 1)
        self.gmax.set_label(tr("vw_gmax", s=f"{max(self._speeds):.0f}") if max(self._speeds) else "")

    def _line(self, line):
        line = line.strip()
        if line.startswith("PROGRESS "):
            try:
                pct = min(100, max(0, int(line[9:])))
            except ValueError:
                return
            self._lastpct = pct
            self.prog.set_fraction(pct / 100)
            self.prog.set_text(_rd()._eta_text(pct / 100, self._t0))
        elif line.startswith("SPEED "):
            try:
                v = float(line[6:])
            except ValueError:
                return
            i = min(BARS - 1, self._lastpct)
            self._speeds[i] = v
            self._draw_graph()
            self.info.set_label(tr("vw_info", p=self._lastpct, s=f"{v:.1f}"))
        elif line.startswith("HIST"):
            h = sf.parse_hist(line)
            if h:
                self._hist = h
                self._counters()
        elif line.startswith("CELLS"):
            c = sf.parse_cells(line)
            if c:
                for w, ch in zip(self.cell_w, c):
                    w.set_css_classes(["sf-cell", "sf-none" if ch == "." else COLORS[int(ch)]])
        elif line.startswith("BAD ") and self.logchk[6].get_active():
            self._say(tr("vw_log_bad", lba=line[4:]))
        elif line.startswith("WERR "):
            self._say(tr("vw_log_werr", lba=line[5:]))
        elif line.startswith("FIXED "):
            self._fixed = int(line[6:] or 0)
        elif line.startswith("STILL "):
            self._still = int(line[6:] or 0)
        elif line.startswith("### SMART_"):
            self._sec = "before" if line.endswith("BEFORE") else "after"
        elif self._sec:
            self._sm[self._sec].append(line)
        elif line.startswith("На диске есть подключённые"):
            self._say(line)

    def _done(self, job):
        self.job = None
        self.b_start.set_sensitive(True)
        self.b_stop.set_sensitive(False)
        h = self._hist
        if job.state != DONE:
            self._say(tr("sf_stopped"))
            self.prog.set_text(tr("sf_stopped"))
            return
        self.prog.set_fraction(1)
        self.prog.set_text("100%")
        for i in range(2, 7):
            if h[i] and self.logchk[i].get_active() and i != 6:
                self._say(tr("vw_log_cls", n=h[i], c=LABELS[i]))
        if self._mode == "verify":
            v = sf.verdict(h)
            self._say(tr("sf_v_" + v) + ((" " + tr("sf_v_" + v + "_d", n=h[6])) if v != "ok" else ""))
        else:
            b = im.parse_smart("\n".join(self._sm["before"]))
            a = im.parse_smart("\n".join(self._sm["after"]))
            if not (self._fixed or self._still or h[6]):
                self._say(tr("sf_w_nothing"))
            elif h[6] == 0:
                self._say(tr("sf_w_ok", n=self._fixed))
            else:
                self._say(tr("sf_w_left", n=h[6]) + " " + tr("sf_w_left_d"))
            if self._sm["before"] and self._sm["after"] and not b["nosmart"]:
                self._say(tr("sf_w_smart", b=b["realloc"], a=a["realloc"], pb=b["pending"], pa=a["pending"]))
        self.win.set_status(tr("vw_done"))

    def _on_close(self, *_):
        if self.job is not None:
            self.h._info(tr("vw_busy"))
            return True
        self.h._sw = None
        return False
