# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Очистка системы»: карточки категорий, проверка «сколько можно освободить»,
подтверждение с перечнем перед любым удалением."""
from __future__ import annotations

import os
import threading

from gi.repository import Adw, GLib, Gtk

from core import cleaner_logic as cl
from core.disk_model import human

from .i18n import tr
from .runner import DONE
from .widgets import fade_in, pic
from .window import Tab

UNIT = {"cl_autoremove": "cl_u_pkgs", "cl_aptcache": "cl_u_files", "cl_thumbs": "cl_u_files", "cl_appcache": "cl_u_files",
        "cl_trash": "cl_u_files", "cl_snap": "cl_u_vers", "cl_journal": ""}


class CleanerTab(Tab):
    key = "tab_clean"
    icon = "edit-clear-all-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.home = os.path.expanduser("~")
        self.cats = cl.categories()
        self.scans = {}                 # key -> Scan
        self._cards = {}                # key -> dict виджетов
        self._scanning = False
        self._running = False
        self._gen = 0
        self._fix_pending = False       # «Исправить всё» с экрана здоровья ждёт конца проверки

    # ---------- построение ----------
    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        GLib.idle_add(self._first_scan)
        return self._host

    def _first_scan(self):
        self.scan_all()
        return False

    def retranslate(self):
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()
        self._refresh_cards()

    def status(self):
        return ""

    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=20, margin_bottom=20,
                       margin_start=28, margin_end=28)
        hero = Gtk.Box(spacing=18, css_classes=["cl-hero", "cl-hero-c"])
        hp = pic("pic_clean", 120, 84)
        fade_in(hp, 60)
        hero.append(hp)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        left.append(Gtk.Label(label=tr("cl_title"), xalign=0, css_classes=["title-2"]))
        left.append(Gtk.Label(label=tr("cl_sub"), xalign=0, wrap=True, max_width_chars=70, css_classes=["dim-label"]))
        hero.append(left)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=tr("cl_total_label"), xalign=1, css_classes=["dim-label"]))
        self.total_lbl = Gtk.Label(label="…", xalign=1, css_classes=["cl-size"])
        mid.append(self.total_lbl)
        hero.append(mid)
        btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        self.btn_all = Gtk.Button(label=tr("cl_all"), css_classes=["btn-accent"])
        self.btn_all.connect("clicked", lambda *_: self._ask_clean([c.key for c in self.cats]))
        self.btn_rescan = Gtk.Button(label=tr("cl_rescan"), css_classes=["btn-std"])
        self.btn_rescan.connect("clicked", lambda *_: self.scan_all())
        btns.append(self.btn_all)
        btns.append(self.btn_rescan)
        hero.append(btns)
        page.append(hero)

        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._cards = {}
        for c in self.cats:
            lst.append(self._card(c))
        page.append(lst)
        page.append(Gtk.Label(label=tr("cl_note"), xalign=0, wrap=True, max_width_chars=100,
                              css_classes=["dim-label"]))
        page.append(Gtk.Label(label=tr("cl_trash_hint"), xalign=0, wrap=True, max_width_chars=100,
                              css_classes=["dim-label"]))
        self._host.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=page))

    def _card(self, c) -> Gtk.Widget:
        box = Gtk.Box(spacing=16, css_classes=["cl-card"])
        icon = Gtk.Image(icon_name=c.icon, pixel_size=26, css_classes=["cl-icon"])
        box.append(icon)
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=tr(c.key), xalign=0, css_classes=["heading"]))
        mid.append(Gtk.Label(label=tr(c.key + "_d"), xalign=0, wrap=True, max_width_chars=80,
                             css_classes=["dim-label"]))
        badges = Gtk.Box(spacing=8, margin_top=3)
        badges.append(Gtk.Label(label=tr("cl_irrev") if c.irreversible else tr("cl_safe"),
                                css_classes=["cl-badge-warn" if c.irreversible else "cl-badge-safe"]))
        if c.root:
            badges.append(Gtk.Label(label=tr("cl_pw"), css_classes=["cl-badge-pw"]))
        mid.append(badges)
        box.append(mid)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER,
                        halign=Gtk.Align.END, width_request=170)
        size = Gtk.Label(label="…", xalign=1, css_classes=["cl-size"])
        detail = Gtk.Label(label="", xalign=1, css_classes=["dim-label"], wrap=True, max_width_chars=22)
        right.append(size)
        right.append(detail)
        box.append(right)
        btn = Gtk.Button(label=tr("cl_btn"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER, width_request=120)
        btn.connect("clicked", lambda *_b, k=c.key: self._ask_clean([k]))
        box.append(btn)
        self._cards[c.key] = {"size": size, "detail": detail, "btn": btn}
        return box

    # ---------- проверка ----------
    def scan_all(self):
        if self._scanning or self._running:
            return
        self._scanning = True
        self._gen += 1
        gen = self._gen
        self.scans = {}
        for w in self._cards.values():
            w["size"].set_label("…")
            w["detail"].set_label(tr("cl_scanning"))
            w["btn"].set_sensitive(False)
        self.total_lbl.set_label("…")
        self.btn_all.set_sensitive(False)
        self.btn_rescan.set_sensitive(False)
        self.win.set_status(tr("cl_scanning"))

        def work():
            for c in self.cats:
                try:
                    sc = c.scan(self.home)
                except Exception as e:                       # noqa: BLE001
                    sc = cl.Scan(ok=False, error=str(e))
                GLib.idle_add(self._scan_one, gen, c.key, sc)
            GLib.idle_add(self._scan_done, gen)
        threading.Thread(target=work, daemon=True).start()

    def _scan_one(self, gen, key, sc):
        if gen == self._gen:
            self.scans[key] = sc
            self._refresh_card(key)
        return False

    def _scan_done(self, gen):
        if gen != self._gen:
            return False
        self._scanning = False
        self._refresh_cards()
        self.win.set_status(tr("cl_checked"))
        if self._fix_pending:
            self._fix_pending = False
            self._offer_fix()
        return False

    def fix_all(self):
        """«Исправить всё» с экрана здоровья: проверить всё и предложить очистить безопасное. Спрашивает подтверждение."""
        self.win.goto(self.key)
        if self._running:
            return
        self._fix_pending = True
        if not self._scanning:
            self.scan_all()

    def _offer_fix(self):
        """Безопасные категории (без необратимых: Корзина) - с перечнем и подтверждением как при обычной очистке."""
        keys = [c.key for c in self.cats if not c.irreversible]
        has = any(k in self.scans and self.scans[k].ok and not self.scans[k].empty for k in keys)
        if not has:
            return self._info(tr("fix_none"))
        trash = any(c.irreversible and c.key in self.scans and self.scans[c.key].ok and not self.scans[c.key].empty
                    for c in self.cats)
        self._ask_clean(keys, tr("fix_trash_note") if trash else "")

    # ---------- отображение результата ----------
    def _refresh_cards(self):
        for key in self._cards:
            self._refresh_card(key)
        known = {k: s for k, s in self.scans.items()}
        total = cl.total_size(known)
        if self._scanning:
            self.total_lbl.set_label("…")
        else:
            self.total_lbl.set_label(human(total) if total else tr("cl_clean"))
        has = any(s.ok and not s.empty for s in known.values())
        busy = self._scanning or self._running
        self.btn_all.set_sensitive(has and not busy)
        self.btn_rescan.set_sensitive(not busy)

    def _refresh_card(self, key):
        w = self._cards.get(key)
        if w is None:
            return
        sc = self.scans.get(key)
        if sc is None:
            return
        if not sc.ok:
            w["size"].set_label("—")
            w["detail"].set_label(tr("cl_unavail"))
            w["btn"].set_sensitive(False)
            return
        if sc.empty:
            w["size"].set_label("✓")
            w["detail"].set_label(tr("cl_nothing"))
            w["btn"].set_sensitive(False)
            return
        unit = UNIT.get(key, "")
        pre = tr("cl_up_to") + " " if sc.extra.get("estimate") else ""
        w["size"].set_label(pre + human(sc.size) if sc.size else "—")
        w["detail"].set_label(tr(unit, n=sc.count) if unit else "")
        w["btn"].set_sensitive(not (self._scanning or self._running))

    # ---------- очистка ----------
    def _ask_clean(self, keys, extra_note=""):
        if self._running or self._scanning:
            return
        todo = [c for c in self.cats if c.key in keys and c.key in self.scans
                and self.scans[c.key].ok and not self.scans[c.key].empty]
        if not todo:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, width_request=520)
        any_root = any(c.root for c in todo)
        any_irrev = any(c.irreversible for c in todo)
        total = 0
        for c in todo:
            sc = self.scans[c.key]
            total += sc.size
            unit = UNIT.get(c.key, "")
            head = tr(c.key) + (f" — {tr(unit, n=sc.count)}" if unit else "")
            if sc.size:
                head += f" • {human(sc.size)}"
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.append(Gtk.Label(label=head, xalign=0, wrap=True, max_width_chars=70, css_classes=["heading"]))
            if sc.items:
                shown = sc.items[:8]
                text = ", ".join(shown) + (f" {tr('cl_more', n=len(sc.items) - len(shown))}"
                                           if len(sc.items) > len(shown) else "")
                col.append(Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=70,
                                     css_classes=["dim-label"]))
            box.append(col)
        notes = []
        if any_irrev:
            notes.append(tr("cl_confirm_irrev"))
        if any_root:
            notes.append(tr("cl_confirm_pw"))
        if extra_note:
            notes.append(extra_note)
        if notes:
            box.append(Gtk.Label(label="\n".join(notes), xalign=0, wrap=True, max_width_chars=70))
        body = tr("cl_confirm_body", s=human(total))
        d = Adw.MessageDialog.new(self.win, tr("cl_confirm_title"), body)
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("cl_btn"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE if any_irrev
                                  else Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._run(todo))
        d.present()

    def _run(self, todo):
        jobs = []
        for c in todo:
            try:
                jobs.append((c, c.command(self.home, self.scans[c.key])))
            except ValueError as e:
                return self._info(str(e))
        # все команды с правами администратора - одним запуском: пароль спросят один раз
        groups = {}
        for c, script in jobs:
            groups.setdefault(c.root, []).append((c, script))
        self._running = True
        self._left = len(groups)
        self._failed = False
        self._freed = sum(self.scans[c.key].size for c, _ in jobs)
        self._refresh_cards()
        for root, items in groups.items():
            title = tr(items[0][0].key) if len(items) == 1 else tr("cl_all")
            self.win.run_job(title, self.combine([sc for _c, sc in items]), root=root, on_done=self._job_done)

    @staticmethod
    def combine(scripts) -> str:
        """Несколько очисток подряд: ошибка одной не мешает остальным, итоговый код - 1, если что-то не удалось."""
        if len(scripts) == 1:
            return scripts[0]
        return "rc=0; " + "; ".join(f"( {s} ) || rc=1" for s in scripts) + "; exit $rc"

    def _job_done(self, job):
        self._left -= 1
        if job.state != DONE:
            self._failed = True
        if self._left > 0:
            return
        self._running = False
        self.win.set_status(tr("cl_failed") if self._failed else tr("cl_done", s=human(self._freed)))
        self.scan_all()

    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()
