# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Панель прогресса долгих операций: этап, полоска, сколько сделано, сколько прошло и сколько осталось."""
from __future__ import annotations

import time

from gi.repository import GLib, Gtk

from .i18n import tr


def fmt_time(sec: float) -> str:
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class ScanProgress(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["ui-card"])
        top = Gtk.Box(spacing=12)
        self.stage_lbl = Gtk.Label(label="", xalign=0, hexpand=True, css_classes=["heading"])
        self.time_lbl = Gtk.Label(label="", xalign=1, css_classes=["dim-label"])
        top.append(self.stage_lbl)
        top.append(self.time_lbl)
        self.append(top)
        self.bar = Gtk.ProgressBar(css_classes=["pr-meter"])
        self.append(self.bar)
        self.count_lbl = Gtk.Label(label="", xalign=0, css_classes=["dim-label"])
        self.append(self.count_lbl)
        self.set_visible(False)
        self._t0 = 0.0
        self._ph_t0 = 0.0
        self._phase = None
        self._frac = None
        self._timer = 0

    def start(self):
        self._t0 = self._ph_t0 = time.monotonic()
        self._phase, self._frac = None, None
        self.bar.set_fraction(0)
        self.set_visible(True)
        if not self._timer:
            self._timer = GLib.timeout_add(250, self._tick)

    def finish(self):
        self.set_visible(False)
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def update(self, phase: str, step: int, steps: int, text: str, done: int = 0, total: int = 0, counts: str = ""):
        if phase != self._phase:
            self._phase = phase
            self._ph_t0 = time.monotonic()
        self.stage_lbl.set_label(tr("dp_step", i=step, n=steps) + " — " + text)
        self.count_lbl.set_label(counts)
        self._frac = (done / total) if total else None
        if self._frac is not None:
            self.bar.set_fraction(min(1.0, self._frac))
        self._eta = None
        if total and done >= 3:
            el = time.monotonic() - self._ph_t0
            self._eta = el / done * (total - done)

    def _tick(self):
        if not self.get_visible():
            self._timer = 0
            return False
        if self._frac is None:
            self.bar.pulse()
        el = time.monotonic() - self._t0
        txt = tr("dp_elapsed", t=fmt_time(el))
        eta = getattr(self, "_eta", None)
        if eta is not None:
            txt += "  ·  " + tr("dp_eta", t=fmt_time(eta))
        self.time_lbl.set_label(txt)
        return True
