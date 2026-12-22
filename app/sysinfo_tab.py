# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «О системе»: подробные сведения о компьютере по разделам, с иконками и плавным появлением."""
from __future__ import annotations

import threading

from gi.repository import Gdk, GLib, Gtk

from core import disk_health as DH
from core import sysinfo
from core.disk_model import human
from core import widget_status as W

from .clip import copy_text
from .i18n import get_lang, tr
from .window import Tab

ORDER = ("pc", "cpu", "mem", "gpu", "disks", "net", "sys", "power")


def _icon_name(candidates) -> str:
    """Первая из подходящих иконок, которая есть в теме (в разных версиях темы имена отличаются)."""
    try:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        for n in candidates:
            if theme.has_icon(n):
                return n
    except Exception:           # noqa: BLE001
        pass
    return candidates[-1]


def display_lines() -> list:
    """Экраны: разрешение, частота, масштаб."""
    out = []
    try:
        mons = Gdk.Display.get_default().get_monitors()
        for i in range(mons.get_n_items()):
            m = mons.get_item(i)
            g, sc = m.get_geometry(), m.get_scale_factor()
            txt = f"{g.width * sc}×{g.height * sc}"
            if m.get_refresh_rate():
                txt += f"  ·  {m.get_refresh_rate() / 1000:.0f} Hz"
            if sc > 1:
                txt += f"  ·  ×{sc}"
            out.append(txt)
    except Exception:           # noqa: BLE001
        pass
    return out


class SysInfoTab(Tab):
    key = "tab_sysinfo"
    icon = "computer-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self._info = None
        self._drives = []
        self._screens = []
        self._busy = False
        self._timers = []

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._host.connect("map", lambda *_: self._first_show())
        self._build_shell()
        return self._host

    def retranslate(self):
        self._clear(self._host)
        self._build_shell()
        self._render()

    # ---------- каркас ----------
    def _build_shell(self):
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=10,
                             margin_start=16, margin_end=16)
        sc.set_child(self._page)
        self._host.append(sc)
        self._loading = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=40)
        self._loading.append(Gtk.Spinner(spinning=True))
        self._loading.append(Gtk.Label(label=tr("si_loading"), css_classes=["dim-label"]))
        self._page.append(self._loading)

    @staticmethod
    def _clear(box):
        c = box.get_first_child()
        while c:
            n = c.get_next_sibling()
            box.remove(c)
            c = n

    def _first_show(self):
        if self._info is None:
            self.reload()

    def reload(self):
        if self._busy:
            return
        self._busy = True
        self._screens = display_lines()

        def work():
            info, drives = {}, []
            try:
                info = sysinfo.collect()
            except Exception:           # noqa: BLE001
                pass
            try:
                drives = DH.drives(DH.managed_objects())
            except Exception:           # noqa: BLE001
                pass
            GLib.idle_add(self._loaded, info, drives)
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, info, drives):
        self._busy = False
        self._info, self._drives = info, drives
        self._render()
        return False

    # ---------- содержимое ----------
    def _secs(self):
        lang = get_lang()
        names = W.T.get(lang, W.T["en"])
        secs = sysinfo.sections(self._info, tr, human, self._drives, self._screens, lambda h: names.get("h_" + h, h))
        secs.sort(key=lambda s: ORDER.index(s["id"]) if s["id"] in ORDER else 99)
        return secs

    def _render(self):
        self._timers = []                                 # счётчик для очереди появления карточек
        self._clear(self._page)
        if not self._info:
            self._page.append(Gtk.Label(label=tr("si_loading"), css_classes=["dim-label"], margin_top=40))
            return
        info = self._info
        secs = self._secs()
        basic = dict(sysinfo.rows(info, tr, human))

        # --- шапка ---
        hero = Gtk.Box(spacing=16, css_classes=["sx-hero"])
        badge = Gtk.Box(css_classes=["sx-badge", "sx-c-pc"], valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        badge.append(Gtk.Image(icon_name=_icon_name(sysinfo.ICONS["pc"]), pixel_size=34))
        hero.append(badge)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        col.append(Gtk.Label(label=basic.get("os") or "Linux", xalign=0, css_classes=["si-hero"]))
        sub = "  ·  ".join(x for x in (basic.get("model"), basic.get("host")) if x)
        if sub:
            col.append(Gtk.Label(label=sub, xalign=0, wrap=True, selectable=True, css_classes=["si-sub"]))
        hero.append(col)
        btns = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        b_copy = Gtk.Button(label=tr("sx_copy"), css_classes=["btn-accent"])
        b_copy.connect("clicked", lambda *_: self._copy(secs))
        b_re = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("sx_reload"), css_classes=["flat"])
        b_re.connect("clicked", lambda *_: self.reload())
        btns.append(b_re)
        btns.append(b_copy)
        hero.append(btns)
        self._page.append(hero)

        # --- крупные показатели ---
        chips = Gtk.Box(spacing=10, homogeneous=True)
        total = sum(int(d.get("size") or 0) for d in self._drives)
        threads = info.get("threads") or 0
        items = [(f"{info.get('cores') or threads} / {threads}" if threads else "", tr("si_cores")),
                 (human(int(info["ram"])) if info.get("ram") else "", tr("si_ram")),
                 (human(total) if total else "", tr("sx_t_disks")),
                 (sysinfo._fmt_dur(int(info["uptime"]), tr) if info.get("uptime") else "", tr("sx_uptime"))]
        for val, cap in items:
            if not val:
                continue
            chip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["sx-chip"])
            chip.append(Gtk.Label(label=val, css_classes=["sx-chip-big"], wrap=True, justify=Gtk.Justification.CENTER))
            chip.append(Gtk.Label(label=cap, css_classes=["sx-chip-cap"]))
            chips.append(chip)
            self._fade(chip, 60 + 70 * len(self._timers))
        self._page.append(chips)

        # --- разделы ---
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        for n, s in enumerate(secs):
            grid.attach(self._section_card(s), n % 3, n // 3, 1, 1)
        self._page.append(grid)

    def _section_card(self, s):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["sx-card"], valign=Gtk.Align.START)
        head = Gtk.Box(spacing=10)
        cls = "sx-c-" + str(s["id"])
        bd = Gtk.Box(css_classes=["sx-badge-sm", cls], valign=Gtk.Align.CENTER)
        bd.append(Gtk.Image(icon_name=_icon_name(s["icon"]), pixel_size=18))
        head.append(bd)
        head.append(Gtk.Label(label=s["title"], xalign=0, css_classes=["sx-title"]))
        card.append(head)
        grid = Gtk.Grid(column_spacing=14, row_spacing=3)
        for r, (k, v) in enumerate(s["rows"]):
            grid.attach(Gtk.Label(label=k, xalign=0, yalign=0, wrap=True, max_width_chars=12, width_chars=10,
                                  css_classes=["sx-key"]), 0, r, 1, 1)
            grid.attach(Gtk.Label(label=v, xalign=0, yalign=0, wrap=True, max_width_chars=30, hexpand=True,
                                  selectable=True, css_classes=["sx-val"]), 1, r, 1, 1)
        card.append(grid)
        self._fade(card, 120 + 90 * len(self._timers))
        return card

    def _fade(self, widget, delay_ms):
        """Плавное появление: прозрачность 0 → 1 после небольшой задержки (карточки идут по очереди)."""
        widget.set_opacity(0.0)

        def start():
            t0 = GLib.get_monotonic_time()

            def step():
                t = min(1.0, (GLib.get_monotonic_time() - t0) / 420000)
                widget.set_opacity(1 - (1 - t) ** 3)
                return t < 1.0
            GLib.timeout_add(16, step)
            return False
        self._timers.append(GLib.timeout_add(delay_ms, start))

    def _copy(self, secs):
        try:
            copy_text(sysinfo.report_text(secs))
            self.win.set_status(tr("sx_copied"))
        except Exception:           # noqa: BLE001
            pass

    def status(self):
        return ""
