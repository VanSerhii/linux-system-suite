# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Модель дисков и разделов из lsblk (только чтение, без GTK).

START у lsblk в секторах по 512 байт, SIZE в байтах: здесь всё переводится в байты.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from . import units as _units
from .disk_logic import MIB, SECTOR, is_gpt_hidden, is_protected

COLS = "NAME,PATH,TYPE,SIZE,START,FSTYPE,LABEL,MOUNTPOINTS,PTTYPE,PARTFLAGS,MODEL,PKNAME,PARTTYPENAME,FSUSED,RM,RO,TRAN,ROTA"
MIN_GAP = MIB            # промежутки меньше 1 МиБ считаем выравниванием, не свободным местом


@dataclass
class Part:
    path: str
    name: str
    num: int
    start_b: int
    size_b: int
    fstype: str = ""
    label: str = ""
    mounts: List[str] = field(default_factory=list)
    partflags: str = ""
    parttype: str = ""
    used_b: Optional[int] = None
    free_b: Optional[int] = None
    pending: str = ""          # вид операции в очереди, которая это изменит (пусто - раздел как на диске)
    whole: bool = False        # файловая система прямо на диске без таблицы разделов (так часто размечены флешки)

    @property
    def end_b(self) -> int:
        return self.start_b + self.size_b - 1

    @property
    def mountpoint(self) -> str:
        return self.mounts[0] if self.mounts else ""

    @property
    def hidden(self) -> bool:
        return is_gpt_hidden(self.partflags)

    @property
    def is_esp(self) -> bool:
        """Системный раздел EFI (там загрузчики). Его удалить можно, но с отдельным предупреждением."""
        t = (self.parttype or "").lower()
        return self.fstype.lower() in ("vfat", "fat32", "") and "efi" in t and "system" in t \
            and all(m in ("/boot/efi", "/efi", "/boot/EFI") for m in self.mounts)

    @property
    def protected(self) -> bool:
        return any(is_protected(m, self.fstype) for m in self.mounts) or self.fstype == "swap"


@dataclass
class Segment:
    kind: str            # "part" | "free"
    start_b: int
    size_b: int
    part: Optional[Part] = None


@dataclass
class Disk:
    path: str
    name: str
    model: str
    size_b: int
    pttype: str = ""
    removable: bool = False
    readonly: bool = False
    usb: bool = False
    rotational: bool = False      # обычный жёсткий диск с вращающимися пластинами (внешний HDD)
    parts: List[Part] = field(default_factory=list)

    def segments(self) -> List[Segment]:
        """Разделы и свободные промежутки (от 1 МиБ) по порядку на диске."""
        segs, pos = [], 0
        for p in sorted(self.parts, key=lambda x: x.start_b):
            if p.start_b - pos >= MIN_GAP and pos > 0:
                segs.append(Segment("free", pos, p.start_b - pos))
            elif p.start_b - pos >= MIN_GAP and pos == 0 and p.start_b > MIB * 2:
                segs.append(Segment("free", MIB, p.start_b - MIB))
            segs.append(Segment("part", p.start_b, p.size_b, p))
            pos = p.end_b + 1
        # хвост: GPT хранит копию таблицы в последнем 1 МиБ
        tail_end = self.size_b - (MIB if self.pttype == "gpt" else 0)
        if tail_end - pos >= MIN_GAP:
            segs.append(Segment("free", pos if pos else MIB, tail_end - (pos if pos else MIB)))
        return segs


def _num(name: str) -> int:
    m = re.search(r"(\d+)$", name)
    return int(m.group(1)) if m else 0


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _mkpart(c: dict) -> Part:
    mps = c.get("mountpoints")
    if mps is None and c.get("mountpoint"):
        mps = [c["mountpoint"]]
    used = c.get("fsused")
    return Part(
        path=c.get("path") or "/dev/" + c["name"], name=c["name"], num=_num(c["name"]),
        start_b=_int(c.get("start")) * SECTOR, size_b=_int(c.get("size")),
        fstype=c.get("fstype") or "", label=c.get("label") or "",
        mounts=[m for m in (mps or []) if m], partflags=c.get("partflags") or "",
        parttype=c.get("parttypename") or "", used_b=_int(used) if used is not None else None)


def parse_lsblk(text: str, include_loop: bool = False) -> List[Disk]:
    data = json.loads(text)
    disks: List[Disk] = []
    for d in data.get("blockdevices", []):
        typ = d.get("type")
        if typ not in ("disk", "loop") or (typ == "loop" and not include_loop):
            continue
        # системные loop (snap и т.п.): только чтение или squashfs - не показываем
        if typ == "loop" and (d.get("ro") or (d.get("fstype") or "").lower() == "squashfs"):
            continue
        size = _int(d.get("size"))
        if size <= 0:
            continue
        disk = Disk(path=d.get("path") or "/dev/" + d["name"], name=d["name"],
                    model=(d.get("model") or "").strip() or ("Loop device" if typ == "loop" else d["name"]),
                    size_b=size, pttype=d.get("pttype") or "",
                    removable=bool(d.get("rm")), readonly=bool(d.get("ro")),
                    usb=(d.get("tran") or "").lower() == "usb",
                    rotational=str(d.get("rota")).lower() in ("1", "true"))
        kids = [c for c in d.get("children") or [] if c.get("type") == "part"]
        for c in kids:
            disk.parts.append(_mkpart(c))
        if not kids and d.get("fstype") and not d.get("pttype"):
            # флешка без таблицы разделов: том занимает весь диск - показываем его как один раздел
            whole = dict(d, start=0)
            part = _mkpart(whole)
            part.num, part.whole = 0, True
            disk.parts.append(part)
        disks.append(disk)
    return disks


def _sysfs_hints(disks: List[Disk], sys_block: str = "/sys/block") -> None:
    """Подстраховка к lsblk: ядро знает, что устройство подключено по USB и съёмное, даже если lsblk это не показал."""
    import os
    for d in disks:
        base = os.path.join(sys_block, d.name)
        try:
            if "/usb" in os.path.realpath(base):
                d.usb = True
            with open(os.path.join(base, "removable"), encoding="ascii") as fh:
                if fh.read().strip() == "1":
                    d.removable = True
        except OSError:
            pass


def read_disks(include_loop: bool = False,
               run: Callable = subprocess.check_output, sys_block: str = "/sys/block") -> List[Disk]:
    """lsblk без root. Если старый lsblk не знает часть колонок - повтор без них."""
    cols = COLS
    for drop in (None, "TRAN,ROTA", "FSUSED", "PARTTYPENAME", "MOUNTPOINTS"):
        if drop:
            gone = drop.split(",")
            cols = ",".join(c for c in cols.split(",") if c not in gone)
        try:
            out = run(["lsblk", "-J", "-b", "-o", cols], text=True, stderr=subprocess.DEVNULL)
            disks = parse_lsblk(out, include_loop)
            _sysfs_hints(disks, sys_block)
            return disks
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
    return []


def human(n: int) -> str:
    """Размер для интерфейса: единицы на языке программы (см. core.units)."""
    return _units.human(n)


LINUX_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "swap"}
MAC_FS = {"apfs", "hfsplus", "hfs"}


def matches_filter(disk: Disk, mode: int) -> bool:
    """0 - все диски, 1 - есть Linux, 2 - есть Windows (NTFS), 3 - есть macOS."""
    if mode == 0:
        return True
    for p in disk.parts:
        fs, lab = p.fstype.lower(), p.label.lower()
        if mode == 1 and (fs in LINUX_FS or "/" in p.mounts):
            return True
        if mode == 2 and (fs == "ntfs" or "windows" in lab):
            return True
        if mode == 3 and (fs in MAC_FS or "mac" in lab):
            return True
    return False
