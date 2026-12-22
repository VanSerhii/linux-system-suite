# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Восстановление потерянных разделов: в таблицу разделов добавляется запись о найденном разделе.
Данные внутри раздела НЕ трогаются (ни форматирования, ни записи). Перед любыми изменениями - копия таблицы."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from typing import List, Optional

from .partscan import MIB, Found
from . import appid

BACKUP_DIR = appid.BACKUP_ROOT
_DISK = re.compile(r"^/dev/(sd[a-z]+|vd[a-z]+|hd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+|loop\d+)$")
MBR_TYPE = {"ntfs": "7", "exfat": "7", "vfat": "c", "ext2": "83", "ext3": "83", "ext4": "83", "xfs": "83",
            "btrfs": "83", "apfs": "af", "hfsplus": "af"}
GPT_BASIC = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"
GPT_LINUX = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"
GPT_EFI = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
GPT_TYPE = {"ntfs": GPT_BASIC, "exfat": GPT_BASIC, "vfat": GPT_BASIC, "ext2": GPT_LINUX, "ext3": GPT_LINUX,
            "ext4": GPT_LINUX, "xfs": GPT_LINUX, "btrfs": GPT_LINUX, "apfs": "7C3457EF-0000-11AA-AA11-00306543ECAC",
            "hfsplus": "48465300-0000-11AA-AA11-00306543ECAC"}


class PlanError(Exception):
    pass


def type_code(f: Found, kind: str) -> str:
    if kind == "gpt":
        if f.fs == "vfat" and f.size <= 1 << 30 and f.start < 1 << 30:
            return GPT_EFI
        return GPT_TYPE.get(f.fs, GPT_BASIC)
    return MBR_TYPE.get(f.fs, "83")


def check(disk: str, disk_size: int, sector: int, found: List[Found], table: List[tuple],
          kind: Optional[str]) -> str:
    """Проверяет план; возвращает вид таблицы (gpt/dos), которую будем использовать. PlanError при проблеме."""
    if not _DISK.match(disk):
        raise PlanError("Нужен диск целиком (например /dev/sdc), а не раздел.")
    if sector not in (512, 4096):
        raise PlanError("Неожиданный размер сектора.")
    if not found:
        raise PlanError("Не выбрано ни одного раздела.")
    kind = kind or "gpt"
    if kind not in ("gpt", "dos"):
        raise PlanError("Таблица разделов этого диска не поддерживается.")
    taken = list(table)
    last_usable = disk_size - (34 if kind == "gpt" else 0) * sector
    for f in sorted(found, key=lambda x: x.start):
        if f.start % sector or f.size % sector:
            raise PlanError("Начало или размер раздела не выровнены по сектору.")
        if f.start < (MIB if kind == "gpt" else 63 * sector) and not (kind == "dos" and f.start >= 63 * sector):
            raise PlanError("Раздел начинается слишком близко к началу диска для таблицы GPT.")
        if f.end > last_usable:
            raise PlanError("Раздел выходит за границы диска.")
        for s, z in taken:
            if f.start < s + z and s < f.end:
                raise PlanError("Раздел пересекается с уже существующим.")
        taken.append((f.start, f.size))
    if kind == "dos" and len(taken) > 4:
        raise PlanError("В таблице MBR может быть не больше 4 основных разделов.")
    return kind


def restore_script(disk: str, disk_size: int, sector: int, found: List[Found], table: List[tuple],
                   kind: Optional[str], create_label: bool) -> str:
    """Скрипт (от root): копия таблицы -> (при необходимости новая пустая таблица) -> запись о каждом разделе."""
    kind = check(disk, disk_size, sector, found, table, kind)
    d = shlex.quote(disk)
    name = os.path.basename(disk)
    lines = [
        "set -e",
        f"mkdir -p {BACKUP_DIR}",
        f'F={BACKUP_DIR}/ptable-{name}-$(date +%Y%m%d-%H%M%S).sfdisk',
        f'sfdisk -d {d} > "$F" 2>/dev/null || true',
        'echo "Резервная копия таблицы разделов: $F"',
        f'echo "Вернуть как было: sfdisk {disk} < $F"',
    ]
    if create_label:
        lines.append(f"printf 'label: {kind}\\n' | sfdisk --no-reread --wipe never {d}")
    for f in sorted(found, key=lambda x: x.start):
        spec = f"start={f.start // sector}, size={f.size // sector}, type={type_code(f, kind)}"
        lines.append(f"echo {shlex.quote(spec)} | sfdisk --append --no-reread --wipe never --wipe-partitions never {d}")
    lines += [f"partprobe {d} || true", "udevadm settle || true", 'echo "Готово"']
    return "\n".join(lines)


_SAFE_FS = {"ntfs": "ntfs", "exfat": "exfat", "vfat": "vfat", "ext2": "ext2", "ext3": "ext3", "ext4": "ext4",
            "xfs": "xfs", "btrfs": "btrfs", "hfsplus": "hfsplus"}


def preview_script(disk: str, f: Found, limit: int = 60) -> str:
    """Скрипт (от root): подключает найденный раздел ТОЛЬКО ДЛЯ ЧТЕНИЯ (через loop со смещением),
    печатает верхний уровень папок/файлов и сразу отключает."""
    if not _DISK.match(disk):
        raise PlanError("Недопустимое устройство")
    fs = _SAFE_FS.get(f.fs)
    if not fs:
        raise PlanError("no_preview")
    opts = "ro,loop,offset=%d,sizelimit=%d" % (f.start, f.size)
    if fs in ("ext2", "ext3", "ext4"):
        opts += ",noload"
    if fs == "xfs":
        opts += ",norecovery"
    if fs == "btrfs":
        opts += ",rescue=nologreplay" if False else ""
    d = shlex.quote(disk)
    return (
        'M=$(mktemp -d /run/linux-suite-prev.XXXXXX); '
        'cleanup(){ umount "$M" 2>/dev/null; rmdir "$M" 2>/dev/null; }; trap cleanup EXIT; '
        f'mount -t {fs} -o {opts} {d} "$M" 2>&1 || exit 3; '
        f'ls -1A --group-directories-first "$M" 2>/dev/null | head -n {int(limit)} | sed "s/^/ITEM /"; '
        'df -B1 --output=size,used "$M" 2>/dev/null | tail -n 1 | sed "s/^/USAGE /"'
    )


def parse_preview(lines: List[str]) -> dict:
    items, usage = [], None
    for ln in lines:
        if ln.startswith("ITEM "):
            items.append(ln[5:])
        elif ln.startswith("USAGE "):
            p = ln[6:].split()
            if len(p) == 2 and all(x.isdigit() for x in p):
                usage = (int(p[0]), int(p[1]))
    return {"items": items, "usage": usage}


def table_from_lsblk(text: str, disk: str, sector: int = 512) -> tuple:
    """(вид таблицы|None, [(start, size)]) из `lsblk -Jbp -o PATH,TYPE,PTTYPE,START,SIZE DISK`."""
    try:
        rows = json.loads(text).get("blockdevices", [])
    except (ValueError, AttributeError):
        return None, []
    kind, tab = None, []
    for r in rows:
        if r.get("path") != disk:
            continue
        kind = r.get("pttype") or None
        for c in r.get("children") or []:
            if c.get("type") == "part" and c.get("start") is not None:
                try:
                    tab.append((int(c["start"]) * sector, int(c["size"])))
                except (TypeError, ValueError):
                    pass
    return kind, tab


def scan_command(disk: str, thorough: bool, seeds: List[int]) -> str:
    """Команда (от root): запускает partscan из исходника - файл на диске root не исполняет."""
    if not _DISK.match(disk):
        raise PlanError("Нужен диск целиком (например /dev/sdc).")
    src_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "partscan.py")
    with open(src_path, encoding="utf-8") as fh:
        src = fh.read()
    py = shutil.which("python3") or "python3"
    sd = ",".join(str(int(s)) for s in seeds[:64])
    return f"{shlex.quote(py)} -I -c {shlex.quote(src)} {shlex.quote(disk)} {'full' if thorough else 'fast'} {shlex.quote(sd)}"


_ = sys
