# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Логика очистки, ядер, репозиториев, SMART и процессов: без GTK и без запуска команд."""
from __future__ import annotations

import os
import re
import shlex


# ------------------------------------------------------------------ SMART
def parse_smart(text: str):
    """-> (температура °C | None, здоровье SSD % | None) из вывода `smartctl -A`.

    NVMe: «Temperature: 35 Celsius», «Percentage Used: 3%» (здоровье = 100 - использовано).
    SATA: таблица атрибутов; температура берётся из RAW_VALUE (первое число),
    износ - из нормализованного VALUE атрибутов Wear_Leveling_Count / Media_Wearout_Indicator.
    """
    temp = wear = None
    for line in text.splitlines():
        low = line.lower().strip()
        m = re.match(r"^temperature:\s*(\d+)\s*celsius", low)
        if m:
            temp = int(m.group(1))
            continue
        m = re.match(r"^percentage used:\s*(\d+)\s*%", low)
        if m:
            wear = max(0, 100 - int(m.group(1)))
            continue
        cols = line.split()
        # ID# NAME FLAG VALUE WORST THRESH TYPE UPDATED WHEN_FAILED RAW...
        if len(cols) >= 10 and cols[0].isdigit():
            name = cols[1].lower()
            if name in ("temperature_celsius", "airflow_temperature_cel", "temperature_internal"):
                m = re.match(r"\d+", cols[9])
                if m and 0 < int(m.group()) < 120:
                    temp = int(m.group()) if temp is None or name == "temperature_celsius" else temp
            elif name in ("wear_leveling_count", "media_wearout_indicator", "ssd_life_left"):
                if cols[3].isdigit() and 0 <= int(cols[3]) <= 100:
                    wear = int(cols[3])
    return temp, wear


# ------------------------------------------------------------------- ядра
# любой пакет, привязанный к версии ядра: image, headers, modules, modules-extra, main-modules-zfs, tools, buildinfo, nvidia...
_KERNEL_RE = re.compile(r"^linux-(?:[a-z0-9.+_-]+?-)?(\d+\.\d+\.\d+-\d+)(?:-([a-z0-9]+(?:-[a-z0-9]+)*))?$")


def kernel_info(pkg: str):
    """-> (версия, flavor) для пакета конкретного ядра, иначе None (мета-пакеты тоже None)."""
    m = _KERNEL_RE.match(pkg)
    if not m:
        return None
    return m.group(1), m.group(2) or ""


def running_kernel_version(uname_r: str) -> str:
    """'6.8.0-45-generic' -> '6.8.0-45'."""
    m = re.match(r"^(\d+\.\d+\.\d+-\d+)", uname_r.strip())
    return m.group(1) if m else ""


def _vkey(v: str):
    return tuple(int(x) for x in re.split(r"[.-]", v))


def classify_kernels(installed, uname_r: str, keep_newest: bool = True):
    """installed: имена пакетов. -> список (пакет, статус) со статусами:
    active - запущено сейчас, newest - самое новое, old - можно удалить,
    meta - мета-пакет (не удаляется), other - не ядро."""
    cur = running_kernel_version(uname_r)
    versions = {kernel_info(p)[0] for p in installed if kernel_info(p)}
    newest = max(versions, key=_vkey) if versions else None
    out = []
    for p in sorted(installed):
        ki = kernel_info(p)
        if ki is None:
            out.append((p, "meta" if p.startswith("linux-") else "other"))
        elif ki[0] == cur:
            out.append((p, "active"))
        elif keep_newest and ki[0] == newest:
            out.append((p, "newest"))
        else:
            out.append((p, "old"))
    return out


def purge_command(pkgs):
    """apt purge только для старых версионных пакетов; иначе ValueError."""
    for p in pkgs:
        if not kernel_info(p):
            raise ValueError(f"Не пакет ядра: {p}")
    return ["apt-get", "purge", "-y", *pkgs]


# ----------------------------------------------------------- репозитории
PROTECTED_SOURCES = {"ubuntu.sources", "ubuntu.list", "official-package-repositories.list",
                     "debian.sources", "system.sources"}


def is_removable_source(fname: str) -> bool:
    """Можно ли удалять файл из /etc/apt/sources.list.d (только сторонние репозитории)."""
    if fname != os.path.basename(fname) or fname in PROTECTED_SOURCES:
        return False
    return fname.endswith((".list", ".sources")) and not fname.startswith(".")


def source_remove_command(fname: str):
    if not is_removable_source(fname):
        raise ValueError(f"Файл {fname} защищён или не является репозиторием")
    return ["rm", "-f", "--", "/etc/apt/sources.list.d/" + fname]


# --------------------------------------------------------------- остатки
def leftover_match(pkg_name: str, item: str) -> bool:
    """Имя элемента относится к пакету, если совпадает целое слово, а не подстрока."""
    short = pkg_name.split(".")[-1].lower()
    if len(short) < 3:
        return False
    tokens = [t for t in re.split(r"[^a-z0-9]+", item.lower()) if t]
    return short in tokens or item.lower() == short


def find_leftovers(pkg_name: str, bases):
    found = []
    for b in bases:
        if not os.path.isdir(b):
            continue
        for item in sorted(os.listdir(b)):
            if leftover_match(pkg_name, item):
                found.append(os.path.join(b, item))
    return found


def safe_leftover_targets(paths, allowed_bases):
    """Оставляет пути строго внутри разрешённых папок; символические ссылки не разыменовываются."""
    bases = [os.path.realpath(b) for b in allowed_bases]
    ok = []
    for p in paths:
        parent = os.path.realpath(os.path.dirname(p))
        if parent in bases and os.path.basename(p) not in ("", ".", ".."):
            ok.append(p)
    return ok


# ------------------------------------------------------------- процессы
def kill_command(pid, own_pid: int):
    """kill -TERM для обычного процесса; ошибка для PID 1, нашего и неверных значений."""
    try:
        n = int(pid)
    except (TypeError, ValueError):
        raise ValueError("PID должен быть числом")
    if n <= 1 or n == own_pid:
        raise ValueError("Этот процесс завершать нельзя")
    return ["kill", "-TERM", str(n)]


def shell_quote(s: str) -> str:
    return shlex.quote(s)
