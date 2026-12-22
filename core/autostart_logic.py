# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Автозагрузка без GTK: чтение ярлыков из ~/.config/autostart и /etc/xdg/autostart, включение/выключение
без прав администратора (через пользовательскую копию ярлыка), добавление и удаление записей."""
from __future__ import annotations

import os
import re
import shutil
import shlex
from dataclasses import dataclass
from typing import List, Optional

SYSTEM_DIRS = ("/etc/xdg/autostart",)
APP_DIRS = ("/usr/share/applications", "/var/lib/flatpak/exports/share/applications",
            "~/.local/share/flatpak/exports/share/applications", "~/.local/share/applications", "/var/lib/snapd/desktop/applications")
_FILE_RE = re.compile(r"^[^/\\\0]+\.desktop$")


@dataclass
class Entry:
    filename: str
    name: str
    comment: str
    icon: str
    exec: str
    enabled: bool
    source: str            # user | system
    path: str              # файл, который сейчас действует
    service: bool = False  # служебный: скрыт в меню (NoDisplay), выключать не предлагаем
    missing: bool = False  # программа из Exec не найдена
    override: bool = False  # пользовательская копия системной записи


def read_desktop(text: str) -> dict:
    d = {}
    inside = False
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("["):
            inside = s == "[Desktop Entry]"
            continue
        if inside and "=" in s and not s.startswith("#"):
            k, v = s.split("=", 1)
            d[k.strip()] = v.strip()
    return d


def localized(d: dict, key: str, lang: str) -> str:
    return d.get(f"{key}[{lang}]") or d.get(key, "")


def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() == "true"


def shown_in_desktop(d: dict, current: str) -> bool:
    """Учитывает OnlyShowIn/NotShowIn для текущего рабочего стола (XDG_CURRENT_DESKTOP, например «ubuntu:GNOME»)."""
    cur = {x.strip().lower() for x in current.split(":") if x.strip()}
    only = {x.strip().lower() for x in d.get("OnlyShowIn", "").split(";") if x.strip()}
    nots = {x.strip().lower() for x in d.get("NotShowIn", "").split(";") if x.strip()}
    if only and cur and not (only & cur):
        return False
    return not (nots & cur)


def exec_missing(exec_line: str, try_exec: str = "") -> bool:
    """True, если запускаемый файл не найден ни по пути, ни в PATH."""
    cand = try_exec.strip()
    if not cand:
        try:
            parts = [p for p in shlex.split(exec_line) if p != "env" and "=" not in p.split("/")[0]]
        except ValueError:
            return False
        cand = parts[0] if parts else ""
    if not cand:
        return False
    cand = os.path.expanduser(cand)
    return not (os.path.isfile(cand) if os.sep in cand else shutil.which(cand))


def _load(path: str, lang: str, source: str, current: str) -> Optional[Entry]:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            d = read_desktop(fh.read())
    except OSError:
        return None
    if d.get("Type", "Application") != "Application" or not shown_in_desktop(d, current):
        return None
    fn = os.path.basename(path)
    enabled = not _truthy(d.get("Hidden")) and (d.get("X-GNOME-Autostart-enabled", "true").lower() != "false")
    name = localized(d, "Name", lang) or fn[:-8]
    return Entry(fn, name, localized(d, "Comment", lang), d.get("Icon", ""), d.get("Exec", ""), enabled,
                 source, path, service=_truthy(d.get("NoDisplay")),
                 missing=exec_missing(d.get("Exec", ""), d.get("TryExec", "")))


def list_entries(user_dir: str, system_dirs=SYSTEM_DIRS, lang: str = "ru", current: str = "") -> List[Entry]:
    """Записи автозагрузки: пользовательские важнее системных с тем же именем файла."""
    out = {}
    for sd in system_dirs:
        try:
            names = sorted(os.listdir(sd))
        except OSError:
            continue
        for n in names:
            if n.endswith(".desktop"):
                e = _load(os.path.join(sd, n), lang, "system", current)
                if e:
                    out[n] = e
    try:
        unames = sorted(os.listdir(user_dir))
    except OSError:
        unames = []
    for n in unames:
        if not n.endswith(".desktop"):
            continue
        e = _load(os.path.join(user_dir, n), lang, "user", current)
        if e is None:
            # пользовательский файл есть, но для этого стола не подходит - запись системной остаётся как есть
            continue
        if n in out:
            e.override = True
            e.service = out[n].service
            e.source = "system"          # по происхождению это системная запись, выключенная/включённая пользователем
        out[n] = e
    return sorted(out.values(), key=lambda e: (e.service, e.name.lower()))


# ---------------------------------------------------------------- изменение файлов
def set_key(text: str, key: str, value: Optional[str]) -> str:
    """Задаёт (или убирает при value=None) ключ в секции [Desktop Entry], остальное не трогает."""
    lines = text.splitlines()
    out, inside, done = [], False, False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("["):
            if inside and not done and value is not None:
                out.append(f"{key}={value}")
                done = True
            inside = s == "[Desktop Entry]"
        elif inside and re.match(rf"^{re.escape(key)}\s*=", s):
            if value is not None and not done:
                out.append(f"{key}={value}")
            done = True
            continue
        out.append(ln)
    if inside and not done and value is not None:
        out.append(f"{key}={value}")
    return "\n".join(out) + "\n"


def _check_name(fn: str):
    if not _FILE_RE.match(fn) or fn in (".desktop",) or ".." in fn:
        raise ValueError(f"Недопустимое имя файла: {fn}")


def _write_atomic(path: str, text: str):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def set_enabled(e: Entry, enabled: bool, user_dir: str):
    """Включает/выключает запись. Системную выключаем пользовательской копией; при включении копия убирается."""
    _check_name(e.filename)
    os.makedirs(user_dir, exist_ok=True)
    upath = os.path.join(user_dir, e.filename)
    if e.service:
        raise ValueError("Служебную запись менять нельзя")
    if e.source == "system" and not os.path.exists(upath):
        with open(e.path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    else:
        with open(upath, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    if enabled and e.source == "system":
        # возвращаем системное поведение: пользовательская копия больше не нужна
        if os.path.exists(upath):
            os.remove(upath)
        return
    text = set_key(text, "X-GNOME-Autostart-enabled", "true" if enabled else "false")
    text = set_key(text, "Hidden", None if enabled else "true")
    _write_atomic(upath, text)


def remove_entry(e: Entry, user_dir: str):
    """Убирает запись из автозагрузки пользователя. Для системной записи - только её копию (запись вернётся к исходной)."""
    _check_name(e.filename)
    if e.source == "system" and not e.override:
        raise ValueError("Системную запись удалить нельзя - её можно только выключить")
    p = os.path.join(user_dir, e.filename)
    if os.path.dirname(os.path.realpath(p)) != os.path.realpath(user_dir):
        raise ValueError("Путь вне папки автозагрузки")
    if os.path.lexists(p):
        os.remove(p)


# ---------------------------------------------------------------- добавление
def candidate_apps(user_dir: str, lang: str = "ru", current: str = "", app_dirs=APP_DIRS):
    """[(имя, файл .desktop, значок)] программ, которые можно добавить в автозагрузку."""
    have = set()
    try:
        have = set(os.listdir(user_dir))
    except OSError:
        pass
    seen, out = set(), []
    for d in app_dirs:
        d = os.path.expanduser(d)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop") or n in seen or n in have or not _FILE_RE.match(n):
                continue
            p = os.path.join(d, n)
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    dd = read_desktop(fh.read())
            except OSError:
                continue
            if dd.get("Type", "Application") != "Application" or _truthy(dd.get("NoDisplay")) or \
                    _truthy(dd.get("Hidden")) or not dd.get("Exec") or not shown_in_desktop(dd, current):
                continue
            seen.add(n)
            out.append((localized(dd, "Name", lang) or n[:-8], p, dd.get("Icon", "")))
    return sorted(out, key=lambda x: x[0].lower())


def add_entry(src_desktop: str, user_dir: str) -> str:
    """Копирует ярлык программы в автозагрузку пользователя. Возвращает путь копии."""
    fn = os.path.basename(src_desktop)
    _check_name(fn)
    os.makedirs(user_dir, exist_ok=True)
    dest = os.path.join(user_dir, fn)
    if os.path.exists(dest):
        raise ValueError("Эта программа уже в автозагрузке")
    with open(src_desktop, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    text = set_key(text, "X-GNOME-Autostart-enabled", "true")
    text = set_key(text, "Hidden", None)
    text = set_key(text, "NoDisplay", None)
    _write_atomic(dest, text)
    return dest
