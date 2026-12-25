#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
import os
import sys
import time

_T0 = time.time()  # начало загрузки программы (для startup.log)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402
from core import appid  # noqa: E402

from .autostart_tab import AutostartTab  # noqa: E402
from .cleaner_tab import CleanerTab  # noqa: E402
from .diskmgr_tab import DiskManagerTab  # noqa: E402
from .apps_tab import AppsTab  # noqa: E402
from .space_tab import SpaceTab  # noqa: E402
from .sysinfo_tab import SysInfoTab  # noqa: E402
from .backup_tab import BackupTab  # noqa: E402
from .health_tab import HealthTab  # noqa: E402
from .about_tab import AboutTab  # noqa: E402
from .help_tab import HelpTab  # noqa: E402
from .history_tab import HistoryTab  # noqa: E402
from .ram_tab import RamTab  # noqa: E402
from .recover_tab import RecoverTab  # noqa: E402
from .wizard_tab import WizardTab  # noqa: E402
from .window import SystemSuiteWindow, Tab, load_css  # noqa: E402


def _startup_log(text):
    """Строка в startup.log: за сколько секунд после запуска что произошло (для разбора медленного старта)."""
    try:
        d = appid.state_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "startup.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')} +{time.time() - _T0:6.2f} c  {text}\n")
    except OSError:
        pass


def _process_age():
    """Сколько секунд процессу было к началу main.py: большая цифра значит задержку ещё до загрузки программы."""
    try:
        with open("/proc/self/stat") as f:
            start = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/stat") as f:
            btime = next(int(x.split()[1]) for x in f if x.startswith("btime"))
        return _T0 - (btime + start / os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError, StopIteration, IndexError):
        return -1.0


def _refresh_timers_bg():
    """Исправление путей в таймерах копий - в фоне, окно не ждёт systemctl."""
    try:
        from core import backup_jobs, schedule
        fixed = schedule.refresh_all(backup_jobs.load())
        _startup_log(f"таймеры проверены, исправлено: {len(fixed)}")
    except Exception as e:
        _startup_log(f"таймеры: ошибка {e!r}")


def _tab(key, icon):
    return type("Tab_" + key, (Tab,), {"key": key, "icon": icon})


TABS = [
    "nav_overview",
    HealthTab,
    WizardTab,
    "nav_disks",
    SpaceTab,
    DiskManagerTab,
    BackupTab,
    RecoverTab,
    "nav_system",
    CleanerTab,
    AppsTab,
    AutostartTab,
    RamTab,
    HistoryTab,
    SysInfoTab,
    HelpTab,
    AboutTab,
]


def add_fallback_icons():
    """Запасные значки из app/icons: в новых темах (Ubuntu 26.04) нет старых emblem-*, speedometer и др., и вместо них
    показывались пустые заглушки. Тема системы главнее: наши значки берутся только там, где в теме значка нет."""
    try:
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons"))
    except Exception as e:                      # значки - украшение, запуск из-за них падать не должен
        _startup_log(f"запасные значки: ошибка {e!r}")


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=appid.APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_startup(self):
        _startup_log("do_startup: начало")
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        load_css()
        add_fallback_icons()
        _startup_log("do_startup: готово")

    def do_activate(self):
        _startup_log("do_activate: начало")
        win = self.props.active_window or SystemSuiteWindow(self, TABS)
        _startup_log("окно построено")
        from . import watchdog
        watchdog.start()
        win.present()
        _startup_log("окно показано")
        import threading
        threading.Thread(target=_refresh_timers_bg, daemon=True).start()


def main():
    from core import bugreport
    _startup_log(f"модули загружены (процесс запущен {_process_age():.1f} c назад)")
    bugreport.install_hooks()                    # необработанные ошибки пишутся в errors.log: их потом видно в отчёте
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
