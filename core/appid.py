# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Имя программы и её папки. Всё, что зависит от названия, берётся отсюда, чтобы переименование делалось в одном месте.
При первом запуске после смены названия старые папки (~/.config, ~/.local/state, ~/.cache) переносятся на новое место:
настройки, задания копирования, пароли, облачный вход и журналы остаются у пользователя."""
from __future__ import annotations

import os

NAME = "linux-system-suite"              # имя пакета, команды и папок
OLD_NAMES = ("ubuntu-system-suite",)     # прежние имена: их данные переносятся
DISPLAY = "Linux System Suite"
APP_ID = "io.github.vanserhii.SystemSuite"
CLOUD_ROOT = "LinuxSystemSuite"           # папка в облаке по умолчанию для НОВЫХ заданий (у старых хранится прежняя)
AUTHOR = "VanSerhii"
LICENSE = "GPL-3.0"
GITHUB_USER = "VanSerhii"
GITHUB_URL = "https://github.com/VanSerhii"            # профиль автора; ссылка на конкретный релиз появится после первого релиза
REPO = "VanSerhii/linux-system-suite"              # репозиторий, где публикуются релизы (.deb)
BACKUP_ROOT = "/var/backups/" + NAME
OLD_BACKUP_ROOTS = ("/var/backups/ubuntu-system-suite",)


def _version() -> str:
    """Версия программы: файл core/VERSION кладёт сборка пакета; в исходниках его нет."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION"), encoding="utf-8") as fh:
            return fh.read().strip() or "dev"
    except OSError:
        return "dev"


VERSION = _version()


def _base(kind: str) -> str:
    env, rel = {"config": ("XDG_CONFIG_HOME", ".config"), "state": ("XDG_STATE_HOME", ".local/state"),
                "cache": ("XDG_CACHE_HOME", ".cache")}[kind]
    return os.environ.get(env) or os.path.join(os.path.expanduser("~"), rel)


def config_dir() -> str:
    return os.path.join(_base("config"), NAME)


def state_dir() -> str:
    return os.path.join(_base("state"), NAME)


def cache_dir() -> str:
    return os.path.join(_base("cache"), NAME)


def _merge(old: str, new: str) -> None:
    """Переносит содержимое old в new, ничего не перезаписывая; пустую old удаляет."""
    os.makedirs(new, exist_ok=True)
    for n in os.listdir(old):
        a, b = os.path.join(old, n), os.path.join(new, n)
        if not os.path.lexists(b):
            os.rename(a, b)
        elif os.path.isdir(a) and not os.path.islink(a) and os.path.isdir(b):
            _merge(a, b)
    try:
        os.rmdir(old)
    except OSError:
        pass                                  # остались файлы с совпавшими именами: у пользователя ничего не теряется


def migrate() -> int:
    """Переносит данные со старых имён. Безопасно вызывать сколько угодно раз. Возвращает число перенесённых папок."""
    moved = 0
    for kind in ("config", "state", "cache"):
        for old_name in OLD_NAMES:
            old = os.path.join(_base(kind), old_name)
            new = os.path.join(_base(kind), NAME)
            try:
                if os.path.isdir(old) and not os.path.islink(old):
                    if os.path.exists(new):
                        _merge(old, new)
                    else:
                        os.rename(old, new)
                    moved += 1
            except OSError:
                continue
    return moved


migrate()
