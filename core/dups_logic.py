# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Дубликаты файлов без GTK: поиск одинаковых по содержимому, выбор лишних копий, проверки перед удалением."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set

from .fsinfo import is_readonly_fs

MB = 1024 * 1024
PARTIAL = 64 * 1024
# /run/media и /media - это подключённые диски, их проверять нужно; системные части /run - нет
SKIP_DIRS = ("/proc", "/sys", "/dev", "/run/user", "/run/systemd", "/run/snapd", "/run/lock", "/boot", "/usr", "/bin",
             "/sbin", "/lib", "/lib64", "/etc", "/var", "/snap", "/opt", "/root")
TYPES = {
    "photo": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic", ".raw", ".cr2", ".nef", ".dng", ".svg"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg", ".3gp", ".ts"},
    "audio": {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".wma", ".opus"},
    "doc": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".txt", ".rtf", ".epub",
            ".fb2", ".djvu", ".csv"},
    "archive": {".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".bz2", ".iso", ".img", ".vdi", ".vmdk", ".deb", ".exe",
                ".msi", ".apk"},
}
FORBIDDEN = SKIP_DIRS


@dataclass
class DupFile:
    path: str
    mtime: float
    size: int
    inode: tuple = (0, 0)

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def folder(self):
        return os.path.dirname(self.path)


@dataclass
class DupGroup:
    size: int
    files: List[DupFile] = field(default_factory=list)
    digest: str = ""

    @property
    def wasted(self) -> int:
        return self.size * (len(self.files) - 1)


def _skipped(path: str) -> bool:
    return any(path == s or path.startswith(s + "/") for s in SKIP_DIRS)


def collect(root: str, min_size: int, skip_hidden: bool = True, stop: Optional[Callable[[], bool]] = None,
            progress: Optional[Callable[[int], None]] = None, exts: Optional[Set[str]] = None) -> Dict[int, List[DupFile]]:
    """Файлы по размеру (только размеры, встречающиеся >=2 раз). Ссылки пропускаются; жёсткие ссылки на один файл
    считаются одним файлом - освободить место удалением такой «копии» нельзя."""
    by_size: Dict[int, List[DupFile]] = {}
    seen_inodes: Set[tuple] = set()
    stack = [os.path.abspath(root)]
    n = 0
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
            for e in it:
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if skip_hidden and e.name.startswith("."):
                            continue
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        if skip_hidden and e.name.startswith("."):
                            continue
                        if exts and os.path.splitext(e.name)[1].lower() not in exts:
                            continue
                        st = e.stat(follow_symlinks=False)
                        n += 1
                        if st.st_size < max(1, min_size):
                            continue
                        ino = (st.st_dev, st.st_ino)
                        if ino in seen_inodes:
                            continue
                        seen_inodes.add(ino)
                        by_size.setdefault(st.st_size, []).append(DupFile(e.path, st.st_mtime, st.st_size, ino))
                except OSError:
                    continue
        if progress:
            progress(n)
    return {s: f for s, f in by_size.items() if len(f) > 1}


def _hash(path: str, limit: Optional[int] = None, stop: Optional[Callable[[], bool]] = None) -> Optional[str]:
    h = hashlib.blake2b(digest_size=20)
    left = limit
    try:
        with open(path, "rb") as fh:
            while True:
                if stop and stop():
                    return None
                chunk = fh.read(MB if left is None else min(MB, left))
                if not chunk:
                    break
                h.update(chunk)
                if left is not None:
                    left -= len(chunk)
                    if left <= 0:
                        break
    except OSError:
        return None
    return h.hexdigest()


def find_duplicates(root: str, min_size: int = MB, skip_hidden: bool = True,
                    stop: Optional[Callable[[], bool]] = None,
                    progress: Optional[Callable[[str, int, int], None]] = None,
                    exts: Optional[Set[str]] = None) -> List[DupGroup]:
    """Размер -> начало файла -> весь файл. progress(фаза, сделано, всего). Результат: по убыванию «лишнего» места."""
    cand = collect(root, min_size, skip_hidden, stop, (lambda n: progress("scan", n, 0)) if progress else None, exts)
    files = [f for fs in cand.values() for f in fs]
    total = len(files)
    stage: Dict[tuple, List[DupFile]] = {}
    for i, f in enumerate(files, 1):
        if stop and stop():
            return []
        h = _hash(f.path, PARTIAL, stop)
        if h is not None:
            stage.setdefault((f.size, h), []).append(f)
        if progress and i % 20 == 0:
            progress("compare", i, total)
    groups: Dict[tuple, DupGroup] = {}
    todo = [fs for fs in stage.values() if len(fs) > 1]
    n_total = sum(len(fs) for fs in todo)
    done = 0
    for fs in todo:
        for f in fs:
            if stop and stop():
                return []
            h = _hash(f.path, None, stop)
            done += 1
            if progress and done % 5 == 0:
                progress("verify", done, n_total)
            if h is None:
                continue
            key = (f.size, h)
            g = groups.setdefault(key, DupGroup(f.size, [], h))
            g.files.append(f)
    out = [g for g in groups.values() if len(g.files) > 1]
    for g in out:
        g.files.sort(key=lambda f: (f.mtime, f.path))
    out.sort(key=lambda g: -g.wasted)
    return out


def suggest_delete(group: DupGroup, keep: str = "oldest") -> List[str]:
    """Пути лишних копий: оставляем одну (самую старую / новую / с самым коротким путём)."""
    fs = list(group.files)
    if keep == "newest":
        keeper = max(fs, key=lambda f: (f.mtime, -len(f.path)))
    elif keep == "shortest":
        keeper = min(fs, key=lambda f: (len(f.path), f.mtime))
    else:
        keeper = min(fs, key=lambda f: (f.mtime, len(f.path)))
    return [f.path for f in fs if f is not keeper]


def selection_error(groups: List[DupGroup], selected: Set[str]) -> Optional[str]:
    """Нельзя отмечать все копии из группы - иначе файл исчезнет совсем."""
    for g in groups:
        paths = {f.path for f in g.files}
        if paths and paths <= selected:
            return "all"
    return None


def refusal(path: str) -> Optional[str]:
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


def still_same(f: DupFile) -> bool:
    """Файл не менялся с момента поиска (размер и время)."""
    try:
        st = os.lstat(f.path)
    except OSError:
        return False
    return st.st_size == f.size and abs(st.st_mtime - f.mtime) < 1.0


def surviving_copy(group: DupGroup, deleting: Set[str]) -> bool:
    """Останется ли после удаления хотя бы одна существующая и неизменённая копия."""
    return any(f.path not in deleting and still_same(f) for f in group.files)
