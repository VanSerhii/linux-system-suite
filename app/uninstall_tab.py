# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «Деинсталлятор»: список программ (APT/Snap/Flatpak), выбор нескольких, проверка зависимостей,
подтверждение, поиск остатков после удаления."""
from __future__ import annotations

import os
import shutil
import threading

from gi.repository import Adw, GLib, Gtk

from core import uninstall_logic as ul
from core.cleaner_logic import dir_stats
from core.disk_model import human

from .i18n import get_lang, tr
from .widgets import pic
from .runner import DONE
from .window import Tab

MAX_ROWS = 300
KINDS = [None, {"apt"}, {"snap"}, {"flatpak"}, {"portable"}]
BADGE = {"apt": "APT", "snap": "SNAP", "flatpak": "FLATPAK", "portable": "PORTABLE"}


class UninstallTab(Tab):
    key = "tab_uninst"
    icon = "user-trash-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self.apps = []
        self.selected = {}          # key -> App
        self._loaded = False
        self._loading = False
        self._busy = False
        self._query = ""
        self._sort = "name"
        self._kinds = None
        self._system = False
        self._shown = 0

    # ---------- построение ----------
    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._build_content()
        GLib.idle_add(self._first_load)
        return self._host

    def _first_load(self):
        self.reload()
        return False

    def retranslate(self):
        child = self._host.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._host.remove(child)
            child = nxt
        self._build_content()
        if self._loaded:
            self._render()

    def status(self):
        return tr("un_shown", n=self._shown) if self._loaded else ""

    def _build_content(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=16, margin_bottom=12,
                       margin_start=24, margin_end=24, vexpand=True)
        # сводка
        hero = Gtk.Box(spacing=24, css_classes=["cl-hero", "cl-hero-c"])
        hero.append(pic("pic_apps", 120, 84))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True, valign=Gtk.Align.CENTER)
        self.disk_lbl = Gtk.Label(xalign=0, css_classes=["heading"])
        self.disk_bar = Gtk.ProgressBar(css_classes=["seg-bar"])
        left.append(self.disk_lbl)
        left.append(self.disk_bar)
        hero.append(left)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        self.stat1 = Gtk.Label(xalign=1, css_classes=["val-cyan"])
        self.stat2 = Gtk.Label(xalign=1, css_classes=["dim-label"])
        right.append(self.stat1)
        right.append(self.stat2)
        hero.append(right)
        page.append(hero)
        self._update_disk()
        # панель поиска
        bar = Gtk.Box(spacing=10)
        self.search = Gtk.SearchEntry(placeholder_text=tr("un_search"), hexpand=True)
        self.search.connect("search-changed", self._on_query)
        bar.append(self.search)
        self.sort_dd = Gtk.DropDown.new_from_strings([tr("un_sort_name"), tr("un_sort_size")])
        self.sort_dd.set_selected(0 if self._sort == "name" else 1)
        self.sort_dd.connect("notify::selected", self._on_sort)
        bar.append(self.sort_dd)
        self.kind_dd = Gtk.DropDown.new_from_strings([tr("un_f_all"), "APT (.deb)", "Snap", "Flatpak", tr("un_f_portable")])
        self.kind_dd.connect("notify::selected", self._on_kind)
        bar.append(self.kind_dd)
        self.sys_chk = Gtk.CheckButton(label=tr("un_system"), active=self._system)
        self.sys_chk.connect("toggled", self._on_system)
        bar.append(self.sys_chk)
        btn = Gtk.Button(label=tr("un_refresh"), css_classes=["btn-std"])
        btn.connect("clicked", lambda *_: self.reload())
        bar.append(btn)
        page.append(bar)
        # список
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ui-list"])
        self.more_lbl = Gtk.Label(xalign=0, css_classes=["dim-label"], visible=False)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        inner.append(self.listbox)
        inner.append(self.more_lbl)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=inner)
        page.append(self.scroll)
        # панель действий выбранного
        self.actions = Gtk.Box(spacing=10, css_classes=["ui-actions"], visible=False)
        self.sel_lbl = Gtk.Label(xalign=0, hexpand=True, css_classes=["heading"])
        self.actions.append(self.sel_lbl)
        clear = Gtk.Button(label=tr("un_clear"), css_classes=["btn-std"])
        clear.connect("clicked", lambda *_: self._clear_sel())
        purge = Gtk.Button(label=tr("un_purge"), css_classes=["btn-std"], tooltip_text=tr("un_purge_tip"))
        purge.connect("clicked", lambda *_: self._ask(True))
        rem = Gtk.Button(label=tr("un_remove"), css_classes=["btn-danger"], tooltip_text=tr("un_remove_tip"))
        rem.connect("clicked", lambda *_: self._ask(False))
        for w in (clear, purge, rem):
            self.actions.append(w)
        page.append(self.actions)
        self._host.append(page)

    def _update_disk(self):
        try:
            t, u, f = shutil.disk_usage("/")
        except OSError:
            return
        self.disk_lbl.set_label(tr("un_disk", u=human(u), t=human(t), p=round(u * 100 / t), f=human(f)))
        self.disk_bar.set_fraction(u / t)

    # ---------- загрузка ----------
    def reload(self, after=None):
        if self._loading:
            return
        self._loading = True
        self.win.set_status(tr("un_loading"))
        self.stat1.set_label(tr("un_loading"))
        self.stat2.set_label("")

        def work():
            try:
                apps = ul.collect_all(get_lang())
            except Exception:                                # noqa: BLE001
                apps = []
            GLib.idle_add(self._loaded_cb, apps, after)
        threading.Thread(target=work, daemon=True).start()

    def _loaded_cb(self, apps, after):
        self._loading = False
        self.apps = apps
        self._loaded = True
        have = {a.key for a in apps}
        self.selected = {k: v for k, v in self.selected.items() if k in have}
        self._update_disk()
        self._render()
        if after:
            after(have)
        return False

    # ---------- список ----------
    def _on_query(self, entry):
        self._query = entry.get_text()
        self._render()

    def _on_sort(self, dd, _p):
        self._sort = "name" if dd.get_selected() == 0 else "size"
        self._render()

    def _on_kind(self, dd, _p):
        self._kinds = KINDS[dd.get_selected()]
        self._render()

    def _on_system(self, chk):
        self._system = chk.get_active()
        self._render()

    def _render(self):
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt
        n_prog, n_all, size = ul.summary(self.apps)
        self.stat1.set_label(tr("un_stats", n=n_prog, t=n_all))
        self.stat2.set_label(tr("un_stats2", s=human(size)))
        rows = ul.sort_apps(ul.filter_apps(self.apps, self._query, self._kinds, self._system), self._sort)
        self._shown = len(rows)
        for a in rows[:MAX_ROWS]:
            self.listbox.append(self._row(a))
        if not rows:
            self.listbox.append(Gtk.Label(label=tr("un_empty"), css_classes=["empty-state"]))
        self.more_lbl.set_visible(len(rows) > MAX_ROWS)
        self.more_lbl.set_label(tr("un_more", n=MAX_ROWS))
        self._update_actions()
        if self.win.stack.get_visible_child_name() == self.key:
            self.win.set_status(self.status())

    def _icon(self, a) -> Gtk.Image:
        theme = Gtk.IconTheme.get_for_display(self.win.get_display())
        name = a.icon if a.icon and theme.has_icon(a.icon) else "application-x-executable-symbolic"
        return Gtk.Image(icon_name=name, pixel_size=36)

    def _row(self, a) -> Gtk.Widget:
        box = Gtk.Box(spacing=14, css_classes=["ui-card"])
        chk = Gtk.CheckButton(active=a.key in self.selected, sensitive=not a.protected and not self._busy)
        chk.connect("toggled", self._on_toggle, a)
        box.append(chk)
        box.append(self._icon(a))
        mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        mid.append(Gtk.Label(label=a.name, xalign=0, ellipsize=3, css_classes=["heading"]))
        sub = (a.ident.replace(os.path.expanduser("~"), "~", 1) if a.kind == "portable" else a.ident) \
            + (f" • {a.version}" if a.version else "")
        mid.append(Gtk.Label(label=sub, xalign=0, ellipsize=3, css_classes=["dim-label"]))
        box.append(mid)
        if a.protected:
            box.append(Gtk.Label(label="🔒 " + tr("un_locked"), css_classes=["cl-badge-pw"], valign=Gtk.Align.CENTER))
        box.append(Gtk.Label(label=BADGE[a.kind], css_classes=[f"ui-badge-{a.kind}"], valign=Gtk.Align.CENTER))
        box.append(Gtk.Label(label=human(a.size) if a.size else "—", xalign=1, width_chars=9,
                             css_classes=["cl-size-s"], valign=Gtk.Align.CENTER))
        return box

    def _on_toggle(self, chk, a):
        if chk.get_active():
            self.selected[a.key] = a
        else:
            self.selected.pop(a.key, None)
        self._update_actions()

    def _clear_sel(self):
        self.selected = {}
        self._render()

    def _update_actions(self):
        n = len(self.selected)
        self.actions.set_visible(n > 0)
        if n:
            self.sel_lbl.set_label(tr("un_selected", n=n, s=human(sum(a.size for a in self.selected.values()))))

    # ---------- удаление ----------
    def _info(self, text):
        d = Adw.MessageDialog.new(self.win, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _ask(self, purge: bool):
        if self._busy or not self.selected:
            return
        apps = list(self.selected.values())
        apt = [a.ident for a in apps if a.kind == "apt"]
        self.win.set_status(tr("un_checking"))

        def work():
            extra, blocked, ok = [], [], True
            if apt:
                try:
                    out = ul._run(ul.simulate_command(apt, purge))
                    names = ul.parse_remv(out)
                    if not names:
                        ok = False
                    extra = [n for n in names if n not in apt]
                    blocked = ul.blocked_names(names)
                except ValueError:
                    ok = False
            GLib.idle_add(self._confirm, apps, purge, extra, blocked, ok)
        threading.Thread(target=work, daemon=True).start()

    def _confirm(self, apps, purge, extra, blocked, ok):
        self.win.set_status(self.status())
        if blocked:
            self._info(tr("un_blocked", l=", ".join(blocked)))
            return False
        if not ok:
            self._info(tr("un_sim_fail"))
            return False
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=480)
        lst = "\n".join(f"• {a.name} ({human(a.size) if a.size else '—'})" for a in apps[:12])
        if len(apps) > 12:
            lst += "\n" + tr("cl_more", n=len(apps) - 12)
        box.append(Gtk.Label(label=lst, xalign=0, wrap=True, max_width_chars=60))
        if extra:
            shown = ", ".join(extra[:15]) + (" " + tr("cl_more", n=len(extra) - 15) if len(extra) > 15 else "")
            box.append(Gtk.Label(label=tr("un_extra", l=shown), xalign=0, wrap=True, max_width_chars=60,
                                 css_classes=["cl-badge-pw"]))
        if any(a.kind != "portable" for a in apps):
            box.append(Gtk.Label(label=tr("un_mode_purge") if purge else tr("un_mode_remove"), xalign=0, wrap=True,
                                 max_width_chars=60, css_classes=["dim-label"]))
        port = [a for a in apps if a.kind == "portable"]
        if port:
            paths = "\n".join("• " + t.replace(os.path.expanduser("~"), "~", 1) for a in port for t in a.targets)
            box.append(Gtk.Label(label=tr("un_portable_note", l=paths), xalign=0, wrap=True, max_width_chars=60))
        if any(a.kind in ("apt", "snap") for a in apps):
            box.append(Gtk.Label(label=tr("cl_confirm_pw"), xalign=0))
        d = Adw.MessageDialog.new(self.win, tr("un_confirm_title", n=len(apps)), "")
        d.set_extra_child(box)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("un_purge") if purge else tr("un_remove"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: r == "yes" and self._run(apps, purge))
        d.present()
        return False

    def _run(self, apps, purge):
        try:
            jobs = ul.build_remove(apps, purge)
        except ValueError as e:
            return self._info(str(e))
        self._busy = True
        self._left = len(jobs)
        self._failed = False
        self._removing = list(apps)
        for root, script in jobs:
            title = apps[0].name if len(apps) == 1 else tr("un_remove")
            self.win.run_job(title, script, root=root, on_done=self._job_done)

    def _job_done(self, job):
        self._left -= 1
        if job.state != DONE:
            self._failed = True
        if self._left > 0:
            return
        self._busy = False
        self.selected = {}
        self.win.set_status(tr("un_failed") if self._failed else tr("un_done"))
        removed = list(self._removing)
        self.reload(after=lambda have: self._offer_leftovers([a for a in removed if a.key not in have]))

    # ---------- остатки ----------
    def _offer_leftovers(self, gone):
        home = os.path.expanduser("~")
        paths = []
        for a in gone:
            for p in ul.find_app_leftovers(a, home):
                if p not in paths:
                    paths.append(p)
        if not paths:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        checks = []
        for p in paths:
            size, _n = dir_stats(p)
            chk = Gtk.CheckButton(label=f"{p.replace(home, '~', 1)}  ({human(size) if size else tr('un_left_empty')})")
            box.append(chk)
            checks.append((chk, p))
        sc = Gtk.ScrolledWindow(child=box, min_content_height=min(20 + 30 * len(paths), 300),
                                hscrollbar_policy=Gtk.PolicyType.NEVER)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, width_request=520)
        all_btn = Gtk.Button(label=tr("un_left_all"), css_classes=["btn-std"], halign=Gtk.Align.START)
        all_btn.connect("clicked", lambda *_: [c.set_active(True) for c, _p in checks])
        outer.append(all_btn)
        outer.append(sc)
        outer.append(Gtk.Label(label=tr("un_left_irrev"), xalign=0, css_classes=["dim-label"]))
        d = Adw.MessageDialog.new(self.win, tr("un_left_title"), tr("un_left_body"))
        d.set_extra_child(outer)
        d.add_response("skip", tr("un_left_skip"))
        d.add_response("del", tr("un_left_del"))
        d.set_response_appearance("del", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("skip")

        def on_resp(_d, r):
            if r != "del":
                return
            chosen = [p for c, p in checks if c.get_active()]
            if not chosen:
                return
            try:
                cmd = ul.cmd_delete_leftovers(chosen, home)
            except ValueError as e:
                return self._info(str(e))
            self.win.run_job(tr("un_left_job"), cmd, root=False, on_done=lambda j: self.win.set_status(
                tr("un_done") if j.state == DONE else tr("un_failed")))
        d.connect("response", on_resp)
        d.present()
