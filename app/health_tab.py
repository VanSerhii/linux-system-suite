# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Стартовая вкладка «Здоровье системы»: быстрая сводка и переходы в нужные вкладки."""
from __future__ import annotations

import os
import shutil
import threading
import time

from gi.repository import Gdk, GLib, Gtk

from core import autostart_logic as al
from core import chartpng, sysinfo
from core import cleaner_logic as cl
from core import disk_health as DH
from core import health_monitors as hm
from core import widget_status as W
from core import health_logic as hl
from core import kernels_logic as kl
from core import uninstall_logic as ul
from core.disk_model import human

from .i18n import get_lang, tr
from .window import Tab

ICON = {"ok": "emblem-ok-symbolic", "info": "dialog-information-symbolic", "warn": "dialog-warning-symbolic",
        "bad": "dialog-error-symbolic"}
CSS = {"ok": "success", "info": "dim-label", "warn": "warning", "bad": "error"}
ORDER = ("disk", "mem", "junk", "kernels", "auto", "reboot", "smart")
FIXABLE = ("disk", "junk")        # то, что «Исправить всё» умеет: безопасная очистка


def collect() -> list:
    """Все быстрые проверки (без root). Вызывается в потоке."""
    items = []
    try:
        du = shutil.disk_usage("/")
        items.append(hl.disk_item(du.total, du.free))
    except OSError:
        pass
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            items.append(hl.mem_item(hl.parse_meminfo(fh.read())))
    except OSError:
        pass
    home = os.path.expanduser("~")
    # Считаем тем же кодом, что и вкладка «Очистка»: показываем ровно то, что она реально уберёт
    # (корзина не входит: её «Исправить всё» не трогает).
    def _sz(sc):
        return sc.size if sc and sc.ok else 0
    cache = _sz(cl.scan_thumbnails(home)) + _sz(cl.scan_app_cache(home))
    trash = 0
    apt = _sz(cl.scan_apt_cache())
    journal = _sz(cl.scan_journal())
    items.append(hl.junk_item(cache, trash, apt, journal))
    try:
        ks = kl.collect_kernels(ul._run(kl.QUERY), os.uname().release)
        old = [k for k in ks if k.removable]
        items.append(hl.kernels_item(len(old), sum(k.size for k in old)))
    except Exception:           # noqa: BLE001
        pass
    try:
        ents = al.list_entries(os.path.expanduser("~/.config/autostart"), al.SYSTEM_DIRS, get_lang(),
                               os.environ.get("XDG_CURRENT_DESKTOP", ""))
        items.append(hl.auto_item(sum(1 for e in ents if e.enabled and not e.service)))
    except Exception:           # noqa: BLE001
        pass
    items.append(hl.reboot_item(os.path.exists("/var/run/reboot-required")))
    items.append(hl.Item("smart", "info", {}, "info", "act_surface"))
    items.sort(key=lambda i: ORDER.index(i.key) if i.key in ORDER else 99)
    return items


HIST = 60                      # столбиков в графиках (шаг 1.5 с, около 90 секунд)
TICK_MS = 1500
GRAPH_H = 30
CHART_H = 40                   # высота графика на экране
RING_PX = 52
LEVEL_RGB = {"ok": (56, 189, 248), "warn": (251, 191, 36), "bad": (248, 113, 113)}
WARN = {"cpu": (70, 90), "ram": (80, 92)}      # пороги цвета: «внимание» и «плохо»


def collect_mounts() -> list:
    """Настоящие диски с занятым местом: [(точка, устройство, ФС, всего, занято)]. Вызывается в потоке."""
    out = []
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
            mounts = hl.parse_mounts(fh.read())
    except OSError:
        return out
    for dev, mp, fs in mounts[:8]:
        try:
            du = shutil.disk_usage(mp)
        except OSError:
            continue
        if du.total:
            out.append((mp, dev, fs, du.total, du.used))
    return out


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


class HealthTab(Tab):
    key = "tab_health"
    icon = "emblem-favorite-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.items = []
        self.mounts = []
        self._busy = False
        self._anims = {}
        self._timer = 0
        self._cpu_prev = hl.parse_cpu_stat(_read("/proc/stat"))
        self._cpu_hist = []
        self._ram_hist = []
        self._drives = []
        self._ring = chartpng.Ring(RING_PX, 7)
        self._sys = None                                   # сведения о системе (собираются один раз в потоке)

    # ---------- построение ----------
    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._host.connect("map", lambda *_: self._start_live())
        self._host.connect("unmap", lambda *_: self._stop_live())
        self._build()
        self.reload()
        return self._host

    def retranslate(self):
        self._rebuild()

    @staticmethod
    def _sec(text):
        return Gtk.Label(label=text, xalign=0, css_classes=["hc-sec"], margin_top=2)

    def _tile(self, title, kind="none"):
        """Плитка: заголовок и крупное значение в одной строке, ниже мини-график (graph), полоса (bar) или ничего."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["hc-tile"], hexpand=True)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=title, xalign=0, hexpand=True, css_classes=["hc-tile-t"]))
        big = Gtk.Label(label="…", xalign=1, css_classes=["hc-big"])
        top.append(big)
        box.append(top)
        bar, bars = None, []
        if kind == "bar":
            bar = Gtk.ProgressBar(css_classes=["hc-prog", "hc-ok"], margin_top=6, margin_bottom=6)
            box.append(bar)
        elif kind == "graph":
            row = Gtk.Box(spacing=6)
            axis = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, homogeneous=True, height_request=CHART_H)
            for text, al_ in (("100%", Gtk.Align.START), ("50%", Gtk.Align.CENTER), ("0", Gtk.Align.END)):
                axis.append(Gtk.Label(label=text, xalign=1, valign=al_, css_classes=["hc-axis"]))
            row.append(axis)
            pic = Gtk.Picture(hexpand=True, height_request=CHART_H, can_shrink=True)
            try:
                pic.set_content_fit(Gtk.ContentFit.FILL)
            except AttributeError:                             # старый GTK
                pic.set_keep_aspect_ratio(False)
            row.append(pic)
            box.append(row)
            bars = [pic]
            foot = Gtk.Box(spacing=6, margin_start=34)
            foot.append(Gtk.Label(label=tr("hl_chart_ago", s=int(HIST * TICK_MS / 1000)), xalign=0, hexpand=True,
                                  css_classes=["hc-axis"]))
            foot.append(Gtk.Label(label=tr("hl_chart_now"), xalign=1, css_classes=["hc-axis"]))
            box.append(foot)
        else:
            box.append(Gtk.Box(height_request=GRAPH_H + 4))
        sub = Gtk.Label(label="", xalign=0, wrap=True, max_width_chars=10, css_classes=["dim-label"])
        box.append(sub)
        return box, big, bar, sub, bars

    def _build(self):
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=8, margin_bottom=8,
                       margin_start=16, margin_end=16)
        # --- главный блок: оценка ---
        hero = Gtk.Box(spacing=20, css_classes=["cl-hero", "hc-hero"])
        sbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, valign=Gtk.Align.CENTER, width_request=120)
        srow = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.score_lbl = Gtk.Label(label="–", css_classes=["hc-score", "hc-ok"])
        srow.append(self.score_lbl)
        srow.append(Gtk.Label(label="/100", valign=Gtk.Align.END, margin_bottom=6, css_classes=["hc-of"]))
        sbox.append(srow)
        self.grade_lbl = Gtk.Label(label="", css_classes=["hc-grade"])
        sbox.append(self.grade_lbl)
        hero.append(sbox)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, valign=Gtk.Align.CENTER)
        trow = Gtk.Box(spacing=10)
        self.h_title = Gtk.Label(label=tr("hl_checking"), xalign=0, css_classes=["title-2"])
        self.spin = Gtk.Spinner(spinning=True)
        trow.append(self.h_title)
        trow.append(self.spin)
        v.append(trow)
        self.h_sub = Gtk.Label(label=tr("hl_sub"), xalign=0, wrap=True, css_classes=["dim-label"])
        v.append(self.h_sub)
        self.score_bar = Gtk.ProgressBar(css_classes=["hc-prog", "hc-big-bar", "hc-ok"])
        v.append(self.score_bar)
        hero.append(v)
        hbtn = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        self.b_fix = Gtk.Button(label=tr("hl_fix"), css_classes=["btn-accent"], visible=False, tooltip_text=tr("hl_fix_tip"))
        self.b_fix.connect("clicked", lambda *_: self._fix_all())
        hbtn.append(self.b_fix)
        self.b_re = Gtk.Button(label=tr("hl_recheck"), css_classes=["btn-std"])
        self.b_re.connect("clicked", lambda *_: self.reload())
        hbtn.append(self.b_re)
        hero.append(hbtn)
        page.append(hero)

        # --- живой монитор ---
        page.append(self._sec(tr("hl_live")))
        grid = Gtk.Grid(column_spacing=10, row_spacing=6, column_homogeneous=True)
        t1, self.cpu_big, _b1, self.cpu_sub, self.cpu_bars = self._tile(tr("hl_tile_cpu"), "graph")
        t2, self.ram_big, _b2, self.ram_sub, self.ram_bars = self._tile(tr("hl_tile_ram"), "graph")
        t4, self.up_big, _b4, self.up_sub, _g4 = self._tile(tr("hl_tile_up"))
        grid.attach(t1, 0, 0, 2, 1)
        grid.attach(t2, 2, 0, 2, 1)
        grid.attach(t4, 4, 0, 1, 1)
        page.append(grid)

        # --- мониторы здоровья ---
        sec_m = self._sec(tr("hm_sec"))
        sec_m.set_tooltip_text(tr("hm_hint"))
        page.append(sec_m)
        self.mon_grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True, row_homogeneous=True)
        self.mon_grid.set_row_spacing(6)
        page.append(self.mon_grid)
        self._mon = {}
        self._fill_monitors(animate=bool(self._sys is not None))

        # --- диски ---
        self.disks_sec = self._sec(tr("hl_sec_disks"))
        self.disks_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)     # список томов есть во вкладке «Место на диске»

        # --- проверки ---
        page.append(self._sec(tr("hl_sec_checks")))
        self.cards = Gtk.Grid(column_spacing=8, row_spacing=4, column_homogeneous=True)
        page.append(self.cards)
        sc.set_child(page)
        self._host.append(sc)
        self._paint_history()

    def _rebuild(self):
        self._cancel_anims()
        c = self._host.get_first_child()
        while c:
            n = c.get_next_sibling()
            self._host.remove(c)
            c = n
        self._build()
        self._show()
        self._tick()

    # ---------- анимации ----------
    def _cancel_anims(self):
        for sid in self._anims.values():
            GLib.source_remove(sid)
        self._anims.clear()

    def _anim(self, key, fn, ms=900):
        """Плавная анимация 0..1 (замедление к концу). Повторный запуск с тем же ключом заменяет прежний."""
        old = self._anims.pop(key, 0)
        if old:
            GLib.source_remove(old)
        t0 = GLib.get_monotonic_time()

        def step():
            t = min(1.0, (GLib.get_monotonic_time() - t0) / (ms * 1000))
            fn(1 - (1 - t) ** 3)
            if t >= 1.0:
                self._anims.pop(key, None)
                return False
            return True
        self._anims[key] = GLib.timeout_add(16, step)

    @staticmethod
    def _set_level(widget, base, lvl):
        widget.set_css_classes(base + ["hc-" + lvl])

    # ---------- живые данные ----------
    def _start_live(self):
        if not self._timer:
            self._tick()
            self._timer = GLib.timeout_add(TICK_MS, self._tick)

    def _stop_live(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _tick(self):
        cur = hl.parse_cpu_stat(_read("/proc/stat"))
        cpu = hl.cpu_percent(self._cpu_prev, cur)
        self._cpu_prev = cur
        mi = hl.parse_meminfo(_read("/proc/meminfo"))
        ram = hl.mem_used_pct(mi)
        self._cpu_hist = (self._cpu_hist + [cpu])[-HIST:]
        self._ram_hist = (self._ram_hist + [ram])[-HIST:]
        self.cpu_big.set_label(f"{cpu:.0f}%")
        avg, peak = sum(self._cpu_hist) / len(self._cpu_hist), max(self._cpu_hist)
        t = sysinfo.cpu_temp()
        self.cpu_sub.set_label(tr("hl_cpu_sub2", n=self._cores_text(), avg=f"{avg:.0f}", peak=f"{peak:.0f}")
                               + (tr("hl_temp_part", t=f"{t:.0f}") if t is not None else ""))
        self.ram_big.set_label(f"{ram:.0f}%")
        used = mi.get("MemTotal", 0) - mi.get("MemAvailable", 0)
        swap_used = mi.get("SwapTotal", 0) - mi.get("SwapFree", 0)
        self.ram_sub.set_label(tr("hl_ram_sub2", used=human(used), total=human(mi.get("MemTotal", 0)),
                                  cache=human(mi.get("Cached", 0) + mi.get("Buffers", 0)),
                                  swap=human(swap_used), swap_total=human(mi.get("SwapTotal", 0))))
        d, h, m = hl.uptime_parts(hl.parse_uptime(_read("/proc/uptime")))
        self.up_big.set_label(tr("hl_up_d", d=d, h=h) if d else (tr("hl_up_h", h=h, m=m) if h else tr("hl_up_m", m=m)))
        secs = hl.parse_uptime(_read("/proc/uptime"))
        since = time.strftime("%d.%m %H:%M", time.localtime(time.time() - secs))
        need = os.path.exists("/var/run/reboot-required")
        self.up_sub.set_label(tr("hl_up_since", when=since) + "  ·  " + tr("hl_up_rb_yes" if need else "hl_up_rb_no"))
        (self.up_sub.add_css_class if need else self.up_sub.remove_css_class)("warning")
        self._paint_history()
        self._update_monitors()
        return True

    def _paint_history(self):
        """Рисует графики: значение 0-100 % по вертикали, время по горизонтали; цвет зависит от текущей нагрузки."""
        for pics, hist, (warn, bad) in ((self.cpu_bars, self._cpu_hist, WARN["cpu"]), (self.ram_bars, self._ram_hist, WARN["ram"])):
            if not pics or not hist:
                continue
            data = chartpng.render(hist, 440, CHART_H * 2, LEVEL_RGB[hl.level(hist[-1], warn, bad)], warn=warn, span=HIST)
            pics[0].set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))

    # ---------- мониторы здоровья ----------
    def _monitors_now(self):
        mi = hl.parse_meminfo(_read("/proc/meminfo"))
        try:
            du = shutil.disk_usage("/")
            root = (du.total, du.free)
        except OSError:
            root = None
        names = W.T.get(get_lang(), W.T["en"])
        info = dict(self._sys or {})
        info["temp"] = sysinfo.cpu_temp()
        return hm.build(info, mi, self._drives, root, tr, human, lambda h: names.get("h_" + h, h))

    def _paint_ring(self, pic, pct, rgb):
        pic.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(self._ring.render(pct, rgb))))

    def _fill_monitors(self, animate=True):
        """Строит карточки-кольца заново (при открытии, перепроверке и смене языка)."""
        for k in list(self._anims):
            if k.startswith("mon:"):
                GLib.source_remove(self._anims.pop(k))
        self._clear(self.mon_grid)
        self._mon = {}
        mons = self._monitors_now()
        if not mons:
            self.mon_grid.attach(Gtk.Label(label=tr("si_loading"), xalign=0, css_classes=["dim-label"]), 0, 0, 1, 1)
            return
        cols = len(mons) if len(mons) <= 4 else (len(mons) + 1) // 2
        for n, m in enumerate(mons):
            card = Gtk.Box(spacing=14, css_classes=["hc-mon"], hexpand=True)
            ov = Gtk.Overlay(valign=Gtk.Align.START)
            pic = Gtk.Picture(width_request=RING_PX, height_request=RING_PX, can_shrink=False)
            ov.set_child(pic)
            val = Gtk.Label(label=m["text"], halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            val.set_css_classes(["hc-mon-val", "hc-" + m["level"]])
            ov.add_overlay(val)
            card.append(ov)
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.START)
            wl = dict(xalign=0, ellipsize=3, max_width_chars=34)
            info.append(Gtk.Label(label=m["cat"], css_classes=["hc-mon-c"], **wl))
            info.append(Gtk.Label(label=m["title"], css_classes=["hc-mon-t"], **wl))
            st = Gtk.Label(label=m["state"], **wl)
            st.set_css_classes(["hc-mon-st", "hc-" + m["level"]])
            info.append(st)
            facts = []
            for k, v in m["facts"]:
                fl = Gtk.Label(label=f"{k}: {v}", css_classes=["hc-mon-s"], **wl)
                info.append(fl)
                facts.append(fl)
            card.append(info)
            bcls = "hm-b-" + m["kind"]
            badge = Gtk.Box(css_classes=["hm-badge", bcls], valign=Gtk.Align.START, halign=Gtk.Align.END)
            badge.append(Gtk.Image(icon_name=self._icon(m["icon"]), pixel_size=22, margin_start=9, margin_end=9, margin_top=9, margin_bottom=9))
            card.append(badge)
            self.mon_grid.attach(card, n % cols, n // cols, 1, 1)
            rgb = hm.color(m["kind"], m["level"])
            self._mon[m["id"]] = (pic, val, st, facts, m)
            if animate:
                self._anim("mon:" + m["id"], lambda e, p=pic, v=m["pct"], c=rgb: self._paint_ring(p, v * e, c), 900 + 80 * n)
            else:
                self._paint_ring(pic, m["pct"], rgb)

    @staticmethod
    def _icon(names):
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for nm in names:
            if theme.has_icon(nm):
                return nm
        return "drive-harddisk-symbolic"

    def _update_monitors(self):
        """Каждую секунду: значения температуры, памяти, диска обновляются без перестройки карточек."""
        if not getattr(self, "_mon", None):
            return
        for m in self._monitors_now():
            cur = self._mon.get(m["id"])
            if not cur or "mon:" + m["id"] in self._anims:
                continue
            pic, val, st, facts, old = cur
            if abs(m["pct"] - old["pct"]) >= 0.5 or m["level"] != old["level"]:
                self._paint_ring(pic, m["pct"], hm.color(m["kind"], m["level"]))
            val.set_label(m["text"])
            val.set_css_classes(["hc-mon-val", "hc-" + m["level"]])
            st.set_label(m["state"])
            st.set_css_classes(["hc-mon-st", "hc-" + m["level"]])
            for fl, (k, v) in zip(facts, m["facts"]):
                fl.set_label(f"{k}: {v}")
            self._mon[m["id"]] = (pic, val, st, facts, m)

    # ---------- проверки ----------
    def _cores_text(self):
        """«2 ядра, 4 потока»: точное описание процессора (физические ядра и потоки)."""
        si = self._sys or {}
        threads = si.get("threads") or os.cpu_count() or 1
        return sysinfo.cores_text(si.get("cores") or threads, threads, tr)

    def reload(self):
        if self._busy:
            return
        self._busy = True
        self.b_re.set_sensitive(False)
        self.spin.set_spinning(True)
        self.h_title.set_label(tr("hl_checking"))

        def work():
            items = collect()
            mounts = collect_mounts()
            if self._sys is None:
                try:
                    self._sys = sysinfo.collect()
                except Exception:           # noqa: BLE001
                    self._sys = {}
            try:
                self._drives = DH.drives(DH.managed_objects())
            except Exception:           # noqa: BLE001
                self._drives = []
            GLib.idle_add(self._loaded, items, mounts)
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, items, mounts):
        self._busy = False
        self.items = items
        self.mounts = mounts
        self._fill_monitors()
        self._show()
        self.win.set_status(self.status())
        return False

    def _fix_all(self):
        cleaner = self.win.tab("tab_clean")
        if cleaner is not None:
            cleaner.fix_all()

    def _open(self, target):
        if target == "act_surface":                  # окно проверки диска открывается сразу
            from .winhost import get_host
            get_host(self.win).open_surface()
        else:
            self.win.goto(target)

    def status(self):
        return self.h_title.get_label() if self.items else ""

    @staticmethod
    def _clear(box):
        c = box.get_first_child()
        while c:
            n = c.get_next_sibling()
            box.remove(c)
            c = n

    def _show(self):
        self.b_re.set_sensitive(True)
        self.b_fix.set_visible(any(i.key in FIXABLE and i.status != "ok" for i in self.items))
        self.spin.set_spinning(False)
        self._clear(self.cards)
        self._clear(self.disks_box)
        if not self.items:
            return
        n = hl.problems(self.items)
        worst = hl.overall(self.items)
        sc = hl.score(self.items)
        self.h_title.set_label(tr("hl_all_ok") if n == 0 else tr("hl_n_problems", n=n))
        lvl = "bad" if (worst == "bad" or sc < 50) else worst
        self._set_level(self.score_lbl, ["hc-score"], lvl)
        self.grade_lbl.set_label(tr("hl_g_" + hl.grade(sc)))
        self._set_level(self.grade_lbl, ["hc-grade"], lvl)
        self._set_level(self.score_bar, ["hc-prog", "hc-big-bar"], lvl)
        self.score_bar.set_fraction(0)
        self._anim("score", lambda e, s=sc: (self.score_lbl.set_label(str(round(s * e))),
                                              self.score_bar.set_fraction(s / 100 * e)), 1200)
        for i, (mp, dev, fs, total, used) in enumerate(self.mounts[:3]):
            self.disks_box.append(self._mount_row(mp, dev, fs, total, used, i))
        self.disks_sec.set_visible(bool(self.mounts))
        for i, it in enumerate(self.items):
            self.cards.attach(self._card(it, i), i % 2, i // 2, 1, 1)

    def _fade_in(self, widget, delay_ms, key):
        widget.set_opacity(0)

        def go():
            self._anim(key, lambda e: widget.set_opacity(e), 450)
            return False
        GLib.timeout_add(delay_ms, go)

    def _mount_row(self, mp, dev, fs, total, used, i):
        row = Gtk.Box(spacing=14, css_classes=["hc-tile"])
        row.append(Gtk.Image(icon_name="drive-harddisk-symbolic", pixel_size=22, valign=Gtk.Align.CENTER))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, width_request=230, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=mp, xalign=0, ellipsize=3, css_classes=["heading"]))
        v.append(Gtk.Label(label=f"{dev} · {fs}", xalign=0, ellipsize=3, css_classes=["dim-label"]))
        row.append(v)
        pct = used * 100 / total
        c_lvl = "hc-" + hl.level(pct, 80, 92)
        bar = Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER, css_classes=["hc-prog", c_lvl])
        row.append(bar)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER, width_request=170)
        right.append(Gtk.Label(label=f"{pct:.0f}%", xalign=1, css_classes=["hc-gval"]))
        right.append(Gtk.Label(label=tr("hl_disk_sub", free=human(total - used), total=human(total)), xalign=1,
                               css_classes=["dim-label"]))
        row.append(right)
        self._anim(f"m{i}", lambda e, b=bar, f=pct / 100: b.set_fraction(f * e), 900)
        return row

    def _card(self, it, i=0):
        st = it.status
        c_card = "hc-card-" + st
        c_pill = "hc-pill-" + st
        card = Gtk.Box(spacing=14, css_classes=["hc-card", c_card])
        card.append(Gtk.Image(icon_name=ICON[st], pixel_size=24, css_classes=[CSS[st]], valign=Gtk.Align.CENTER))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True, valign=Gtk.Align.CENTER)
        top = Gtk.Box(spacing=10)
        top.append(Gtk.Label(label=tr("hl_t_" + it.key), xalign=0, css_classes=["heading"]))
        top.append(Gtk.Label(label=tr("hl_pill_" + st), css_classes=["hc-pill", c_pill], valign=Gtk.Align.CENTER))
        v.append(top)
        v.append(Gtk.Label(label=tr(f"hl_{it.key}_{it.variant}", **it.args), xalign=0, wrap=True, max_width_chars=10, css_classes=["dim-label"]))
        card.append(v)
        if it.target:
            b = Gtk.Button(label=tr("hl_open"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda *_b, t=it.target: self._open(t))
            card.append(b)
        self._fade_in(card, 120 + i * 70, f"card{i}")
        return card
