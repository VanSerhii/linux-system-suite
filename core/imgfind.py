# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Поиск файлов-копий дисков (.img/.raw/.dd/.iso) на подключённых носителях. Только чтение."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional

from .imgmount import EXTS

SKIP_DIRS = {"proc", "sys", "dev", "usr", "lib", "lib64", "bin", "sbin", "etc", "boot", "snap", "node_modules",
             "__pycache__", "lost+found", ".cache", ".git", ".steam", ".wine", "Trash", ".Trash-1000"}
MIN_SIZE = 1024 * 1024


_DISTRO = re.compile(
    r"(ubuntu|kubuntu|xubuntu|lubuntu|debian|fedora|centos|rocky|alma|rhel|arch|manjaro|mint|kali|opensuse|suse|pop[-_ ]?os|"
    r"elementary|zorin|raspios|raspbian|windows|win[-_ ]?(7|8|10|11)|macos|gparted|clonezilla|tails|memtest|proxmox|truenas|"
    r"openwrt|netinst|installer|install|setup|bootable|live|server|desktop|amd64|x86_64|x64|arm64|aarch64|virtio|vmware)",
    re.I)


@dataclass
class Found:
    path: str
    size: int
    mtime: float
    kind: str = "copy"       # copy - похоже на копию диска; install - установочный образ ОС или программы


def classify(path: str) -> str:
    """install - дистрибутив/установочный образ (ISO, имя ОС или сигнатура ISO9660/UDF), иначе copy."""
    low = path.lower()
    if low.endswith(".iso") or _DISTRO.search(os.path.basename(path)):
        return "install"
    try:
        with open(path, "rb") as fh:
            for off, sig in ((0x8001, b"CD001"), (0x8801, b"BEA01")):
                fh.seek(off)
                if fh.read(len(sig)) == sig:
                    return "install"
    except OSError:
        pass
    return "copy"


def default_roots(mounts_text: str, home: str) -> List[str]:
    """Папки для поиска: домашняя + подключённые внешние/дополнительные диски."""
    from .imaging import read_mounts
    roots = [home] if home else []
    for _dev, mp in read_mounts(mounts_text):
        if mp != "/home" and mp not in roots:
            roots.append(mp)
    return roots


def find_images(roots: Iterable[str], max_depth: int = 6, min_size: int = MIN_SIZE, limit: int = 300,
                cancel: Optional[Callable[[], bool]] = None) -> List[Found]:
    out: List[Found] = []
    seen = set()
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        base_depth = root.rstrip("/").count("/")
        for cur, dirs, files in os.walk(root, followlinks=False, onerror=lambda _e: None):
            if cancel and cancel():
                return _sorted(out)
            depth = cur.rstrip("/").count("/") - base_depth
            if depth >= max_depth:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (d.startswith(".") and d != ".")]
            for f in files:
                if not f.lower().endswith(EXTS):
                    continue
                p = os.path.join(cur, f)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if not os.path.isfile(p) or os.path.islink(p) or st.st_size < min_size:
                    continue
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
                out.append(Found(p, st.st_size, st.st_mtime, classify(p)))
                if len(out) >= limit:
                    return _sorted(out)
    return _sorted(out)


def _sorted(items: List[Found]) -> List[Found]:
    return sorted(items, key=lambda x: -x.mtime)
