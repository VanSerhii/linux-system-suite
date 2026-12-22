# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Главное окно: боковая панель, вкладки, очередь операций, строка статуса.

Каждая вкладка - объект с атрибутами `key` (ключ перевода заголовка), `icon`,
методами `build() -> Gtk.Widget` и `status() -> str` (текст строки статуса
именно этой вкладки; при переключении вкладок строка обновляется).
"""
from __future__ import annotations

import os
import sys
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from core import actionlog, appid, opsstate, schedule, settings_logic, widget_ctl  # noqa: E402
from . import bugreport_dialog, cloud_text, deps_dialog, i18n  # noqa: E402
from .i18n import tr  # noqa: E402
from .runner import CANCELLED, DONE, FAILED, QUEUED, RUNNING, Job, Runner  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def load_css():
    prov = Gtk.CssProvider()
    path = os.path.join(HERE, "style.css")
    with open(path, "rb") as f:
        data = f.read()
    prov.load_from_data(data)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_USER)


def _slow_log(text):
    try:
        d = appid.state_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "startup.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')}  {text}\n")
    except OSError:
        pass


class Tab:
    """Базовая вкладка. Наследники переопределяют build()."""
    key = "tab_uninst"
    icon = "applications-system-symbolic"

    def __init__(self, win):
        self.win = win

    def build(self) -> Gtk.Widget:
        self._empty = Gtk.Label(label=tr("empty_tab"), css_classes=["empty-state"], vexpand=True)
        return self._empty

    def retranslate(self):
        if getattr(self, "_empty", None) is not None:
            self._empty.set_label(tr("empty_tab"))

    def status(self) -> str:
        return ""

    def on_disks_changed(self):
        """Диск подключили/отключили - вкладки с дисками обновляют список (по умолчанию ничего)."""


# старые ключи вкладок, ставшие подразделами других вкладок
TAB_ALIASES = {"tab_kern": ("tab_uninst", "kernels"), "tab_disk": ("tab_space", "analyze"),
               "tab_large": ("tab_space", "large"), "tab_dups": ("tab_space", "dups")}


class SystemSuiteWindow(Adw.ApplicationWindow):
    def __init__(self, app, tab_classes):
        super().__init__(application=app, title=tr("title"))
        self._cfg = settings_logic.load()
        saved_lang = settings_logic.saved_choice(self._cfg, "lang", i18n.LANG_NAMES)
        if saved_lang:                        # язык, выбранный пользователем, важнее языка системы
            i18n.set_lang(saved_lang)
            self.set_title(tr("title"))
        self._normal = settings_logic.normal_size(self._cfg, self._screen_size())
        self.set_default_size(*self._normal)
        if self._cfg.get("maximized", True):
            self.maximize()                   # открываться на весь экран
        self.connect("notify::maximized", self._on_maximized)
        self.add_css_class("app-win")
        self.log_path = os.path.join(appid.state_dir(), "jobs.log")
        self.runner = Runner(dispatch=self._dispatch, on_state=self._on_job_state,
                             on_line=self._on_job_line, log_path=self.log_path)
        self._tab_classes = tab_classes
        self._tabs = []
        self._rows = {}
        self._jobs = {}                  # все операции текущей очереди (id -> Job)
        self._batch = set()              # операции этой пачки: «операция 2 из 3»
        self._fin = set()               # завершённые операции этой пачки
        self._ops_t = 0.0
        self._build_ui()
        saved_tab = settings_logic.saved_choice(self._cfg, "tab", [t.key for t in self._tabs])
        if saved_tab:                         # открыться там, где закончили в прошлый раз
            self.goto(saved_tab)
        self._force_close = False
        self._close_dlg = None
        GLib.timeout_add(1200, self.refresh_deps_banner)
        threading.Thread(target=self._widget_sync, daemon=True).start()
        GLib.timeout_add_seconds(30, self.refresh_deps_banner)      # заодно ловим удалённое во время работы
        self.connect("close-request", self._on_close)
        self._start_disk_watch()
        if self._cfg.get("welcomed"):
            GLib.timeout_add(2500, deps_dialog.check_on_start, self)
        else:                                 # первый запуск: сначала приветствие, потом предложение установить компоненты
            GLib.timeout_add(700, self._show_welcome)

    def _show_welcome(self):
        from . import welcome

        def done():
            self._cfg["welcomed"] = True
            settings_logic.save(self._cfg)
            GLib.timeout_add(500, deps_dialog.check_on_start, self)
        welcome.show(self, done)
        return False

    @staticmethod
    def _screen_size():
        try:
            mons = Gdk.Display.get_default().get_monitors()
            g = mons.get_item(0).get_geometry()
            return g.width, g.height
        except Exception:               # noqa: BLE001
            return 0, 0

    def _on_maximized(self, *_a):
        """Кнопка «Развернуть» возвращает обычный размер окна, а не остаётся «почти на весь экран»."""
        mx = self.is_maximized()
        self._cfg["maximized"] = mx
        settings_logic.save(self._cfg)
        if not mx:
            GLib.idle_add(lambda: self.set_default_size(*self._normal) or False)

    def _save_settings(self):
        if getattr(self, "_no_save", False):
            return                               # после сброса программы настройки заново не пишем
        cur = self.nav.get_selected_row()
        if cur is not None and getattr(cur, "_tab", None) is not None:
            self._cfg["tab"] = cur._tab.key
        if not self.is_maximized():
            w, h = self.get_width(), self.get_height()
            if w > 0 and h > 0:
                self._cfg["w"], self._cfg["h"] = w, h
                self._normal = (w, h)
        settings_logic.save(self._cfg)

    def _on_close(self, _w):
        """Пока идёт операция, закрытие требует подтверждения; иначе закрываем забытые диалоги и выходим."""
        if not self._force_close and self._ask_close_while_busy():
            return True
        self._save_settings()
        for w in list(Gtk.Window.list_toplevels()):
            if w is not self:
                try:
                    w.destroy()
                except Exception:           # noqa: BLE001
                    pass
        return False

    def _widget_sync(self):
        """После обновления программы обновляем и файлы виджета верхней панели (если он установлен)."""
        try:
            res = widget_ctl.refresh_after_update(i18n.get_lang(), os.path.expanduser("~"))
            if res:         # файлы обновились: сразу (загрузчик) или после повторного входа (старая установка)
                GLib.idle_add(self.set_status, tr("dep_gnome_updated" if res == "hot" else "dep_gnome_relogin"))
        except Exception:               # noqa: BLE001
            pass

    def refresh_deps_banner(self):
        """Полоса сверху, пока не хватает нужных компонентов (удалили пакет, не установили и т.п.). Проверка недорогая."""
        from core import deps_logic as D
        need = D.need_attention()
        self.deps_banner.set_title(tr("dep_banner", n=len(need)))
        self.deps_banner.set_revealed(bool(need))
        return True

    def _ask_close_while_busy(self) -> bool:
        """True, если идёт операция и закрытие отложено до ответа пользователя."""
        cur, queued = self.runner.current(), self.runner.pending()
        if cur is None and not queued:
            return False
        if self._close_dlg is not None:
            return True
        title = cur.title if cur is not None else queued[0].title
        body = tr("close_busy_body", t=title)
        if queued and cur is not None:
            body += "\n" + tr("close_busy_queue", n=len(queued))
        if cur is not None and cur.root:
            body += "\n" + tr("close_busy_root")
        d = Adw.MessageDialog.new(self, tr("close_busy_title"), body)
        d.add_response("wait", tr("close_wait"))
        d.add_response("stop", tr("close_stop"))
        d.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("wait")
        d.set_close_response("wait")
        self._close_dlg = d

        def resp(_d, r):
            self._close_dlg = None
            if r == "stop":
                self.runner.cancel_pending()
                self.runner.cancel_current()
                self._finish_close(0)
        d.connect("response", resp)
        d.present()
        return True

    def _finish_close(self, waited_ms):
        """Ждём, пока остановленная команда завершится (до 10 секунд), и закрываем окно."""
        if not self.runner.idle.is_set() and waited_ms < 10000:
            GLib.timeout_add(250, self._finish_close, waited_ms + 250)
            return False
        self._force_close = True
        self.close()
        return False

    @staticmethod
    def _dispatch(func, *args):
        """Вызвать func в главном потоке GTK."""
        def call():
            func(*args)
            return False
        GLib.idle_add(call)

    # --- сборка ---
    def _build_ui(self):
        root = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.lang_dd = Gtk.DropDown.new_from_strings(list(i18n.LANG_NAMES.values()))
        self.lang_dd.set_selected(list(i18n.LANG_NAMES).index(i18n.get_lang()))
        self.lang_dd.connect("notify::selected", self._on_lang)
        header.pack_end(self.lang_dd)
        self.queue_btn = Gtk.MenuButton(tooltip_text=tr("queue"))
        qb = Gtk.Box(spacing=6)
        qb.append(Gtk.Image(icon_name="view-list-symbolic"))
        self.queue_cnt = Gtk.Label(visible=False, css_classes=["queue-cnt"])
        qb.append(self.queue_cnt)
        self.queue_btn.set_child(qb)
        self.queue_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=420,
                                 margin_top=12, margin_bottom=12, margin_start=14, margin_end=14)
        qh = Gtk.Box(spacing=8)
        self.queue_title = Gtk.Label(label=tr("queue"), xalign=0, hexpand=True, css_classes=["heading"])
        self.queue_sum = Gtk.Label(xalign=1, css_classes=["queue-sum"])
        qh.append(self.queue_title)
        qh.append(self.queue_sum)
        self.queue_box.append(qh)
        self.queue_empty = Gtk.Label(label=tr("queue_empty"), xalign=0, wrap=True, css_classes=["dim-label"])
        self.queue_box.append(self.queue_empty)
        pop = Gtk.Popover(child=self.queue_box)
        self.queue_btn.set_popover(pop)
        header.pack_end(self.queue_btn)
        self.help_btn = Gtk.Button(icon_name="help-about-symbolic", tooltip_text=tr("help_here"))
        self.help_btn.connect("clicked", lambda _b: self.open_help_here())
        header.pack_end(self.help_btn)
        sc = Gtk.ShortcutController()
        sc.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string("F1"),
                                     action=Gtk.CallbackAction.new(lambda *_a: self.open_help_here() or True)))
        self.add_controller(sc)
        self.bug_btn = Gtk.Button(icon_name="dialog-warning-symbolic", tooltip_text=tr("bug_btn"))
        self.bug_btn.connect("clicked", lambda _b: bugreport_dialog.show(self))
        header.pack_end(self.bug_btn)
        self.deps_btn = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text=tr("dep_title"))
        self.deps_btn.connect("clicked", lambda _b: deps_dialog.show(self))
        header.pack_end(self.deps_btn)
        self.view_btn = Gtk.MenuButton(icon_name="preferences-desktop-display-symbolic", tooltip_text=tr("win_view"))
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=380, margin_top=12,
                       margin_bottom=12, margin_start=14, margin_end=14)
        vbox.append(Gtk.Label(label=tr("win_view"), xalign=0, css_classes=["heading"]))
        vbox.append(Gtk.Label(label=tr("win_pad"), xalign=0, wrap=True))
        pad = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 160, 5)
        pad.set_value(settings_logic.clamp_pad(self._cfg.get("bottom_pad", 0)))
        pad.set_draw_value(True)
        pad.connect("value-changed", self._on_pad)
        vbox.append(pad)
        vbox.append(Gtk.Label(label=tr("win_pad_hint"), xalign=0, wrap=True, css_classes=["dim-label"]))
        reset = Gtk.Button(label=tr("win_reset"), css_classes=["btn-std"], halign=Gtk.Align.START)
        reset.connect("clicked", self._on_reset_size)
        vbox.append(reset)
        self.view_btn.set_popover(Gtk.Popover(child=vbox))
        header.pack_end(self.view_btn)
        root.add_top_bar(header)
        self.deps_banner = Adw.Banner(title="", button_label=tr("dep_banner_fix"), revealed=False)
        self.deps_banner.connect("button-clicked", lambda _b: deps_dialog.show(self))
        root.add_top_bar(self.deps_banner)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.nav = Gtk.ListBox(css_classes=["nav-list"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.nav.connect("row-selected", self._on_nav)
        side = Gtk.ScrolledWindow(css_classes=["side-panel"], width_request=300,
                                  hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.nav)
        body.append(side)
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)
        body.append(self.stack)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_margin_bottom(settings_logic.clamp_pad(self._cfg.get("bottom_pad", 0)))   # место под док, закрывающий низ окна
        self._outer = outer
        outer.append(body)
        body.set_vexpand(True)
        self.status_lbl = Gtk.Label(xalign=0, css_classes=["status-bar"], margin_start=18,
                                    margin_top=4, margin_bottom=4, label=tr("status_ready"))
        outer.append(self.status_lbl)
        root.set_content(outer)
        self.set_content(root)
        self._fill_tabs()

    def _on_pad(self, scale):
        v = settings_logic.clamp_pad(scale.get_value())
        self._outer.set_margin_bottom(v)
        self._cfg["bottom_pad"] = v
        settings_logic.save(self._cfg)

    def _on_reset_size(self, *_a):
        self._cfg.pop("w", None)
        self._cfg.pop("h", None)
        self._normal = settings_logic.normal_size({}, self._screen_size())
        if self.is_maximized():
            self.unmaximize()
        else:
            self.set_default_size(*self._normal)

    def _fill_tabs(self):
        first = None
        for cls in self._tab_classes:
            if isinstance(cls, str):                     # заголовок раздела боковой панели
                hrow = Gtk.ListBoxRow(selectable=False, activatable=False, css_classes=["nav-section"])
                hl = Gtk.Label(label=tr(cls), xalign=0, css_classes=["nav-section-lbl"],
                               margin_top=10, margin_bottom=2, margin_start=12)
                hrow.set_child(hl)
                hrow._lbl, hrow._tab, hrow._hdr = hl, None, cls
                self.nav.append(hrow)
                continue
            tab = cls(self)
            self._tabs.append(tab)
            row = Gtk.ListBoxRow()
            hb = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=10)
            hb.append(Gtk.Image(icon_name=tab.icon))
            lbl = Gtk.Label(label=tr(tab.key), xalign=0)
            hb.append(lbl)
            row.set_child(hb)
            row._lbl, row._tab, row._hdr = lbl, tab, None
            self.nav.append(row)
            first = first or row
            t0 = time.time()
            self.stack.add_named(tab.build(), tab.key)
            if time.time() - t0 > 0.25:                   # медленная вкладка попадает в startup.log - так ищут причину долгого старта
                _slow_log(f"вкладка {tab.key}: {time.time() - t0:.2f} c")
        self.nav.select_row(first)

    # --- слежение за подключением дисков ---
    def _start_disk_watch(self):
        self._disk_timer = 0
        self._monitors = []
        try:
            um = Gio.UnixMountMonitor.get()
            um.connect("mounts-changed", self._disks_event)
            vm = Gio.VolumeMonitor.get()
            for sig in ("mount-added", "mount-removed", "volume-added", "volume-removed",
                        "drive-connected", "drive-disconnected"):
                vm.connect(sig, self._disks_event)
            self._monitors = [um, vm]            # держим ссылки, иначе мониторы исчезнут
        except (GLib.Error, TypeError):
            pass

    def _disks_event(self, *_a):
        # события приходят пачками (диск, тома, монтирование) - собираем в одно обновление
        if self._disk_timer:
            GLib.source_remove(self._disk_timer)
        self._disk_timer = GLib.timeout_add(1200, self._disks_fire)

    def _disks_fire(self):
        self._disk_timer = 0
        for t in self._tabs:
            try:
                t.on_disks_changed()
            except Exception as ex:           # noqa: BLE001 - одна вкладка не должна ломать остальные
                print(f"[disks] {t.key}: {ex}", file=sys.stderr)
        return False

    def open_help_here(self):
        """«Что это?»: открыть статью справки о том разделе, в котором пользователь сейчас."""
        from core import helpdata
        cur = self.nav.get_selected_row()
        t = getattr(cur, "_tab", None) if cur is not None else None
        key = t.key if t is not None else ""
        tid = helpdata.topic_for(key, getattr(t, "_cur", "") if t is not None else "")
        self.goto("tab_help")
        help_tab = self.tab("tab_help")
        if help_tab is not None and hasattr(help_tab, "open_topic"):
            help_tab.open_topic(tid)

    def tab(self, key):
        """Вкладка по ключу; для бывших вкладок, ставших подразделами, - сам подраздел."""
        t = next((t for t in self._tabs if t.key == key), None)
        if t is None and key in TAB_ALIASES:
            parent, sub = TAB_ALIASES[key]
            p = self.tab(parent)
            t = getattr(p, "sections", {}).get(sub) if p else None
        return t

    def goto(self, key):
        """Переключиться на вкладку по ключу (ключ может быть псевдонимом «вкладка:подраздел»)."""
        alias = TAB_ALIASES.get(key)
        if alias:
            key, sub = alias
            t = self.tab(key)
            if t is not None and hasattr(t, "show_section"):
                t.show_section(sub)
        i = 0
        row = self.nav.get_row_at_index(0)
        while row is not None:
            if row._tab is not None and row._tab.key == key:
                self.nav.select_row(row)
                return
            i += 1
            row = self.nav.get_row_at_index(i)

    # --- события ---
    def _on_nav(self, _lb, row):
        if row is None or row._tab is None:
            return
        self.stack.set_visible_child_name(row._tab.key)
        self.set_status(row._tab.status() or tr("status_ready"))

    def _on_lang(self, dd, _p):
        code = list(i18n.LANG_NAMES)[dd.get_selected()]
        i18n.set_lang(code)
        self._cfg["lang"] = code
        settings_logic.save(self._cfg)
        try:
            widget_ctl.set_language(code)                  # тексты виджета верхней панели тоже меняют язык
        except Exception:               # noqa: BLE001
            pass
        self.set_title(tr("title"))
        child = self.nav.get_row_at_index(0)
        i = 0
        while child is not None:
            child._lbl.set_label(tr(child._hdr or child._tab.key))
            i += 1
            child = self.nav.get_row_at_index(i)
        self.queue_btn.set_tooltip_text(tr("queue"))
        self.deps_btn.set_tooltip_text(tr("dep_title"))
        self.bug_btn.set_tooltip_text(tr("bug_btn"))
        self.deps_banner.set_button_label(tr("dep_banner_fix"))
        self.refresh_deps_banner()
        self.help_btn.set_tooltip_text(tr("help_here"))
        self.queue_empty.set_label(tr("queue_empty"))
        self.queue_title.set_label(tr("queue"))
        cur = self.nav.get_selected_row()
        self.set_status((cur._tab.status() if cur and cur._tab else "") or tr("status_ready"))
        # тексты внутри вкладок перестраиваются в самих вкладках (метод retranslate)
        for t in self._tabs:
            getattr(t, "retranslate", lambda: None)()

    def set_status(self, text: str):
        self.status_lbl.set_text(text)

    # --- очередь ---
    def run_job(self, title, script, ok_msg="", root=True, on_done=None, quiet=False) -> Job:
        return self.runner.submit(Job(title=title, script=script, ok_msg=ok_msg, root=root,
                                      on_done=on_done, quiet=quiet))

    def _on_job_line(self, job, line):
        cb = getattr(job, "line_cb", None)
        if cb:
            cb(line)
        if line.startswith("INFO "):
            inf = cloud_text.parse_info(line)
            if inf:
                job._inf = inf
                self._refresh_queue(job)
        elif line.startswith("PROGRESS "):
            try:
                pct = int(line[9:])
            except ValueError:
                return
            if pct != getattr(job, "_pct", -1):
                job._pct = pct
                self._refresh_queue(job)

    def _on_job_state(self, job: Job):
        self._jobs[id(job)] = job
        # состояние читаем в момент обработки: события «в очереди» и «выполняется» могут прийти уже после запуска, поэтому
        # операцию записываем в пачку при первом же событии, а завершённой считаем один раз
        if id(job) not in self._batch and job.state in (QUEUED, RUNNING):
            if len(self._fin) >= len(self._batch):             # прошлая пачка закончилась: считаем заново
                self._batch.clear()
                self._fin.clear()
            self._batch.add(id(job))
        elif job.state in (DONE, FAILED, CANCELLED) and id(job) in self._batch:
            self._fin.add(id(job))
        key = {RUNNING: "job_running", DONE: "job_done", FAILED: "job_failed",
               CANCELLED: "job_cancelled"}.get(job.state)
        if key:
            self.set_status(tr(key, t=job.title))
        if job.state == RUNNING:
            job._t0 = time.monotonic()
        elif job.state in (DONE, FAILED, CANCELLED):
            self._log_job(job)
        self._refresh_queue(job)
        if job.state in (DONE, FAILED, CANCELLED) and job.on_done:
            job.on_done(job)
        if job.state == FAILED and not job.quiet:
            text = "\n".join(job.tail[-15:]) or "?"
            if any("busy" in ln.lower() for ln in job.tail):
                text += "\n\n" + tr("busy_hint")
            d = Adw.MessageDialog.new(self, tr("err_title"), text)
            d.add_response("ok", "OK")
            d.present()

    def _log_job(self, job):
        """Каждое завершённое задание попадает в журнал; долгое - ещё и уведомление, если окно не в фокусе."""
        st = {DONE: "ok", FAILED: "fail", CANCELLED: "cancel"}[job.state]
        detail = ""
        if job.state == FAILED:
            detail = " ".join(x for x in (job.tail[-2:] if job.tail else []) if x)
        actionlog.add("job", job.title, st, detail)
        h = self.tab("tab_history")
        if h is not None and hasattr(h, "list"):
            h.refresh()
        took = time.monotonic() - getattr(job, "_t0", time.monotonic())
        if took > 8 and not self.is_active() and job.state in (DONE, FAILED):
            # временное уведомление: показывается и исчезает, не копится в списке и не рисует цифру на значке в доке
            threading.Thread(target=schedule.notify, args=(tr("notify_done" if job.state == DONE else "notify_failed"), job.title),
                             daemon=True).start()

    def _refresh_queue(self, job):
        """Строка операции в списке: название, состояние, процент, оставшиеся файлы и время; плюс счётчик «2 из 3» и файл для виджета."""
        row = self._rows.get(id(job))
        if row is None:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, css_classes=["queue-row"])
            title = Gtk.Label(xalign=0, wrap=True, css_classes=["heading"])
            status = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
            bar = Gtk.ProgressBar(visible=False, css_classes=["rc-progress"])
            for w in (title, status, bar):
                box.append(w)
            row = (box, title, status, bar)
            self._rows[id(job)] = row
            self.queue_empty.set_visible(False)
            self.queue_box.append(box)
        box, title, status, bar = row
        title.set_label(job.title)
        css = {RUNNING: "queue-running", FAILED: "queue-failed", DONE: "queue-done"}.get(job.state)
        for c in ("queue-running", "queue-failed", "queue-done"):
            box.remove_css_class(c)
        if css:
            box.add_css_class(css)
        pct = getattr(job, "_pct", -1)
        if job.state == RUNNING:
            text = tr("q_run")
            if pct >= 0:
                text += " · " + cloud_text.progress_text(pct, getattr(job, "_inf", None))
            bar.set_visible(pct >= 0)
            if pct >= 0:
                bar.set_fraction(pct / 100)
        else:
            text = {QUEUED: tr("q_wait"), DONE: tr("q_ok"), FAILED: tr("q_bad"), CANCELLED: tr("q_op_cancel")}.get(job.state, job.state)
            bar.set_visible(False)
        status.set_label(text)
        self._queue_summary()

    def _queue_summary(self):
        """Счётчик у кнопки очереди и файл состояния для виджета верхней панели."""
        active = [j for j in self._jobs.values() if j.state in (QUEUED, RUNNING)]
        run = next((j for j in active if j.state == RUNNING), None)
        total = len(self._batch)
        index = min(total, len(self._fin) + 1)
        if not active:
            self.queue_cnt.set_visible(False)
            self.queue_sum.set_label(tr("q_all_done", n=total) if total else "")
            self.queue_btn.set_tooltip_text(tr("queue"))
            if self._ops_t:
                self._ops_t = 0.0
                opsstate.write([])
            return
        pct = getattr(run, "_pct", -1) if run else -1
        txt = tr("q_of", i=index, n=total) + (f" · {pct}%" if pct >= 0 else "")
        self.queue_cnt.set_label(txt)
        self.queue_cnt.set_visible(True)
        self.queue_sum.set_label(txt)
        self.queue_btn.set_tooltip_text(f"{tr('queue')}: {txt}")
        now = time.monotonic()
        if now - self._ops_t < 1.0:
            return
        self._ops_t = now
        items = []
        for j in sorted(active, key=lambda x: x.state != RUNNING):
            inf = getattr(j, "_inf", None) or {}
            ft = inf.get("files_total", 0)
            items.append({"title": j.title, "state": j.state, "pct": getattr(j, "_pct", -1),
                          "left": (ft - inf.get("files", 0)) if ft > 1 else -1, "eta": inf.get("eta", -1),
                          "speed": inf.get("speed", 0)})
        opsstate.write(items, index, total)

    def confirm(self, text, on_yes, destructive=True):
        d = Adw.MessageDialog.new(self, tr("confirm_title"), text)
        d.add_response("no", tr("btn_cancel"))
        d.add_response("yes", tr("btn_run"))
        if destructive:
            d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("no")
        d.connect("response", lambda _d, r: on_yes() if r == "yes" else None)
        d.present()
