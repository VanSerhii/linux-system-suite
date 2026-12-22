#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
import os
import sys

# Сразу после входа в систему служба порталов (xdg-desktop-portal) иногда отвечает не сразу, и GTK ждёт ответ по 25 секунд
# на каждый запрос (в журнале: «Cannot get portal ... Истекло время ожидания»): окно появлялось через 78 секунд.
# Программе порталы не нужны (она не в песочнице), поэтому не ждём их. Задайте GDK_DEBUG=portals, чтобы вернуть прежнее поведение.
_dbg = os.environ.get("GDK_DEBUG", "")
if "portals" not in _dbg.replace("no-portals", ""):
    os.environ["GDK_DEBUG"] = (_dbg + ",no-portals").strip(",")

# Библиотека интерфейса (libadwaita) при старте синхронно запрашивает тему у службы порталов и тоже ждёт 25 с, если служба ещё не поднялась
# (так бывает сразу после выхода из системы и повторного входа). Тема у нас задана самой программой, поэтому этот запрос не нужен.
os.environ.setdefault("ADW_DISABLE_PORTAL", "1")

from app.main import main  # noqa: E402

sys.exit(main())
