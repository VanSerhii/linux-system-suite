# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Понятные обычному человеку названия и пометки (чистая логика, без GTK)."""
from __future__ import annotations

import os
from typing import Tuple

GIB = 1024 ** 3


def part_kind(fstype: str, size: int, system: bool = False, macos: bool = False) -> str:
    """Тип раздела словами пользователя: system / mac / service / win / efi / fat / linux / other."""
    f = (fstype or "").lower()
    if system:
        return "system"
    if macos:
        return "mac"
    if f in ("ntfs", "ntfs3", "fuseblk"):
        return "service" if 0 < size < GIB else "win"
    if f in ("vfat", "fat32", "fat16"):
        return "efi" if 0 < size <= 1100 * 1024 ** 2 else "fat"
    if f == "exfat":
        return "fat"
    if f in ("ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "jfs"):
        return "linux"
    return "other"


def folder_badge(path: str, name: str, is_dir: bool, parent_is_home: bool) -> Tuple[str, bool]:
    """(ключ пометки или "", можно ли предлагать «В Корзину»). Пометки: system / config / cache."""
    if os.path.dirname(os.path.realpath(path)) == "/":
        return "system", False                      # всё на верхнем уровне диска «/» трогать не нужно
    if parent_is_home and name.startswith("."):
        return ("cache" if name == ".cache" else "config"), True
    return "", True
