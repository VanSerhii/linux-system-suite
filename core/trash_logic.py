# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Корзина по стандарту FreeDesktop: список удалённого, возврат на прежнее место, окончательное удаление."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional
from urllib.parse import unquote

HOME_TRASH = os.path.expanduser("~/.local/share/Trash")
FORBIDDEN = ("/proc", "/sys", "/dev", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/var", "/opt",
             "/root", "/snap", "/run/user", "/run/systemd")


@dataclass
class Item:
    name: str            # имя в корзине (в files/)
    path: str            # где лежит сейчас
    info: str            # .trashinfo
    orig: str            # прежний полный путь
    deleted: Optional[datetime]
    is_dir: bool
    size: int
    trash: str           # корзина, из которой взято


def trash_dirs(mount_targets, uid: int, home_trash: str = HOME_TRASH) -> List[tuple]:
    """[(папка корзины, корень диска или None)]: личная корзина и корзины внешних дисков."""
    out = [(home_trash, None)]
    seen = {os.path.realpath(home_trash)}
    for top in mount_targets:
        for cand in (os.path.join(top, ".Trash", str(uid)), os.path.join(top, f".Trash-{uid}")):
            rp = os.path.realpath(cand)
            if rp not in seen and os.path.isdir(os.path.join(cand, "files")):
                seen.add(rp)
                out.append((cand, top))
    return out


def _parse_info(text: str):
    path = date = None
    for ln in text.splitlines():
        if ln.startswith("Path="):
            path = unquote(ln[5:].strip())
        elif ln.startswith("DeletionDate="):
            try:
                date = datetime.fromisoformat(ln[13:].strip())
            except ValueError:
                date = None
    return path, date


def _size(path: str) -> int:
    try:
        if os.path.islink(path) or not os.path.isdir(path):
            return os.lstat(path).st_size
    except OSError:
        return 0
    total = 0
    for root, _d, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def list_items(trash: str, top: Optional[str] = None) -> List[Item]:
    files, infos = os.path.join(trash, "files"), os.path.join(trash, "info")
    out = []
    try:
        names = os.listdir(files)
    except OSError:
        return out
    for n in names:
        p = os.path.join(files, n)
        info = os.path.join(infos, n + ".trashinfo")
        try:
            with open(info, encoding="utf-8", errors="replace") as fh:
                orig, date = _parse_info(fh.read())
        except OSError:
            orig, date = None, None
        if not orig:
            orig = os.path.join(os.path.expanduser("~"), n)
        elif not os.path.isabs(orig):
            orig = os.path.join(top or "/", orig)
        out.append(Item(n, p, info, os.path.normpath(orig), date, os.path.isdir(p) and not os.path.islink(p),
                        _size(p), trash))
    out.sort(key=lambda i: i.deleted or datetime.min, reverse=True)
    return out


def _within(path: str, base: str) -> bool:
    rp, rb = os.path.realpath(path), os.path.realpath(base)
    return rp == rb or rp.startswith(rb + os.sep)


def restore_target(item: Item) -> str:
    """Куда вернуть: прежний путь; если там уже что-то есть - с припиской, чтобы ничего не затереть."""
    t = item.orig
    if not os.path.lexists(t):
        return t
    base, ext = os.path.splitext(t)
    k = 1
    while True:
        cand = f"{base} ({k}){ext}"
        if not os.path.lexists(cand):
            return cand
        k += 1


def restore_refusal(item: Item) -> Optional[str]:
    """None, если вернуть можно; иначе ключ причины."""
    if not os.path.lexists(item.path) or not _within(item.path, os.path.join(item.trash, "files")):
        return "missing"
    t = os.path.normpath(item.orig)
    if any(t == f or t.startswith(f + "/") for f in FORBIDDEN):
        return "system"
    return None


def restore(item: Item) -> str:
    why = restore_refusal(item)
    if why:
        raise ValueError(why)
    target = restore_target(item)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(item.path, target)
    try:
        os.remove(item.info)
    except OSError:
        pass
    return target


def purge(item: Item) -> None:
    """Окончательно удалить из корзины (только то, что лежит внутри самой корзины)."""
    files = os.path.join(item.trash, "files")
    if not _within(os.path.dirname(item.path), files) and os.path.dirname(os.path.realpath(item.path)) != os.path.realpath(files):
        raise ValueError("outside")
    if os.path.islink(item.path) or not os.path.isdir(item.path):
        os.remove(item.path)
    else:
        shutil.rmtree(item.path)
    try:
        os.remove(item.info)
    except OSError:
        pass


def filter_items(items: List[Item], query: str) -> List[Item]:
    q = (query or "").strip().lower()
    return [i for i in items if not q or q in i.name.lower() or q in i.orig.lower()]
