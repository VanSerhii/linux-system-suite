# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Окно «Найденные файлы»: фильтры по типам, миниатюры, предпросмотр, выбор и возврат в понятную папку."""
from __future__ import annotations

import os
import threading

from gi.repository import Adw, Gio, GLib, Gtk

from core import recfiles as rf
from core.disk_model import human

from .i18n import tr
from .runner import Job
from .thumbs import open_file, thumb_widget

FAMS = ["all", "photo", "video", "audio", "doc", "archive", "other"]
SHOW = 300


class ResultsWindow(Adw.Window):
    def __init__(self, win, outdir):
        super().__init__(transient_for=win, modal=False, default_width=1100, default_height=720,
                         title=tr("rr_title"))
        self.win = win
        self.outdir = outdir
        self.items = []
        self.family = "all"
        self.query = ""
        self.hide_damaged = True
        self.checked = set()
        self.current = None
        self._busy = False
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        tv.set_content(self._build())
        self.set_content(tv)
        self.reload()

    # ---------- построение ----------
    def _build(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=12,
                       margin_start=14, margin_end=14)
        root.append(Gtk.Label(label=tr("rr_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.perm_bar = Gtk.Box(spacing=12, css_classes=["bk-tip"], visible=False)
        self.perm_bar.append(Gtk.Label(label=tr("rr_perm_msg"), xalign=0, wrap=True, hexpand=True, max_width_chars=10))
        b_perm = Gtk.Button(label=tr("rr_perm_btn"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
        b_perm.connect("clicked", lambda *_: self._fix_perms())
        self.perm_bar.append(b_perm)
        root.append(self.perm_bar)

        bar = Gtk.Box(spacing=6)
        self.fam_btns = {}
        first = None
        for f in FAMS:
            b = Gtk.ToggleButton(label=f, css_classes=["btn-std"])
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", self._on_family, f)
            self.fam_btns[f] = b
            bar.append(b)
        self.fam_btns["all"].set_active(True)
        self.search = Gtk.SearchEntry(placeholder_text=tr("rr_filter"), hexpand=True)
        self.search.connect("search-changed", self._on_search)
        bar.append(self.search)
        root.append(bar)

        row2 = Gtk.Box(spacing=10)
        self.sel_lbl = Gtk.Label(xalign=0, hexpand=True, css_classes=["heading"])
        row2.append(self.sel_lbl)
        self.chk_dmg = Gtk.CheckButton(label=tr("rr_show_damaged"))
        self.chk_dmg.connect("toggled", self._on_damaged)
        row2.append(self.chk_dmg)
        b_all = Gtk.Button(label=tr("rr_select_all"), css_classes=["btn-std"])
        b_all.connect("clicked", lambda *_: self._select(True))
        b_none = Gtk.Button(label=tr("rr_select_none"), css_classes=["btn-std"])
        b_none.connect("clicked", lambda *_: self._select(False))
        self.b_restore = Gtk.Button(label=tr("rr_restore"), css_classes=["btn-accent"])
        self.b_restore.connect("clicked", lambda *_: self._restore())
        self.b_del = Gtk.Button(label=tr("rr_del"), css_classes=["btn-std"])
        self.b_del.connect("clicked", lambda *_: self._ask_delete())
        for b in (b_all, b_none, self.b_del, self.b_restore):
            row2.append(b)
        root.append(row2)

        body = Gtk.Box(spacing=12, vexpand=True)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["ui-list", "au-pick"])
        self.listbox.connect("row-selected", self._on_row)
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.listbox, hexpand=False)
        sc.set_size_request(470, -1)
        body.append(sc)
        self.preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, css_classes=["ui-card"])
        self.pv_title = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        self.pv_info = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        self.pv_box = Gtk.Box(vexpand=True, hexpand=True, halign=Gtk.Align.FILL, valign=Gtk.Align.FILL)
        pb = Gtk.Box(spacing=8)
        self.pv_open = Gtk.Button(label=tr("rr_open"), css_classes=["btn-std"], sensitive=False)
        self.pv_open.connect("clicked", lambda *_: self.current and open_file(self.current.path))
        pb.append(self.pv_open)
        for w in (self.pv_title, self.pv_info, self.pv_box, pb):
            self.preview.append(w)
        body.append(self.preview)
        root.append(body)

        foot = Gtk.Box(spacing=10)
        foot.append(Gtk.Label(label=tr("rr_where", p=os.path.join(self.outdir, tr("rr_folder"))), xalign=0, hexpand=True,
                              wrap=True, css_classes=["dim-label"]))
        b_clean = Gtk.Button(label=tr("rr_clean"), css_classes=["btn-std"])
        b_clean.connect("clicked", lambda *_: self._ask_clean())
        foot.append(b_clean)
        root.append(foot)
        return root

    # ---------- данные ----------
    def reload(self):
        """Список читается в фоне (проверка целостности тысяч файлов долго держала окно); устаревшие ответы отбрасываются."""
        self._gen = getattr(self, "_gen", 0) + 1
        gen = self._gen
        if hasattr(self, "listbox"):
            self._clear_list()
            self.listbox.append(Gtk.Label(label=tr("si_loading"), css_classes=["dim-label"], margin_top=30, margin_bottom=30))

        def work():
            items = rf.list_found(self.outdir)
            foreign = rf.foreign_owned(self.outdir, os.getuid())
            GLib.idle_add(self._loaded, gen, items, foreign)
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, gen, items, foreign):
        if gen != self._gen:
            return False
        self.items = items
        c = rf.counts(self.items)
        for f, b in self.fam_btns.items():
            b.set_label(f"{tr('rr_f_' + f)} ({c.get(f, 0)})")
            b.set_visible(f == "all" or c.get(f, 0) > 0)
        self.checked &= {r.path for r in self.items}
        self.perm_bar.set_visible(foreign)
        self.chk_dmg.set_label(tr("rr_show_damaged") + f" ({sum(1 for r in self.items if r.state == 'damaged')})")
        self._fill()
        return False

    def _clear_list(self):
        lb = self.listbox
        child = lb.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt

    def _visible(self):
        return rf.filter_recs(self.items, self.family, self.query, self.hide_damaged)

    def _fill(self):
        if not hasattr(self, "listbox") or not hasattr(self, "sel_lbl"):
            return                      # окно ещё строится: список появится после reload()
        lb = self.listbox
        self._clear_list()
        vis = self._visible()
        self._fill_gen = getattr(self, "_fill_gen", 0) + 1
        gen = self._fill_gen
        if not vis:
            lb.append(Gtk.Label(label=tr("rr_none"), wrap=True, css_classes=["empty-state"], margin_top=30,
                                margin_bottom=30))
        rows = vis[:SHOW]

        def step(i=0):
            """Строки добавляются порциями: окно остаётся живым, пока строится список из сотен файлов."""
            if gen != self._fill_gen:
                return False
            for r in rows[i:i + 20]:
                lb.append(self._row(r))
            if i + 20 < len(rows):
                GLib.idle_add(step, i + 20)
            elif len(vis) > SHOW:
                lb.append(Gtk.Label(label=tr("rr_more", n=len(vis) - SHOW), css_classes=["dim-label"], margin_top=8))
            return False
        step()
        self._upd()

    def _title(self, r):
        """Понятное имя: название документа/песни или «Фото 14.05.2021 12:30»; иначе исходное имя PhotoRec."""
        t = r.meta.get("title")
        if t:
            return t
        d = r.meta.get("date")
        if d:
            y, mo, rest = d.split("-", 2)
            dd, hm = rest.split(" ")
            return f"{tr('rr_f_' + r.family)} {dd}.{mo}.{y} {hm[:5]}"
        return r.name

    def _row(self, r):
        row = Gtk.ListBoxRow()
        h = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6, margin_start=8, margin_end=8)
        chk = Gtk.CheckButton(active=r.path in self.checked, valign=Gtk.Align.CENTER)
        chk.connect("toggled", lambda c, rec=r: self._toggle(rec, c.get_active()))
        h.append(chk)
        h.append(thumb_widget(r.path, 48))
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        v.append(Gtk.Label(label=self._title(r), xalign=0, ellipsize=3, tooltip_text=tr("rr_orig", n=r.name)))
        sub = f"{tr('rr_f_' + r.family)} · {r.ext.upper() or '?'} · {human(r.size)}"
        if r.meta.get("model"):
            sub += " · " + tr("rr_cam", m=r.meta["model"])
        v.append(Gtk.Label(label=sub, xalign=0, css_classes=["dim-label"]))
        h.append(v)
        if r.state == "ok":
            h.append(Gtk.Label(label=tr("rr_ok"), css_classes=["ui-badge-ok"], valign=Gtk.Align.CENTER))
        elif r.state == "damaged":
            h.append(Gtk.Label(label=tr("rr_damaged"), css_classes=["ui-badge-warn"], valign=Gtk.Align.CENTER))
        row.set_child(h)
        row._rec = r
        row._chk = chk
        return row

    # ---------- события ----------
    def _on_family(self, btn, fam):
        if btn.get_active():
            self.family = fam
            self._fill()

    def _on_search(self, e):
        self.query = e.get_text()
        self._fill()

    def _on_damaged(self, c):
        self.hide_damaged = not c.get_active()
        self._fill()

    def _toggle(self, r, on):
        (self.checked.add if on else self.checked.discard)(r.path)
        self._upd()

    def _select(self, on):
        vis = self._visible()
        for r in vis:
            (self.checked.add if on else self.checked.discard)(r.path)
        row = self.listbox.get_first_child()
        while row is not None:
            if hasattr(row, "_chk"):
                row._chk.set_active(on)
            row = row.get_next_sibling()
        self._upd()

    def _upd(self):
        sel = [r for r in self.items if r.path in self.checked]
        self.sel_lbl.set_label(tr("rr_selected", n=len(sel), size=human(sum(r.size for r in sel))))
        self.b_restore.set_sensitive(bool(sel) and not self._busy)
        self.b_del.set_sensitive(bool(sel) and not self._busy)

    def _on_row(self, _lb, row):
        r = getattr(row, "_rec", None) if row else None
        self.current = r
        child = self.pv_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.pv_box.remove(child)
            child = nxt
        self.pv_open.set_sensitive(r is not None)
        if r is None:
            self.pv_title.set_label("")
            self.pv_info.set_label("")
            return
        self.pv_title.set_label(self._title(r))
        state = {"ok": tr("rr_state_ok"), "damaged": tr("rr_state_damaged"), "unknown": tr("rr_state_unknown")}[r.state]
        self.pv_info.set_label(f"{tr('rr_f_' + r.family)} · {human(r.size)} · {state}")
        if rf.is_image(r) and r.state != "damaged":
            pic = Gtk.Picture.new_for_filename(r.path)
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            pic.set_hexpand(True)
            pic.set_vexpand(True)
            self.pv_box.append(pic)
        else:
            self.pv_box.append(thumb_widget(r.path, 220))
            self.pv_box.set_halign(Gtk.Align.CENTER)

    # ---------- действия ----------
    def _info(self, text):
        d = Adw.MessageDialog.new(self, None, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def _restore(self):
        sel = [r for r in self.items if r.path in self.checked]
        if not sel:
            return
        dest = os.path.join(self.outdir, tr("rr_folder"))
        names = {f: tr("rr_f_" + f) for f in FAMS if f != "all"}
        try:
            moved = rf.restore_selected(sel, dest, names)
        except OSError as e:
            return self._info(tr("rr_err", err=str(e)))
        self.checked.clear()
        self.win.set_status(tr("rr_restored", n=len(moved), p=dest))
        self.reload()
        d = Adw.MessageDialog.new(self, tr("rr_restored_title", n=len(moved)), tr("rr_restored_body", p=dest))
        d.add_response("ok", tr("ok"))
        d.add_response("open", tr("rr_open_folder"))
        d.set_default_response("ok")
        d.connect("response", lambda _d, r: open_file(dest) if r == "open" else None)
        d.present()

    # ---------- права и удаление ----------
    def _fix_perms(self, then=None):
        """Возвращает пользователю найденные файлы (root-овские после прерванного поиска): один запрос пароля."""
        import pwd
        try:
            script = rf.chown_script(self.outdir, pwd.getpwuid(os.getuid()).pw_name)
        except (ValueError, KeyError) as e:
            return self._info(str(e))
        self._busy = True

        def done(_job):
            self._busy = False
            self.reload()
            if then is not None and not rf.foreign_owned(self.outdir, os.getuid()):
                then()
        job = Job(title=tr("rr_perm_btn"), script=script, root=True, quiet=True, on_done=done)
        self.win.runner.submit(job)

    def _with_owned(self, then):
        if rf.foreign_owned(self.outdir, os.getuid()):
            self._fix_perms(then)
        else:
            then()

    def _ask_delete(self):
        sel = [r.path for r in self.items if r.path in self.checked]
        if not sel:
            return
        d = Adw.MessageDialog.new(self, tr("rr_del_title"), tr("rr_del_body", n=len(sel)))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("rr_del"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: self._with_owned(lambda: self._trash(sel)) if r == "yes" else None)
        d.present()

    def _trash(self, paths):
        """Перемещает файлы в Корзину (не стирает навсегда); пустые папки recup_dir.* убирает."""
        self._busy = True
        self._upd()

        def work():
            ok = bad = 0
            for p in paths:
                try:
                    Gio.File.new_for_path(p).trash(None)
                    ok += 1
                except (GLib.Error, OSError):
                    bad += 1
            for d in {os.path.dirname(p) for p in paths}:
                try:
                    os.rmdir(d)                  # только если пустая
                except OSError:
                    pass
            GLib.idle_add(finish, ok, bad)

        def finish(ok, bad):
            self._busy = False
            self.checked.clear()
            self.reload()
            self.win.set_status(tr("rr_deleted", n=ok))
            if bad:
                self._info(tr("rr_del_fail", n=bad))
        threading.Thread(target=work, daemon=True).start()

    def _ask_clean(self):
        n = len(self.items)
        d = Adw.MessageDialog.new(self, tr("rr_clean_title"), tr("rr_clean_body", n=n))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("rr_clean"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")

        def clean():
            rf.clean_leftovers(self.outdir)
            self.checked.clear()
            self.reload()
            left = [x for x in os.listdir(self.outdir) if x.startswith("recup_dir")] if os.path.isdir(self.outdir) else []
            if left:
                self._info(tr("rr_del_fail", n=len(left)))

        d.connect("response", lambda _d, r: self._with_owned(clean) if r == "yes" else None)
        d.present()


_ = (Gio, GLib)
