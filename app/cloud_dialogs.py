# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Облачные копии (rclone): подключение аккаунтов, блок в редакторе задания, восстановление из облака.

Пароли никогда не попадают в командную строку: аккаунты пишутся в rclone.conf (0600, пароли обфусцированы через stdin),
пароль шифрования копий лежит в файле 0600 и читается самим CLI."""
from __future__ import annotations

import os
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from core import appid  # noqa: E402
from core import backup_jobs as J  # noqa: E402
from core import cloud as K  # noqa: E402
from core import cloud_run as CR  # noqa: E402

from .cloud_text import fmt_eta, parse_info, progress_text  # noqa: E402,F401
from .i18n import tr  # noqa: E402
from .runner import Job  # noqa: E402

PROV_KEYS = {"drive": "cld_p_drive", "yandex": "cld_p_yandex", "mega": "cld_p_mega", "ftp": "cld_p_ftp", "sftp": "cld_p_sftp"}
ERR_KEYS = {"no_rclone": "cld_e_no_rclone", "bad_host": "cld_e_bad_host", "bad_port": "cld_e_bad_port",
            "bad_user": "cld_e_bad_user", "bad_value": "cld_e_bad_value", "no_token": "cld_e_no_token",
            "rclone_failed": "cld_e_rclone", "need_password": "cld_e_need_pw", "bad_folder": "cld_e_folder",
            "account": "cld_e_account", "bad_dest": "cld_e_dest", "bad_name": "cli_e_name", "exists": "cli_e_exists"}


def err_text(code: str) -> str:
    """Понятный текст ошибки: известный код переводим, остальное (ответ сервера) показываем как есть."""
    key = ERR_KEYS.get(code.strip())
    return tr(key) if key else code


def prov_name(kind: str) -> str:
    return tr(PROV_KEYS[kind]) if kind in PROV_KEYS else kind


def account_title(aid: str) -> str:
    for a in K.load_accounts():
        if a["id"] == aid:
            return f"{a['label']} ({prov_name(a['kind'])})"
    return aid


def card_text(job: dict) -> str:
    c = job.get("cloud") or {}
    if not c.get("on"):
        return ""
    return tr("cld_card", a=account_title(c.get("account", "")), f=c.get("folder", "")) + (tr("cld_card_enc") if c.get("encrypt") else "")


def cloud_password(parent, job: dict, cb) -> None:
    """Пароль облачной копии: сохранённый CLI читает сам (cb(None)), иначе спрашиваем. Для открытой копии пароль не нужен."""
    c = job.get("cloud") or {}
    if not c.get("encrypt") or K.load_password(job["id"]):
        cb(None)
        return
    from .backup_pass import ask_password
    ask_password(parent, tr("cld_pw_title", n=job["name"]), tr("cld_pw_ask"), False, cb)


# ============================================================ блок «Копия в облаке» в редакторе задания
class CloudSection:
    def __init__(self, parent, job):
        self.parent = parent
        self.job = job
        c = (job or {}).get("cloud") or {}
        self.old = c
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.box.append(Gtk.Label(label=tr("cld_sec"), xalign=0, css_classes=["heading"], margin_top=6))
        sr = Gtk.Box(spacing=10)
        sr.append(Gtk.Label(label=tr("cld_sw"), xalign=0, hexpand=True, wrap=True))
        self.sw = Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(c.get("on")))
        sr.append(self.sw)
        self.box.append(sr)
        self.hint = Gtk.Label(label=tr("cld_sw_hint"), xalign=0, wrap=True, css_classes=["dim-label"])
        self.box.append(self.hint)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.box.append(self.body)
        orow = Gtk.Box(spacing=10)
        orow.append(Gtk.Label(label=tr("cld_only"), xalign=0, hexpand=True, wrap=True))
        self.only = Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(c.get("on")) and not (job or {}).get("dest"))
        orow.append(self.only)
        self.body.append(orow)
        self.body.append(Gtk.Label(label=tr("cld_only_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.body.append(Gtk.Label(label=tr("cld_limit"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.only.connect("notify::active", lambda *_: self._vis())
        if not K.rclone_bin():
            self.body.append(Gtk.Label(label=tr("cld_e_no_rclone"), xalign=0, wrap=True, selectable=True, css_classes=["warning"]))
        ar = Gtk.Box(spacing=8)
        ar.append(Gtk.Label(label=tr("cld_acct"), xalign=0, hexpand=True))
        self.accts = []
        self.dd = Gtk.DropDown.new_from_strings([""])
        ar.append(self.dd)
        mg = Gtk.Button(label=tr("cld_manage"), css_classes=["btn-std"])
        mg.connect("clicked", lambda *_: AccountsDialog(self.parent, self.reload).present())
        ar.append(mg)
        self.body.append(ar)
        self.none_lbl = Gtk.Label(label=tr("cld_none"), xalign=0, wrap=True, css_classes=["dim-label"])
        self.body.append(self.none_lbl)
        fr = Gtk.Box(spacing=8)
        fr.append(Gtk.Label(label=tr("cld_folder"), xalign=0, hexpand=True))
        self.folder = Gtk.Entry(text=c.get("folder") or appid.CLOUD_ROOT + "/" + ((job or {}).get("name") or "Backup").replace("/", "-"),
                                width_chars=26)
        fr.append(self.folder)
        self.body.append(fr)
        kr = Gtk.Box(spacing=8)
        kr.append(Gtk.Label(label=tr("cld_keep"), xalign=0, hexpand=True, wrap=True))
        self.keep = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.keep.set_value(int(c.get("keep", 10)))
        kr.append(self.keep)
        self.body.append(kr)
        er = Gtk.Box(spacing=10)
        er.append(Gtk.Label(label=tr("cld_enc"), xalign=0, hexpand=True, wrap=True))
        self.enc = Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(c.get("encrypt", True)))
        er.append(self.enc)
        self.body.append(er)
        self.enc_hint = Gtk.Label(label=tr("cld_enc_hint"), xalign=0, wrap=True, css_classes=["dim-label"])
        self.body.append(self.enc_hint)
        self.pw1 = Gtk.PasswordEntry(show_peek_icon=True)
        self.pw2 = Gtk.PasswordEntry(show_peek_icon=True)
        self.pw_l1 = Gtk.Label(label=tr("bk_pw1"), xalign=0, css_classes=["dim-label"])
        self.pw_l2 = Gtk.Label(label=tr("bk_pw2"), xalign=0, css_classes=["dim-label"])
        self.pw_keep = Gtk.Label(label=tr("cld_pw_keep"), xalign=0, wrap=True, css_classes=["dim-label"])
        self.pw_save = Gtk.Label(label=tr("cld_pw_save"), xalign=0, wrap=True, css_classes=["dim-label"])
        for w in (self.pw_l1, self.pw1, self.pw_l2, self.pw2, self.pw_keep, self.pw_save):
            self.body.append(w)
        if not self._crypt_ok():
            self.enc.set_active(False)
        self.sw.connect("notify::active", lambda *_: self._vis())
        self.enc.connect("notify::active", lambda *_: self._vis())
        self.reload(c.get("account"))

    @staticmethod
    def _crypt_ok() -> bool:
        return True                                  # шифрование делает rclone, пакет cryptography не нужен

    def reload(self, select=None):
        self.accts = K.load_accounts()
        names = [f"{a['label']} · {prov_name(a['kind'])}" for a in self.accts] or [tr("cld_none_short")]
        self.dd.set_model(Gtk.StringList.new(names))
        ids = [a["id"] for a in self.accts]
        if select in ids:
            self.dd.set_selected(ids.index(select))
        self._vis()

    def _had_pw(self) -> bool:
        return bool(self.job and K.load_password(self.job["id"]))

    def _vis(self):
        if not hasattr(self, "pw_save"):
            return
        on = self.sw.get_active()
        self.hint.set_visible(not on)
        self.body.set_visible(on)
        self.none_lbl.set_visible(not self.accts)
        enc = self.enc.get_active()
        had = self._had_pw()
        for w in (self.enc_hint, self.pw_save):
            w.set_visible(enc)
        for w in (self.pw_l1, self.pw1, self.pw_l2, self.pw2):
            w.set_visible(enc)
        self.pw_keep.set_visible(enc and had)
        cb = getattr(self.parent, "_local_vis", None)
        if cb:
            cb()

    def only_on(self) -> bool:
        return self.sw.get_active() and self.only.get_active() and bool(self.accts)

    def value(self):
        """(cloud-словарь или None, ключ ошибки или None)."""
        if not self.sw.get_active():
            return None, None
        if not self.accts:
            return None, "cld_bad_account"
        aid = self.accts[self.dd.get_selected()]["id"]
        try:
            c = K.new_cloud(aid, self.folder.get_text(), self.enc.get_active(), int(self.keep.get_value()))
        except K.CloudError:
            return None, "cld_bad_folder"
        if self.old.get("salt"):
            c["salt"] = self.old["salt"]             # соль нельзя менять: старые копии перестанут открываться
        return c, None

    def save_password(self, job) -> str:
        """Сохраняет пароль шифрования облака. Возвращает ключ ошибки или пустую строку."""
        c = job.get("cloud") or {}
        if not c.get("on") or not c.get("encrypt"):
            K.delete_password(job["id"])
            return ""
        pw = self.pw1.get_text()
        if not pw and self._had_pw():
            return ""
        if not pw:
            return "bk_bad_pw_empty"
        if pw != self.pw2.get_text():
            return "bk_bad_pw_mismatch"
        return "" if K.save_password(job["id"], pw) else "cld_bad_save"


# ============================================================ аккаунты
class AccountsDialog(Adw.Window):
    def __init__(self, parent, on_change=None):
        super().__init__(title=tr("cld_acc_title"), transient_for=parent, modal=True)
        self.set_default_size(560, 520)
        self.on_change = on_change
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root", "dlg-solid"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=14, margin_start=16, margin_end=16)
        page.append(Gtk.Label(label=tr("cld_acc_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.state = Gtk.Label(xalign=0, wrap=True)
        page.append(self.state)
        ar = Gtk.Box(spacing=8)
        self.kind = Gtk.DropDown.new_from_strings([prov_name(k) for k in K.PROVIDERS])
        ar.append(self.kind)
        b = Gtk.Button(label=tr("cld_add"), css_classes=["btn-accent"])
        b.connect("clicked", lambda *_: self._add())
        ar.append(b)
        page.append(ar)
        root.append(page)
        self.set_content(root)
        self._fill()

    def _fill(self):
        c = self.list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.list.remove(c)
            c = n
        items = K.load_accounts()
        if not items:
            self.list.append(Gtk.Label(label=tr("cld_none"), xalign=0, wrap=True, css_classes=["dim-label"]))
        for a in items:
            r = Gtk.Box(spacing=8, css_classes=["ui-card"])
            r.append(Gtk.Image(icon_name="weather-overcast-symbolic", pixel_size=22))
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            v.append(Gtk.Label(label=a["label"], xalign=0, css_classes=["heading"], ellipsize=3))
            v.append(Gtk.Label(label=prov_name(a["kind"]), xalign=0, css_classes=["dim-label"]))
            r.append(v)
            t = Gtk.Button(label=tr("cld_test"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
            t.connect("clicked", lambda *_b, aa=a: self._test(aa))
            r.append(t)
            d = Gtk.Button(label=tr("cld_del"), css_classes=["btn-std"], valign=Gtk.Align.CENTER)
            d.connect("clicked", lambda *_b, aa=a: self._del(aa))
            r.append(d)
            self.list.append(r)

    def _changed(self, select=None):
        self._fill()
        if self.on_change:
            self.on_change(select)

    def _add(self):
        ConnectDialog(self, K.PROVIDERS[self.kind.get_selected()], lambda aid: self._changed(aid)).present()

    def _test(self, a):
        self.state.set_label(tr("cld_testing"))
        self.state.set_css_classes([])

        def work():
            why = CR.test_account(a["id"])
            GLib.idle_add(self._tested, why)
        threading.Thread(target=work, daemon=True).start()

    def _tested(self, why):
        self.state.set_label(tr("cld_test_ok") if not why else tr("cld_test_fail", e=err_text(why)))
        self.state.set_css_classes(["success"] if not why else ["error"])
        return False

    def _del(self, a):
        d = Adw.MessageDialog.new(self, tr("cld_del_title", n=a["label"]), tr("cld_del_body"))
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("cld_del"))
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")

        def go(_d, r):
            if r == "yes":
                K.remove_account(a["id"])
                self._changed()
        d.connect("response", go)
        d.present()


class ConnectDialog(Adw.Window):
    """Подключение одного хранилища. Google и Яндекс - вход через браузер, MEGA/FTP/SFTP - форма."""

    def __init__(self, parent, kind, on_done):
        super().__init__(title=tr("cld_c_title", p=prov_name(kind)), transient_for=parent, modal=True)
        self.set_default_size(520, 460)
        self.kind = kind
        self.on_done = on_done
        self._cancel = False
        self._busy = False
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root", "dlg-solid"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=14, margin_start=16, margin_end=16)
        self.label = Gtk.Entry(text=prov_name(kind))
        page.append(Gtk.Label(label=tr("cld_c_label"), xalign=0, css_classes=["dim-label"]))
        page.append(self.label)
        self.f = {}
        if kind in K.OAUTH:
            page.append(Gtk.Label(label=tr("cld_c_oauth"), xalign=0, wrap=True, css_classes=["dim-label"]))
            if kind == "drive":
                page.append(Gtk.Label(label=tr("cld_c_scope"), xalign=0, wrap=True, css_classes=["dim-label"]))
        else:
            if kind in ("ftp", "sftp"):
                if kind == "ftp":
                    page.append(Gtk.Label(label=tr("cld_c_ftp_warn"), xalign=0, wrap=True, css_classes=["warning"]))
                self._field(page, "host", "cld_c_host", Gtk.Entry())
                self._field(page, "port", "cld_c_port", Gtk.Entry(text="21" if kind == "ftp" else "22"))
            self._field(page, "user", "cld_c_user", Gtk.Entry())
            self._field(page, "pass", "cld_c_pass", Gtk.PasswordEntry(show_peek_icon=True))
            if kind == "ftp":
                self.tls = Gtk.CheckButton(label=tr("cld_c_tls"))
                page.append(self.tls)
        self.state = Gtk.Label(xalign=0, wrap=True, selectable=True)
        page.append(self.state)
        self.url = Gtk.Label(xalign=0, wrap=True, selectable=True, visible=False, css_classes=["dim-label"])
        page.append(self.url)
        br = Gtk.Box(spacing=8, margin_top=6)
        self.go = Gtk.Button(label=tr("cld_c_login" if kind in K.OAUTH else "cld_c_save"), css_classes=["btn-accent"])
        self.go.connect("clicked", lambda *_: self._start())
        br.append(self.go)
        page.append(br)
        root.append(page)
        self.set_content(root)
        self.connect("close-request", self._on_close)

    def _field(self, page, key, label_key, w):
        page.append(Gtk.Label(label=tr(label_key), xalign=0, css_classes=["dim-label"]))
        page.append(w)
        self.f[key] = w

    def _on_close(self, *_):
        self._cancel = True
        return False

    def _say(self, text, cls=""):
        self.state.set_label(text)
        self.state.set_css_classes([cls] if cls else [])

    def _start(self):
        if self._busy:
            return
        if not K.rclone_bin():
            return self._say(tr("cld_e_no_rclone"), "error")
        label = self.label.get_text().strip() or prov_name(self.kind)
        if self.kind in K.OAUTH:
            self._busy = True
            self.go.set_sensitive(False)
            self._say(tr("cld_c_wait"))

            def work():
                try:
                    tok = CR.authorize(self.kind, lambda u: GLib.idle_add(self._show_url, u), lambda: self._cancel)
                    sec = K.section_for(self.kind, {}, tok)
                    aid = K.add_account(self.kind, label, sec)
                    GLib.idle_add(self._finished, aid, "")
                except CR.Cancelled:
                    GLib.idle_add(self._finished, "", "")
                except K.CloudError as e:
                    GLib.idle_add(self._finished, "", str(e))
            threading.Thread(target=work, daemon=True).start()
            return
        params = {k: (w.get_text() if hasattr(w, "get_text") else "") for k, w in self.f.items()}
        if self.kind == "ftp" and self.tls.get_active():
            params["tls"] = "1"
        try:
            sec = K.section_for(self.kind, params)
            aid = K.add_account(self.kind, label, sec)
        except K.CloudError as e:
            return self._say(tr("cld_c_fail", e=err_text(str(e))), "error")
        self._finished(aid, "")

    def _show_url(self, u):
        self.url.set_label(tr("cld_c_url") + "\n" + u)
        self.url.set_visible(True)
        return False

    def _finished(self, aid, why):
        self._busy = False
        self.go.set_sensitive(True)
        if aid:
            self.on_done(aid)
            self.close()
        elif why:
            self._say(tr("cld_c_fail", e=err_text(why)), "error")
        else:
            self._say("")
        return False


# ============================================================ восстановление из облака
class CloudRestoreWindow(Adw.Window):
    def __init__(self, tab, job):
        super().__init__(title=tr("cld_r_title", n=job["name"]), transient_for=tab.win, modal=False)
        self.set_default_size(640, 560)
        self.tab = tab
        self.job = job
        self.win = tab.win
        self.busy = None
        self._lines = []
        self._target = ""
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10, margin_bottom=14, margin_start=16,
                       margin_end=16, vexpand=True)
        page.append(Gtk.Label(label=tr("cld_r_sub"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(Gtk.ScrolledWindow(child=self.list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.state = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
        self.prog = Gtk.ProgressBar(show_text=True, visible=False, css_classes=["rc-progress"])
        self.stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], visible=False, halign=Gtk.Align.START)
        self.stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        self.open_btn = Gtk.Button(label=tr("mo_open_result"), css_classes=["btn-accent"], visible=False, halign=Gtk.Align.START)
        self.open_btn.connect("clicked", lambda *_: Gio.AppInfo.launch_default_for_uri("file://" + self._target, None))
        for w in (self.state, self.prog, self.stop, self.open_btn):
            page.append(w)
        root.append(page)
        self.set_content(root)
        self.connect("close-request", self._on_close)
        self.reload()

    def _on_close(self, *_):
        if self.busy is not None:
            return True
        self.tab._cloud_wins.pop(self.job["id"], None)
        return False

    # ---- список
    def reload(self):
        self._clear()
        self.list.append(Gtk.Label(label=tr("cld_r_load"), xalign=0, css_classes=["dim-label"]))
        cloud_password(self, self.job, self._list)

    def _clear(self):
        c = self.list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.list.remove(c)
            c = n

    def _args(self, pw, **extra):
        a = {"job": self.job, **extra}
        if pw:
            a["pwfile"] = J.write_pwfile(pw)
        return a

    def _list(self, pw):
        self._run(tr("cld_r_load"), J.cli_script("cloud-versions", self._args(pw)), self._listed, progress=False)

    def _listed(self, job, r):
        vers = sorted((ln[4:].strip() for ln in self._lines if ln.startswith("VER ")), reverse=True)
        self._clear()
        if r["rc"] != "0":
            self.state.set_label(tr("cld_fail", e="; ".join(err_text(e) for e in r["errors"][:2])))
            self.state.set_css_classes(["heading", "error"])
            return
        self.state.set_label("")
        rows = [("current", tr("cld_r_current"))] + [("versions/" + v, tr("cld_r_ver", t=self._title(v))) for v in vers]
        if len(rows) == 1 and not vers:
            self.list.append(Gtk.Label(label=tr("cld_r_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        for sub, title in rows:
            row = Gtk.Box(spacing=8, css_classes=["ui-card"])
            row.append(Gtk.Label(label=title, xalign=0, hexpand=True, css_classes=["heading"]))
            b = Gtk.Button(label=tr("cld_r_btn"), css_classes=["btn-accent"])
            b.connect("clicked", lambda *_b, s=sub, t=title: self._restore(s, t))
            row.append(b)
            self.list.append(row)

    @staticmethod
    def _title(stamp):
        try:
            return time.strftime("%d.%m.%Y %H:%M", time.strptime(stamp, "%Y-%m-%d_%H-%M-%S"))
        except ValueError:
            return stamp

    # ---- восстановление
    def _restore(self, sub, title):
        if self.busy is not None:
            return
        from .backup_dialogs import _pick_folder

        def go(base):
            name = tr("cld_r_dir", t=title).replace("/", "-").replace(":", "-").replace(" ", "_")
            self._target = os.path.join(base, name)

            def run(pw):
                self._run(tr("cld_r_run"), J.cli_script("cloud-restore", self._args(pw, dest=self._target, sub=sub)), self._restored)
            cloud_password(self, self.job, run)
        _pick_folder(self, tr("cld_r_pick"), os.path.expanduser("~"), go)

    def _restored(self, job, r):
        if r["rc"] == "0":
            self.state.set_label(tr("cld_r_done", p=self._target) + (" " + tr("bk_skipped", n=len(r["errors"])) if r["errors"] else ""))
            self.state.set_css_classes(["heading", "success"])
            self.open_btn.set_visible(os.path.isdir(self._target))
        else:
            self.state.set_label(tr("bk_cancelled") if r["cancelled"] else
                                 tr("cld_fail", e="; ".join(err_text(e) for e in r["errors"][:2])))
            self.state.set_css_classes(["heading", "error" if not r["cancelled"] else "warning"])

    # ---- запуск CLI
    def _run(self, title, script, on_done, progress=True):
        if self.busy is not None:
            return
        self._lines = []
        self.open_btn.set_visible(False)
        self.prog.set_visible(progress)
        self.prog.set_fraction(0)
        self.prog.set_text("0%")
        self.stop.set_visible(True)
        self.state.set_label(title)
        self.state.set_css_classes(["heading"])
        job = Job(title=title, script=script, root=False, quiet=True, on_done=lambda j: self._finish(j, on_done))
        job.line_cb = self._line
        self.busy = job
        self.win.runner.submit(job)

    def _line(self, line):
        self._lines.append(line)
        if line.startswith("INFO "):
            self._inf = parse_info(line) or getattr(self, "_inf", None)
            return
        if line.startswith("PROGRESS "):
            try:
                p = int(line[9:])
            except ValueError:
                return
            self.prog.set_fraction(p / 100)
            self.prog.set_text(progress_text(p, getattr(self, "_inf", None)))

    def _finish(self, job, on_done):
        self.busy = None
        self._inf = None
        self.prog.set_visible(False)
        self.stop.set_visible(False)
        on_done(job, J.parse_output(self._lines))


# ============================================================ образы дисков в облаке
class CloudImageDialog(Adw.Window):
    """mode "up": отправить готовый образ в облако; mode "down": выбрать образ в облаке и скачать."""

    def __init__(self, parent, mode, path="", on_file=None):
        super().__init__(title=tr("cli_title_up" if mode == "up" else "cli_title_down"), transient_for=parent, modal=False)
        self.set_default_size(620, 640)
        self.parent_win = parent
        self.win = parent.win
        self.mode, self.path, self.on_file = mode, path, on_file
        self.busy = None
        self._lines = []
        self._pw = ""
        cfg = self.win._cfg.get("img_cloud") or {}
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["vw-root", "dlg-solid"])
        root.append(Adw.HeaderBar())
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=14, margin_start=16, margin_end=16)
        page.append(Gtk.Label(label=tr("cli_sub_up" if mode == "up" else "cli_sub_down"), xalign=0, wrap=True, css_classes=["dim-label"]))
        page.append(Gtk.Label(label=tr("cld_limit"), xalign=0, wrap=True, css_classes=["dim-label"]))
        if mode == "up":
            page.append(Gtk.Label(label=tr("cli_file", n=os.path.basename(path), s=self._size(path)), xalign=0, wrap=True,
                                  css_classes=["heading"]))
        ar = Gtk.Box(spacing=8)
        ar.append(Gtk.Label(label=tr("cld_acct"), xalign=0, hexpand=True))
        self.dd = Gtk.DropDown.new_from_strings([""])
        ar.append(self.dd)
        mg = Gtk.Button(label=tr("cld_manage"), css_classes=["btn-std"])
        mg.connect("clicked", lambda *_: AccountsDialog(self, self._reload).present())
        ar.append(mg)
        page.append(ar)
        self.none_lbl = Gtk.Label(label=tr("cld_none"), xalign=0, wrap=True, css_classes=["dim-label"])
        page.append(self.none_lbl)
        fr = Gtk.Box(spacing=8)
        fr.append(Gtk.Label(label=tr("cld_folder"), xalign=0, hexpand=True))
        self.folder = Gtk.Entry(text=cfg.get("folder") or appid.CLOUD_ROOT + "/Images", width_chars=26)
        fr.append(self.folder)
        page.append(fr)
        er = Gtk.Box(spacing=10)
        er.append(Gtk.Label(label=tr("cld_enc" if mode == "up" else "cli_enc_down"), xalign=0, hexpand=True, wrap=True))
        self.enc = Gtk.Switch(valign=Gtk.Align.CENTER, active=bool(cfg.get("encrypt", True)))
        self.enc.connect("notify::active", lambda *_: self._vis())
        er.append(self.enc)
        page.append(er)
        self.pw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.pw_box.append(Gtk.Label(label=tr("cli_pw_hint" if mode == "up" else "cli_pw_down"), xalign=0, wrap=True, css_classes=["dim-label"]))
        self.pw1 = Gtk.PasswordEntry(show_peek_icon=True)
        self.pw2 = Gtk.PasswordEntry(show_peek_icon=True)
        self.pw_box.append(Gtk.Label(label=tr("bk_pw1"), xalign=0, css_classes=["dim-label"]))
        self.pw_box.append(self.pw1)
        if mode == "up":
            self.pw_box.append(Gtk.Label(label=tr("bk_pw2"), xalign=0, css_classes=["dim-label"]))
            self.pw_box.append(self.pw2)
        page.append(self.pw_box)
        br = Gtk.Box(spacing=8, margin_top=4)
        self.go = Gtk.Button(label=tr("cli_go_up" if mode == "up" else "cli_go_list"), css_classes=["btn-accent"])
        self.go.connect("clicked", lambda *_: self._go())
        br.append(self.go)
        self.stop = Gtk.Button(label=tr("rd_stop"), css_classes=["btn-std"], visible=False)
        self.stop.connect("clicked", lambda *_: self.win.runner.cancel_current())
        br.append(self.stop)
        page.append(br)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.list)
        self.prog = Gtk.ProgressBar(show_text=True, visible=False, css_classes=["rc-progress"])
        page.append(self.prog)
        self.state = Gtk.Label(xalign=0, wrap=True, selectable=True, css_classes=["heading"])
        page.append(self.state)
        root.append(Gtk.ScrolledWindow(child=page, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.set_content(root)
        self.accts = []
        self._reload(cfg.get("account"))
        self.connect("close-request", lambda *_: self.busy is not None)

    @staticmethod
    def _size(p):
        from core.disk_model import human
        try:
            return human(os.path.getsize(p))
        except OSError:
            return "?"

    def _reload(self, select=None):
        self.accts = K.load_accounts()
        self.dd.set_model(Gtk.StringList.new([f"{a['label']} · {prov_name(a['kind'])}" for a in self.accts] or [tr("cld_none_short")]))
        ids = [a["id"] for a in self.accts]
        if select in ids:
            self.dd.set_selected(ids.index(select))
        self._vis()

    def _vis(self):
        self.none_lbl.set_visible(not self.accts)
        self.pw_box.set_visible(self.enc.get_active())

    def _say(self, text, cls="heading"):
        self.state.set_label(text)
        self.state.set_css_classes([cls] if cls == "heading" else ["heading", cls])

    def _cloud(self):
        """(словарь настроек, пароль) или (None, текст ошибки)."""
        if not self.accts:
            return None, tr("cld_bad_account")
        from core import cloud_images as CI
        try:
            c = CI.make(self.accts[self.dd.get_selected()]["id"], self.folder.get_text(), self.enc.get_active())
        except K.CloudError:
            return None, tr("cld_bad_folder")
        pw = self.pw1.get_text() if self.enc.get_active() else ""
        if self.enc.get_active():
            if not pw:
                return None, tr("bk_bad_pw_empty")
            if self.mode == "up" and pw != self.pw2.get_text():
                return None, tr("bk_bad_pw_mismatch")
        from core import settings_logic
        self.win._cfg["img_cloud"] = {"account": c["account"], "folder": c["folder"], "encrypt": c["encrypt"]}
        settings_logic.save(self.win._cfg)
        return c, pw

    def _args(self, c, pw, **extra):
        a = {"cloud": c, **extra}
        if pw:
            a["pwfile"] = J.write_pwfile(pw)
        return a

    def _go(self):
        if self.busy is not None:
            return
        c, pw = self._cloud()
        if c is None:
            return self._say(pw, "error")
        self._pw = pw
        if self.mode == "up":
            self._run(tr("cli_running_up"), J.cli_script("cloud-image-up", self._args(c, pw, path=self.path)), self._uploaded, True)
        else:
            self._c = c
            self._run(tr("cld_r_load"), J.cli_script("cloud-image-list", self._args(c, pw)), self._listed, False)

    def _uploaded(self, r):
        if r["rc"] == "0":
            self._say(tr("cli_done_up"), "success")
        else:
            self._fail(r)

    def _fail(self, r):
        self._say(tr("bk_cancelled") if r["cancelled"] else tr("cld_fail", e="; ".join(err_text(e) for e in r["errors"][:2]) or "?"),
                  "warning" if r["cancelled"] else "error")

    def _listed(self, r):
        c0 = self.list.get_first_child()
        while c0:
            n = c0.get_next_sibling()
            self.list.remove(c0)
            c0 = n
        if r["rc"] != "0":
            return self._fail(r)
        items = []
        for ln in self._lines:
            if ln.startswith("IMG "):
                parts = ln[4:].split(" ", 1)
                if len(parts) == 2 and parts[0].isdigit():
                    items.append((parts[1].strip(), int(parts[0])))
        if not items:
            return self._say(tr("cli_empty"))
        self._say("")
        from core.disk_model import human
        for name, size in items:
            row = Gtk.Box(spacing=8, css_classes=["ui-card"])
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            v.append(Gtk.Label(label=name, xalign=0, css_classes=["heading"], ellipsize=3))
            v.append(Gtk.Label(label=human(size), xalign=0, css_classes=["dim-label"]))
            row.append(v)
            b = Gtk.Button(label=tr("cli_download"), css_classes=["btn-accent"], valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda *_b, n=name, s=size: self._download(n, s))
            row.append(b)
            self.list.append(row)

    def _download(self, name, size):
        if self.busy is not None:
            return
        from .backup_dialogs import _pick_folder

        def go(folder):
            import shutil
            try:
                free = shutil.disk_usage(folder).free
            except OSError:
                free = 0
            if size and free < size:
                from core.disk_model import human
                return self._say(tr("cli_no_space", need=human(size), have=human(free)), "error")
            if os.path.exists(os.path.join(folder, name)):
                return self._say(tr("cli_exists", n=name), "error")
            self._got = os.path.join(folder, name)
            self._run(tr("cli_running_down"), J.cli_script("cloud-image-down", self._args(self._c, self._pw, name=name, dest=folder)),
                      self._downloaded, True)
        _pick_folder(self, tr("cli_pick"), os.path.expanduser("~"), go)

    def _downloaded(self, r):
        if r["rc"] != "0":
            return self._fail(r)
        self._say(tr("cli_done_down", p=self._got), "success")
        if self.on_file:
            self.on_file(self._got)

    def _run(self, title, script, on_done, progress):
        self._lines = []
        self.prog.set_visible(progress)
        self.prog.set_fraction(0)
        self.prog.set_text("0%")
        self.stop.set_visible(True)
        self.go.set_sensitive(False)
        self._say(title)
        job = Job(title=title, script=script, root=False, quiet=True, on_done=lambda j: self._finish(on_done))
        job.line_cb = self._line
        self.busy = job
        self.win.runner.submit(job)

    def _line(self, line):
        self._lines.append(line)
        if line.startswith("INFO "):
            self._inf = parse_info(line) or getattr(self, "_inf", None)
            return
        if line.startswith("PROGRESS "):
            try:
                p = int(line[9:])
            except ValueError:
                return
            self.prog.set_fraction(p / 100)
            self.prog.set_text(progress_text(p, getattr(self, "_inf", None), files=False))

    def _finish(self, on_done):
        self.busy = None
        self._inf = None
        self.prog.set_visible(False)
        self.stop.set_visible(False)
        self.go.set_sensitive(True)
        on_done(J.parse_output(self._lines))
