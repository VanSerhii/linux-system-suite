# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Большие файлы без GTK: поиск, классификация, безопасная проверка пути и перенос."""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional

from .fsinfo import is_readonly_fs

MB = 1024 * 1024
OLD_DAYS = 180
VM_EXT = {".vdi", ".vmdk", ".qcow2", ".qcow", ".vhd", ".vhdx", ".ova", ".ovf", ".img", ".raw"}
ISO_EXT = {".iso"}
ARC_EXT = {".zip", ".tar", ".gz", ".tgz", ".xz", ".txz", ".bz2", ".tbz2", ".7z", ".rar", ".zst", ".lz4"}
PKG_EXT = {".deb", ".rpm", ".appimage", ".snap", ".flatpak", ".run", ".apk", ".msi", ".exe", ".dmg", ".pkg"}
# куда не заходим при поиске и что нельзя трогать никогда
SKIP_SCAN = ("/proc", "/sys", "/dev", "/run/user", "/snap", "/var/lib/snapd", "/boot", "/usr", "/bin", "/sbin", "/lib",
             "/lib64", "/etc")
FORBIDDEN = ("/proc", "/sys", "/dev", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/var", "/opt",
             "/root", "/snap", "/srv")
CATS = ("all", "vm", "iso", "archive", "package", "old")


@dataclass
class Found:
    path: str
    size: int
    mtime: float
    cats: tuple   # подмножество CATS без "all"

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def folder(self):
        return os.path.dirname(self.path)


def ext_of(name: str) -> str:
    n = name.lower()
    if n.endswith((".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst")):
        return "." + n.rsplit(".", 1)[1]
    return os.path.splitext(n)[1]


def classify(name: str, mtime: float, now: Optional[float] = None) -> tuple:
    now = time.time() if now is None else now
    e = ext_of(name)
    out = []
    if e in VM_EXT:
        out.append("vm")
    if e in ISO_EXT:
        out.append("iso")
    if e in ARC_EXT:
        out.append("archive")
    if e in PKG_EXT:
        out.append("package")
    if now - mtime > OLD_DAYS * 86400:
        out.append("old")
    return tuple(out)


def _skipped(path: str) -> bool:
    return any(path == s or path.startswith(s + "/") for s in SKIP_SCAN)


def scan(root: str, min_size: int, limit: int = 1000, stop: Optional[Callable[[], bool]] = None,
         progress: Optional[Callable[[int], None]] = None, now: Optional[float] = None) -> List[Found]:
    """Ищет обычные файлы >= min_size. Ссылки не разыменовываются; результат - крупнейшие, по убыванию."""
    res: List[Found] = []
    seen = 0
    stack = [os.path.abspath(root)]
    while stack:
        if stop and stop():
            break
        d = stack.pop()
        if _skipped(d):
            continue
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for ent in it:
                try:
                    if ent.is_symlink():
                        continue
                    if ent.is_dir(follow_symlinks=False):
                        stack.append(ent.path)
                    elif ent.is_file(follow_symlinks=False):
                        st = ent.stat(follow_symlinks=False)
                        seen += 1
                        if st.st_size >= min_size:
                            res.append(Found(ent.path, st.st_size, st.st_mtime, classify(ent.name, st.st_mtime, now)))
                except OSError:
                    continue
        if progress:
            progress(seen)
    res.sort(key=lambda f: -f.size)
    return res[:limit]


def summarize(items: Iterable[Found]) -> dict:
    out = {c: [0, 0] for c in CATS}
    for f in items:
        out["all"][0] += 1
        out["all"][1] += f.size
        for c in f.cats:
            out[c][0] += 1
            out[c][1] += f.size
    return {k: tuple(v) for k, v in out.items()}


def filter_items(items: Iterable[Found], cat: str = "all", ext: str = "") -> List[Found]:
    r = [f for f in items if cat == "all" or cat in f.cats]
    if ext:
        r = [f for f in r if ext_of(f.name) == ext]
    return r


def extensions(items: Iterable[Found]) -> List[str]:
    return sorted({ext_of(f.name) for f in items if ext_of(f.name)})


def is_safe_target(path: str) -> Optional[str]:
    """None, если файл можно трогать; иначе причина отказа."""
    if os.path.islink(path):
        return "link"
    if not os.path.isfile(path):
        return "missing"
    real = os.path.realpath(path)
    if any(real == f or real.startswith(f + "/") for f in FORBIDDEN):
        return "system"
    if is_readonly_fs(real):
        return "rofs"
    if not os.access(os.path.dirname(real), os.W_OK):
        return "readonly"
    return None


def unique_dest(dst_dir: str, name: str) -> str:
    base, ext = os.path.splitext(name)
    cand = os.path.join(dst_dir, name)
    i = 1
    while os.path.exists(cand):
        cand = os.path.join(dst_dir, f"{base} ({i}){ext}")
        i += 1
    return cand


def move_file(src: str, dst_dir: str) -> str:
    """Переносит файл в папку. Между дисками: копия, проверка размера, и только потом удаление оригинала."""
    why = is_safe_target(src)
    if why:
        raise ValueError(why)
    if not os.path.isdir(dst_dir) or not os.access(dst_dir, os.W_OK):
        raise ValueError("dest")
    if os.path.dirname(os.path.realpath(src)) == os.path.realpath(dst_dir):
        raise ValueError("same")
    size = os.path.getsize(src)
    if shutil.disk_usage(dst_dir).free < size + 50 * MB and os.stat(src).st_dev != os.stat(dst_dir).st_dev:
        raise ValueError("space")
    dest = unique_dest(dst_dir, os.path.basename(src))
    if os.stat(src).st_dev == os.stat(dst_dir).st_dev:
        os.rename(src, dest)
        return dest
    try:
        shutil.copy2(src, dest)
        if os.path.getsize(dest) != size:
            raise OSError("size mismatch")
    except Exception:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    os.remove(src)
    return dest
