# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Вкладка «О программе»: версия, коротко о возможностях в виде карточек, ссылка на GitHub и обновление."""
from __future__ import annotations

import os
import threading

from gi.repository import Adw, Gio, GLib, Gtk

from core import about_stats, actionlog, appid, reset, units
from core import updater as U

from .bugreport_dialog import show as show_bugreport
from .i18n import tr
from .window import Tab


class AboutTab(Tab):
    key = "tab_about"
    icon = "help-about-symbolic"

    def __init__(self, win):
        super().__init__(win)
        self._result = None
        self._busy = False
        self._path = ""

    def build(self):
        self._host = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True)
        self._render()
        return self._host

    def retranslate(self):
        self._render()

    def status(self):
        return ""

    @staticmethod
    def _clear(box):
        c = box.get_first_child()
        while c:
            n = c.get_next_sibling()
            box.remove(c)
            c = n

    # ---------- страница ----------
    def _render(self):
        self._clear(self._host)
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=14, margin_bottom=16, margin_start=18,
                       margin_end=18)
        sc.set_child(page)
        self._host.append(sc)

        hero = Gtk.Box(spacing=16, css_classes=["sx-hero"])
        hero.append(Gtk.Image(icon_name=appid.APP_ID, pixel_size=72, valign=Gtk.Align.CENTER))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, valign=Gtk.Align.CENTER)
        row = Gtk.Box(spacing=10)
        row.append(Gtk.Label(label=appid.DISPLAY, xalign=0, css_classes=["si-hero"]))
        row.append(Gtk.Label(label=tr("ab_ver", v=appid.VERSION), css_classes=["ab-ver"], valign=Gtk.Align.CENTER))
        col.append(row)
        col.append(Gtk.Label(label=tr("ab_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        col.append(Gtk.Label(label=tr("ab_by", a=appid.GITHUB_USER), xalign=0, css_classes=["dim-label"]))
        hero.append(col)
        b_git = Gtk.Button(label=tr("ab_github"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
        b_git.connect("clicked", lambda *_: self._open(appid.GITHUB_URL))
        hero.append(b_git)
        page.append(hero)

        page.append(self._activity_card())

        rst = Gtk.Box(spacing=12, css_classes=["sx-card"])
        rcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        rcol.append(Gtk.Label(label=tr("ab_rst_t"), xalign=0, css_classes=["sx-title"]))
        rcol.append(Gtk.Label(label=tr("ab_rst_note"), xalign=0, wrap=True, css_classes=["dim-label"]))
        rst.append(rcol)
        b_rst = Gtk.Button(label=tr("ab_rst_btn"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
        b_rst.connect("clicked", lambda *_: self._ask_reset())
        rst.append(b_rst)
        page.append(rst)

        self._up = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["sx-card"])
        page.append(self._up)
        self._render_update()

        page.append(Gtk.Label(label=tr("ab_lic"), xalign=0, wrap=True, css_classes=["sx-chip-cap"]))
        page.append(Gtk.Label(label=tr("ab_legal"), xalign=0, wrap=True, css_classes=["sx-chip-cap"]))
        foot = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        b_bug = Gtk.Button(label=tr("bug_btn"), css_classes=["btn-std"])
        b_bug.connect("clicked", lambda *_: show_bugreport(self.win))
        foot.append(b_bug)
        page.append(foot)

    # ---------- сброс ----------
    def _ask_reset(self):
        w = self.win
        if w.runner.current() is not None or w.runner.pending():
            self._say(tr("ab_rst_busy"))
            return
        d = Adw.MessageDialog.new(w, tr("ab_rst_q_t"), tr("ab_rst_q"))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("ab_rst_do"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: self._do_reset() if r == "yes" else None)
        d.present()

    def _do_reset(self):
        def work():
            problems = reset.reset()
            GLib.idle_add(self._reset_done, problems)
        threading.Thread(target=work, daemon=True).start()

    def _reset_done(self, problems):
        self.win._no_save = True                       # при закрытии не записывать настройки заново
        text = tr("ab_rst_done") + (("\n\n" + tr("ab_rst_part", e="; ".join(problems[:3]))) if problems else "")
        d = Adw.MessageDialog.new(self.win, tr("ab_rst_done_t"), text)
        d.add_response("ok", "OK")
        d.connect("response", lambda *_: self.win.get_application().quit())
        d.present()
        return False

    def _say(self, text):
        self.win.set_status(text)

    # ---------- активность ----------
    def _activity_card(self):
        recs = actionlog.read(2000)
        days = about_stats.daily(recs, 14)
        sm = about_stats.summary(recs)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["sx-card"])
        card.append(Gtk.Label(label=tr("ab_act_t"), xalign=0, css_classes=["sx-title"]))
        card.append(Gtk.Label(label=tr("ab_act_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        if not sm["total"]:
            card.append(Gtk.Label(label=tr("ab_act_empty"), xalign=0, wrap=True, css_classes=["heading"], margin_top=6))
            return card
        peak = max(d["ok"] + d["fail"] + d["other"] for d in days) or 1
        bars = Gtk.Box(spacing=6, homogeneous=True, margin_top=6)
        for d in days:
            n = d["ok"] + d["fail"] + d["other"]
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                          tooltip_text=tr("ab_day_tip", d=d["date"].strftime("%d.%m"), n=n, f=d["fail"]))
            area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.FILL, vexpand=True)
            area.set_size_request(-1, 84)
            area.append(Gtk.Box(vexpand=True))                      # прижимает столбик к низу
            for key, css in (("other", "ab-bar-other"), ("fail", "ab-bar-fail"), ("ok", "ab-bar-ok")):
                if d[key]:
                    seg = Gtk.Box(css_classes=[css])
                    seg.set_size_request(-1, max(4, int(80 * d[key] / peak)))
                    area.append(seg)
            if not n:
                seg = Gtk.Box(css_classes=["ab-bar-none"])
                seg.set_size_request(-1, 3)
                area.append(seg)
            col.append(area)
            col.append(Gtk.Label(label=d["date"].strftime("%d"), css_classes=["sx-chip-cap"]))
            bars.append(col)
        card.append(bars)
        leg = Gtk.Box(spacing=14)
        for css, key in (("ab-bar-ok", "ab_leg_ok"), ("ab-bar-fail", "ab_leg_fail"), ("ab-bar-other", "ab_leg_other")):
            dot = Gtk.Box(css_classes=[css, "ab-dot"], valign=Gtk.Align.CENTER)
            dot.set_size_request(10, 10)
            leg.append(dot)
            leg.append(Gtk.Label(label=tr(key), css_classes=["sx-chip-cap"]))
        card.append(leg)
        facts = Gtk.Box(spacing=10, homogeneous=True, margin_top=4)
        for val, cap in ((sm["total"], tr("ab_s_total")), (sm["fail"], tr("ab_s_fail")), (sm["scheduled"], tr("ab_s_sched"))):
            chip = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["sx-chip"])
            chip.append(Gtk.Label(label=str(val), css_classes=["sx-chip-big"]))
            chip.append(Gtk.Label(label=cap, css_classes=["sx-chip-cap"]))
            facts.append(chip)
        card.append(facts)
        if sm["since"]:
            card.append(Gtk.Label(label=tr("ab_s_since", d=sm["since"].strftime("%d.%m.%Y")), xalign=0, css_classes=["sx-chip-cap"]))
        return card

    # ---------- обновление ----------
    def _render_update(self, msg="", busy=False):
        self._clear(self._up)
        self._up.append(Gtk.Label(label=tr("ab_up_title"), xalign=0, css_classes=["sx-title"]))
        self._up.append(Gtk.Label(label=tr("ab_up_note"), xalign=0, wrap=True, css_classes=["dim-label"]))
        res = self._result
        if res is not None and not msg:
            msg = {"none": tr("ab_up_none"), "uptodate": tr("ab_up_ok", v=appid.VERSION),
                   "new": tr("ab_up_new", v=res.release.tag if res.release else ""),
                   "error": tr("ab_up_err", e=res.error)}[res.state]
        if msg:
            self._up.append(Gtk.Label(label=msg, xalign=0, wrap=True, css_classes=["heading"]))
        if res is not None and res.state == "new" and res.release and res.release.notes and not busy:
            self._up.append(Gtk.Label(label=tr("ab_up_notes"), xalign=0, css_classes=["heading"]))
            self._up.append(Gtk.Label(label=res.release.notes[:1200], xalign=0, wrap=True, selectable=True,
                                      css_classes=["dim-label"]))
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        b = Gtk.Button(label=tr("ab_up_btn"), css_classes=["btn-std"], sensitive=not busy and not self._busy)
        b.connect("clicked", lambda *_: self._check())
        row.append(b)
        if res is not None and res.state == "new" and res.release:
            if res.release.page:
                bp = Gtk.Button(label=tr("ab_up_page"), css_classes=["btn-std"])
                bp.connect("clicked", lambda *_: self._open(res.release.page))
                row.append(bp)
            if res.release.deb_url and res.release.sha256:
                bg = Gtk.Button(label=tr("ab_up_get"), css_classes=["btn-accent"], sensitive=not busy and not self._busy)
                bg.connect("clicked", lambda *_: self._download())
                row.append(bg)
            else:
                self._up.append(Gtk.Label(label=tr("ab_up_nosha"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self._up.append(row)

    def _check(self):
        self._busy = True
        self._render_update(tr("ab_up_checking"), busy=True)

        def work():
            r = U.check()
            GLib.idle_add(self._checked, r)
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, r):
        self._busy = False
        self._result = r
        self._render_update()
        return False

    def _download(self):
        rel = self._result.release
        self._busy = True
        self._render_update(tr("ab_up_dl", p=0), busy=True)
        dest = os.path.join(appid.cache_dir(), "update")

        def prog(p):
            GLib.idle_add(self._render_update, tr("ab_up_dl", p=p), True)

        def work():
            try:
                path = U.download(rel, dest, prog)
                GLib.idle_add(self._downloaded, path, "")
            except RuntimeError as e:
                GLib.idle_add(self._downloaded, "", str(e))
        threading.Thread(target=work, daemon=True).start()

    def _downloaded(self, path, err):
        self._busy = False
        if err:
            self._render_update(tr("ab_up_sum_bad") if err == "checksum" else tr("ab_up_err", e=err))
            return False
        self._path = path
        rel = self._result.release
        self._render_update(tr("ab_up_ready", v=rel.tag))
        self.win.confirm(tr("ab_up_confirm", v=rel.tag, s=units.human(rel.size)), lambda: self._install(rel), destructive=False)
        return False

    def _install(self, rel):
        self._busy = True
        self._render_update(tr("ab_up_installing"), busy=True)

        def done(job):
            self._busy = False
            ok = job.rc == 0
            self._render_update(tr("ab_up_done", v=rel.tag) if ok else tr("ab_up_fail"))
            if ok:
                self._result = None
        self.win.run_job(tr("ab_up_job", v=rel.tag), U.install_script(self._path), ok_msg=tr("ab_up_done", v=rel.tag),
                         root=True, on_done=done)

    @staticmethod
    def _open(url):
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except GLib.Error:
            pass
