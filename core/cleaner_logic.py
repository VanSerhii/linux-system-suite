# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Очистка системы: поиск того, что можно удалить, и безопасные команды очистки (без GTK).

Правила безопасности:
- ничего не удаляется без явного подтверждения в интерфейсе (здесь только расчёт и команды);
- пути для удаления проверяются: только внутри домашней папки пользователя и только известные каталоги;
- имена пакетов и snap-ревизии проверяются регулярными выражениями до подстановки в команду.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from typing import Callable, List, Optional

_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.:-]*$")
_SNAP_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_REV_RE = re.compile(r"^[0-9]+$")
SNAP_DIR = "/var/lib/snapd/snaps"
APT_ARCHIVES = "/var/cache/apt/archives"
JOURNAL_KEEP_DAYS = 14


@dataclass
class Scan:
    """Результат проверки одной категории."""
    size: int = 0                       # байт, которые освободятся (для журналов - верхняя оценка)
    count: int = 0                      # сколько объектов (файлов, пакетов, версий)
    items: List[str] = field(default_factory=list)   # что именно (для окна подтверждения)
    ok: bool = True                     # False - проверить не удалось
    error: str = ""
    extra: dict = field(default_factory=dict)         # данные для команды очистки (например, ревизии snap)

    @property
    def empty(self) -> bool:
        return self.ok and self.count == 0 and self.size == 0


# ---------------------------------------------------------------- размеры файлов
def dir_stats(path: str):
    """(байт, файлов) внутри каталога. Символические ссылки не разворачиваются, ошибки доступа пропускаются."""
    total = files = 0
    if not os.path.isdir(path) or os.path.islink(path):
        return 0, 0
    for root, dirs, names in os.walk(path, followlinks=False):
        for n in names:
            fp = os.path.join(root, n)
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            total += st.st_blocks * 512 if hasattr(st, "st_blocks") else st.st_size
            files += 1
    return total, files


# ---------------------------------------------------------------- разбор вывода команд
def parse_autoremove(text: str) -> List[str]:
    """Пакеты из `apt-get -s autoremove` (строки вида `Remv имя [версия]`)."""
    out = []
    for ln in text.splitlines():
        m = re.match(r"^Remv\s+(\S+)", ln)
        if m and _PKG_RE.match(m.group(1)):
            out.append(m.group(1))
    return out


def parse_installed_sizes(text: str) -> dict:
    """`dpkg-query -W -f='${Package} ${Installed-Size}\\n'` -> {пакет: байт} (Installed-Size в КиБ)."""
    out = {}
    for ln in text.splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].isdigit():
            out[parts[0]] = int(parts[1]) * 1024
    return out


def parse_snap_disabled(text: str):
    """[(имя, ревизия)] отключённых версий из `snap list --all`."""
    out = []
    for ln in text.splitlines()[1:]:
        cols = ln.split()
        # Name Version Rev Tracking Publisher Notes
        if len(cols) >= 6 and "disabled" in cols[-1].split(",") and _SNAP_RE.match(cols[0]) and _REV_RE.match(cols[2]):
            out.append((cols[0], cols[2]))
    return out


def parse_journal_usage(text: str) -> int:
    """`journalctl --disk-usage`: «... take up 1.2G in the file system» -> байты (0, если не распознано)."""
    m = re.search(r"take up\s+([\d.,]+)\s*([KMGT]?)(?:i?B)?", text)
    if not m:
        return 0
    num = float(m.group(1).replace(",", "."))
    mult = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)]
    return int(num * mult)


# ---------------------------------------------------------------- проверка категорий
def _run(cmd, timeout=60) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "LC_ALL": "C"})
        return r.stdout + (("\n" + r.stderr) if r.returncode and r.stderr else "")
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(str(e)) from e


def scan_apt_cache(archives: str = APT_ARCHIVES) -> Scan:
    size = count = 0
    items = []
    try:
        for n in sorted(os.listdir(archives)):
            if n.endswith(".deb"):
                fp = os.path.join(archives, n)
                try:
                    size += os.stat(fp).st_size
                except OSError:
                    continue
                count += 1
                items.append(n)
    except OSError as e:
        return Scan(ok=False, error=str(e))
    return Scan(size=size, count=count, items=items)


def scan_thumbnails(home: str) -> Scan:
    size = count = 0
    for d in (os.path.join(home, ".cache", "thumbnails"), os.path.join(home, ".thumbnails")):
        s, c = dir_stats(d)
        size += s
        count += c
    return Scan(size=size, count=count, items=[])


# Папки в ~/.cache, которые не трогаем: не кэш, а индексы и ключи (их пересоздание долгое или нежелательное)
KEEP_CACHE = frozenset({"thumbnails", "tracker", "tracker3", "doc", "keyring", "gnome-keyring", "ssh", "gnupg", "gvfs"})


def app_cache_dirs(home: str) -> list:
    """Папки программ внутри ~/.cache, которые можно очищать: [(имя, полный путь)]. Ссылки и точки монтирования пропускаются."""
    base = os.path.join(home, ".cache")
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for n in names:
        fp = os.path.join(base, n)
        if n in KEEP_CACHE or n.startswith(".") or os.path.islink(fp) or not os.path.isdir(fp) or os.path.ismount(fp):
            continue
        out.append((n, fp))
    return out


def scan_app_cache(home: str) -> Scan:
    """Кэш программ (браузеры, pip, шейдеры и т. п.): всё, что лежит в ~/.cache, кроме миниатюр и служебных папок."""
    size = count = 0
    rows = []
    for n, fp in app_cache_dirs(home):
        s, c = dir_stats(fp)
        if c or s:
            rows.append((s, n))
            size += s
            count += c
    rows.sort(reverse=True)
    from .units import human
    return Scan(size=size, count=count, items=[f"{n} ({human(s)})" for s, n in rows],
                extra={"dirs": [n for _s, n in rows]})


def scan_trash(home: str) -> Scan:
    base = trash_dir(home)
    s1, c1 = dir_stats(os.path.join(base, "files"))
    s2, _c2 = dir_stats(os.path.join(base, "info"))
    items = []
    try:
        items = sorted(os.listdir(os.path.join(base, "files")))[:30]
    except OSError:
        pass
    return Scan(size=s1 + s2, count=c1, items=items)


def scan_autoremove(run: Callable = _run) -> Scan:
    try:
        pkgs = parse_autoremove(run(["apt-get", "-s", "autoremove"]))
        sizes = {}
        if pkgs:
            sizes = parse_installed_sizes(run(["dpkg-query", "-W", "-f=${Package} ${Installed-Size}\\n"] + pkgs))
    except RuntimeError as e:
        return Scan(ok=False, error=str(e))
    items = [f"{p}" for p in pkgs]
    return Scan(size=sum(sizes.get(p, 0) for p in pkgs), count=len(pkgs), items=items)


def scan_snap(run: Callable = _run, snap_dir: str = SNAP_DIR) -> Scan:
    try:
        olds = parse_snap_disabled(run(["snap", "list", "--all"]))
    except RuntimeError as e:
        return Scan(ok=False, error=str(e))
    size = 0
    items = []
    for name, rev in olds:
        try:
            size += os.stat(os.path.join(snap_dir, f"{name}_{rev}.snap")).st_size
        except OSError:
            pass
        items.append(f"{name} (ревизия {rev})")
    return Scan(size=size, count=len(olds), items=items, extra={"revs": olds})


def scan_journal(run: Callable = _run, root: str = "/var/log/journal", now: Optional[float] = None,
                 keep_days: int = JOURNAL_KEEP_DAYS) -> Scan:
    """Что реально удалит `journalctl --vacuum-time`: архивные журналы (имя содержит «@») старше keep_days.
    Если каталог журналов недоступен для чтения, показываем верхнюю оценку по `journalctl --disk-usage`."""
    import time
    now = time.time() if now is None else now
    limit = now - keep_days * 86400
    size = count = 0
    readable = False
    try:
        for dp, _dirs, names in os.walk(root, onerror=lambda e: (_ for _ in ()).throw(e)):
            readable = True
            for n in names:
                if "@" not in n or not n.endswith((".journal", ".journal~")):
                    continue
                try:
                    st = os.stat(os.path.join(dp, n))
                except OSError:
                    continue
                if st.st_mtime < limit:
                    size += st.st_size
                    count += 1
    except OSError:
        readable = False
    if readable:
        return Scan(size=size, count=count, items=[])
    try:
        used = parse_journal_usage(run(["journalctl", "--disk-usage"]))
    except RuntimeError as e:
        return Scan(ok=False, error=str(e))
    return Scan(size=used, count=1 if used else 0, items=[], extra={"estimate": True})


# ---------------------------------------------------------------- команды очистки
def trash_dir(home: str) -> str:
    return os.path.join(home, ".local", "share", "Trash")


def _inside(path: str, home: str) -> bool:
    home = os.path.realpath(home)
    p = os.path.realpath(path)
    return p != home and p.startswith(home + os.sep)


def _empty_dir_cmd(path: str, home: str) -> str:
    if not _inside(path, home):
        raise ValueError(f"Путь вне домашней папки: {path}")
    q = shlex.quote(path)
    return f"[ -d {q} ] && find {q} -mindepth 1 -delete || true"


def cmd_thumbnails(home: str) -> str:
    return "; ".join(_empty_dir_cmd(os.path.join(home, p), home) for p in (".cache/thumbnails", ".thumbnails"))


def cmd_app_cache(home: str, names) -> str:
    """Очищает содержимое выбранных папок кэша (сами папки остаются). Имена проверяются: только прямые подпапки ~/.cache."""
    base = os.path.join(home, ".cache")
    parts = []
    for n in names:
        if not n or "/" in n or n in (".", "..") or n in KEEP_CACHE:
            raise ValueError(f"Недопустимая папка кэша: {n}")
        parts.append(_empty_dir_cmd(os.path.join(base, n), home))
    if not parts:
        raise ValueError("Нет папок кэша")
    return "; ".join(parts)


def cmd_trash(home: str) -> str:
    base = trash_dir(home)
    parts = [_empty_dir_cmd(os.path.join(base, p), home) for p in ("files", "info")]
    parts.append(f"rm -f {shlex.quote(os.path.join(base, 'directorysizes'))}")
    return "; ".join(parts)


def cmd_apt_cache() -> str:
    return "apt-get clean"


def cmd_autoremove() -> str:
    return "DEBIAN_FRONTEND=noninteractive apt-get -y autoremove"


def cmd_snap(revs) -> str:
    if not revs:
        raise ValueError("Нет старых версий Snap")
    parts = []
    for name, rev in revs:
        if not (_SNAP_RE.match(name) and _REV_RE.match(rev)):
            raise ValueError(f"Недопустимое имя snap: {name} {rev}")
        parts.append(f"snap remove {name} --revision={rev}")
    return " && ".join(parts)


def cmd_journal(days: int = JOURNAL_KEEP_DAYS) -> str:
    return f"journalctl --vacuum-time={int(days)}d"


# ---------------------------------------------------------------- описание категорий
@dataclass
class Category:
    key: str
    icon: str
    root: bool              # нужен пароль администратора
    irreversible: bool      # данные не вернуть (корзина)
    scan: Callable          # (home) -> Scan
    command: Callable       # (home, scan) -> bash-скрипт


def categories() -> List[Category]:
    return [
        Category("cl_autoremove", "package-x-generic-symbolic", True, False,
                 lambda home: scan_autoremove(), lambda home, sc: cmd_autoremove()),
        Category("cl_aptcache", "folder-download-symbolic", True, False,
                 lambda home: scan_apt_cache(), lambda home, sc: cmd_apt_cache()),
        Category("cl_thumbs", "image-x-generic-symbolic", False, False,
                 scan_thumbnails, lambda home, sc: cmd_thumbnails(home)),
        Category("cl_appcache", "folder-symbolic", False, False,
                 scan_app_cache, lambda home, sc: cmd_app_cache(home, sc.extra.get("dirs", []))),
        Category("cl_trash", "user-trash-symbolic", False, True,
                 scan_trash, lambda home, sc: cmd_trash(home)),
        Category("cl_snap", "application-x-executable-symbolic", True, False,
                 lambda home: scan_snap(), lambda home, sc: cmd_snap(sc.extra.get("revs", []))),
        Category("cl_journal", "text-x-generic-symbolic", True, False,
                 lambda home: scan_journal(), lambda home, sc: cmd_journal()),
    ]


def total_size(scans: dict) -> int:
    return sum(s.size for s in scans.values() if s and s.ok)


__all__ = ["Scan", "Category", "categories", "total_size", "dir_stats", "parse_autoremove", "parse_snap_disabled",
           "parse_journal_usage", "parse_installed_sizes"]
