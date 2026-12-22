# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Узнаёт загрузочные флешки (Ventoy, образ ISO, «данные + маленький EFI-раздел») по составу разделов. Без GTK, только чтение."""
from __future__ import annotations

from .disk_model import Disk

GIB = 1024 ** 3
MAX_STICK = 256 * GIB           # косвенные признаки учитываем только для носителей до этого размера
DATA_FS = ("exfat", "ntfs", "vfat", "ext4", "ext3", "ext2")


def _small_esp(p) -> bool:
    return p.fstype.lower() in ("", "vfat", "iso9660", "udf") and p.size_b <= 4 * GIB


def is_external_hdd(disk: Disk) -> bool:
    """Вращающийся диск не в съёмном корпусе. Флешки часто сообщают «rotational» по ошибке, но они помечены съёмными."""
    return disk.rotational and not disk.removable


def disk_kind(disk: Disk) -> str:
    """internal | stick | external | boot - что это за носитель, для подписи в интерфейсе."""
    if is_boot_usb(disk):
        return "boot"
    if disk.removable:
        return "stick"
    if disk.usb:
        return "external"
    return "internal"


def boot_reason(disk: Disk) -> str:
    """Почему носитель считается загрузочным (ventoy / iso / efi / label / active) или пустая строка."""
    if not (disk.removable or disk.usb):
        return ""
    parts = sorted(disk.parts, key=lambda p: p.start_b)
    if not parts:
        return ""
    labels = [p.label.lower() for p in parts]
    if any(lb == "vtoyefi" for lb in labels):
        return "ventoy"
    if any(p.fstype.lower() in ("iso9660", "udf") for p in parts):
        return "iso"
    # дальше - косвенные признаки: они подходят флешкам и небольшим SSD, но не внешним жёстким дискам,
    # на которых тоже бывают EFI-раздел, активный раздел и метка со словом boot
    if is_external_hdd(disk) or disk.size_b > MAX_STICK:
        return ""
    if any("efi" in (p.parttype or "").lower() and "system" in (p.parttype or "").lower() and p.size_b <= 4 * GIB
           for p in parts):
        return "efi"
    if len(parts) == 2:
        big, small = parts[0], parts[1]
        if big.size_b > small.size_b and small.size_b <= 4 * GIB and big.size_b >= 8 * small.size_b:
            return "efi"              # крупный раздел с файлами + небольшой FAT в конце (Ventoy, Rufus и подобные)
    return ""


def is_boot_usb(disk: Disk) -> bool:
    return bool(boot_reason(disk))
