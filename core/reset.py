# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сброс программы в состояние «только что установили» (без GTK).

Удаляются только собственные папки программы (настройки, задания, запомненные пароли, вход в облако, журналы, кэш) и таймеры расписаний.
Сами резервные копии, образы и любые файлы пользователя не затрагиваются.
"""
from __future__ import annotations

import os
import shutil
from typing import Callable, List

from . import appid
from . import backup_jobs as J
from . import schedule


def targets() -> List[str]:
    return [p for p in (appid.config_dir(), appid.state_dir(), appid.cache_dir()) if os.path.lexists(p)]


def _safe(path: str) -> bool:
    """Только папки с именем программы внутри обычных каталогов настроек: ничего постороннего удалить нельзя."""
    return os.path.basename(path.rstrip("/")) == appid.NAME and os.path.dirname(path.rstrip("/")) not in ("", "/")


def reset(jobs_path: str = J.PATH, dirs: List[str] = None, remove_timer: Callable = schedule.remove) -> List[str]:
    """Возвращает список строк о том, что не удалось (пусто - всё сделано)."""
    problems: List[str] = []
    try:
        jobs = J.load(jobs_path)
    except Exception:           # noqa: BLE001
        jobs = []
    for j in jobs:
        jid = j.get("id") if isinstance(j, dict) else None
        if jid:
            try:
                remove_timer(jid)
            except Exception as e:      # noqa: BLE001
                problems.append(f"timer {jid}: {e}")
    for d in (targets() if dirs is None else dirs):
        if not _safe(d):
            problems.append(f"skip {d}")
            continue
        try:
            if os.path.islink(d):
                os.unlink(d)
            else:
                shutil.rmtree(d)
        except OSError as e:
            problems.append(f"{d}: {e}")
    return problems
