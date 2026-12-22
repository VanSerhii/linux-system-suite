# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сведения о файловой системе, где лежит путь: только чтение, диск macOS."""
from __future__ import annotations

import os

APFS_FS = {"apfs", "fuse.apfs-fuse", "fuse.apfs", "fuse.fsapfsmount"}
MAC_FS = {"apfs", "hfsplus", "hfs", "fuse.apfs-fuse", "fuse.apfs", "fuse.hfsfuse", "fuse.fsapfsmount"}


def is_readonly_fs(path: str) -> bool:
    """True, если путь лежит на файловой системе, подключённой только для чтения
    (так Linux подключает APFS и HFS+ с журналом). Удалять там нельзя."""
    if "/apfs-" in path:                       # наша папка подключения APFS через FUSE: всегда только просмотр
        return True
    p = path
    while p and not os.path.exists(p):
        np = os.path.dirname(p)
        if np == p:
            break
        p = np
    try:
        return bool(os.statvfs(p).f_flag & os.ST_RDONLY)
    except OSError:
        return False
