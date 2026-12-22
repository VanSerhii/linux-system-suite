# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Общий «хозяин» отдельных окон (проверка диска, открытие копии диска): они не привязаны к одной вкладке."""
from __future__ import annotations

from gi.repository import Adw

from .i18n import tr


class WinHost:
    def __init__(self, win):
        self.win = win
        self._sw = None
        self._mw = None
        self._iw = None

    def _info(self, text, title=None):
        d = Adw.MessageDialog.new(self.win, title, text)
        d.add_response("ok", tr("ok"))
        d.present()

    def open_surface(self):
        """Окно проверки диска (отдельное, в стиле утилит вроде Victoria)."""
        if self._sw is None:
            from .surface_win import SurfaceWindow
            self._sw = SurfaceWindow(self)
        self._sw.present()

    def open_mount(self, path=""):
        """Окно «Открыть копию диска»."""
        if self._mw is None:
            from .imgmount_win import ImageMountWindow
            self._mw = ImageMountWindow(self, path)
        elif path:
            self._mw.use(path)
        self._mw.present()

    def open_imagetools(self, mode="create", source=""):
        """Окно «Образы и клонирование» (создать образ / восстановить / клонировать); source - диск, выбранный источником."""
        if self._iw is None:
            from .imagetools_win import ImageToolsWindow
            self._iw = ImageToolsWindow(self, mode)
        else:
            self._iw.show_mode(mode)
        if source:
            self._iw.preselect(source)
        self._iw.present()

    def use_image(self, path, size):
        """Файл-образ как источник для поиска удалённых файлов (вкладка «Восстановление»)."""
        rec = self.win.tab("tab_rec")
        page = getattr(rec, "_disk_page", None)
        if page is not None:
            page.use_image(path, size)
        self.win.goto("tab_rec")


def get_host(win) -> WinHost:
    h = getattr(win, "_winhost", None)
    if h is None:
        h = win._winhost = WinHost(win)
    return h
