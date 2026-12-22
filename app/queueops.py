# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Построение операций для очереди: проверка по ВИРТУАЛЬНОМУ состоянию, скрипт и эффект на модель."""
from __future__ import annotations

from core.disk_logic import (MIB, PlanError, align_range, part_dev_name, plan_activate, plan_create,
                             plan_convert_table, plan_delete, plan_format, plan_label, plan_wipe)
from core.disk_model import Disk, Part

from . import diskops
from .opqueue import Op

DUMMY = ("/tmp/_bk", "20000101_000000", "")


def _disk(disks, path) -> Disk:
    for d in disks:
        if d.path == path:
            return d
    raise PlanError(f"Диск {path} исчез из модели")


def _part(disk: Disk, path) -> Part:
    for p in disk.parts:
        if p.path == path:
            return p
    raise PlanError(f"Раздела {path} уже нет в модели")


def _not_pending(part: Part):
    if part.pending:
        raise PlanError("Раздел изменён очередью: для этой операции сначала примените очередь")


def _changer(disk_path, part_path, fn):
    def effect(disks):
        d = _disk(disks, disk_path)
        fn(d, _part(d, part_path))
    return effect


def op_shrink(disk: Disk, part: Part, new_gib: float, lo_gib: float) -> Op:
    _not_pending(part)
    plan = diskops.build_shrink(disk, part, new_gib, lo_gib)

    def fx(_d, p):
        p.size_b, p.pending = plan.new_mb * MIB, "shrink"
        p.used_b = p.free_b = None
    return Op("shrink", part.path, f"{plan.new_mb} MiB", disk.path, lambda *_: plan.command,
              _changer(disk.path, part.path, fx))


def op_grow(disk: Disk, part: Part, new_gib: float) -> Op:
    _not_pending(part)
    plan = diskops.build_grow(disk, part, new_gib)

    def fx(_d, p):
        p.size_b, p.pending = plan.new_mb * MIB, "grow"
        p.used_b = p.free_b = None
    return Op("grow", part.path, f"{plan.new_mb} MiB", disk.path, lambda *_: plan.command,
              _changer(disk.path, part.path, fx))


def op_create(disk: Disk, seg, size_gib: float, fs: str, label: str) -> Op:
    if not any(s.start_b == seg.start_b and s.size_b == seg.size_b for _d, s in diskops.free_segments([disk])):
        raise PlanError("Здесь нельзя создать раздел (нет места или ограничение таблицы)")
    full = diskops.create_bounds_gib(seg)
    want = None if size_gib >= full - 0.005 else int(size_gib * 1024 ** 3)
    start, end = align_range(seg.start_b, seg.start_b + seg.size_b - 1, want)
    num = diskops.next_number(disk)
    pttype, dpath = disk.pttype, disk.path
    plan_create(dpath, pttype, num, start, end, fs, label, *DUMMY)            # проверка параметров сейчас
    dev = part_dev_name(dpath, num)
    shown = (label or "Volume") if fs != "none" else ""

    def fx(disks):
        d = _disk(disks, dpath)
        d.parts.append(Part(path=dev, name=dev.rsplit("/", 1)[-1], num=num, start_b=start, size_b=end - start + 1,
                            fstype="" if fs == "none" else fs, label=shown, pending="create"))
        d.parts.sort(key=lambda x: x.start_b)
    return Op("create", dev, f"{(end - start + 1) // MIB} MiB {fs}", dpath,
              lambda bk, st, ow: plan_create(dpath, pttype, num, start, end, fs, label, bk, st, ow), fx)


def op_delete(disk: Disk, part: Part) -> Op:
    diskops.check_destructive(disk, part, allow_esp=True)
    if disk.pttype == "dos" and part.num >= 5:
        raise PlanError("Логические разделы MBR пока не поддерживаются")
    dpath, ppath, num = disk.path, part.path, part.num

    def fx(disks):
        d = _disk(disks, dpath)
        d.parts.remove(_part(d, ppath))
    return Op("delete", ppath, f"{part.size_b // MIB} MiB", dpath,
              lambda bk, st, ow: plan_delete(dpath, ppath, num, bk, st, ow), fx)


def op_format(disk: Disk, part: Part, fs: str, label: str) -> Op:
    diskops.check_destructive(disk, part)
    script = plan_format(part.path, fs, label)

    def fx(_d, p):
        p.fstype, p.label, p.used_b, p.free_b = fs, label or "Volume", None, None
        p.pending = p.pending or "format"
    return Op("format", part.path, fs, disk.path, lambda *_: script, _changer(disk.path, part.path, fx))


def op_label(disk: Disk, part: Part, label: str) -> Op:
    diskops.check_label(disk, part)
    script = plan_label(part.path, part.fstype, label.strip())

    def fx(_d, p):
        p.label = label.strip()
        p.pending = p.pending or "label"
    return Op("label", part.path, label.strip(), disk.path, lambda *_: script, _changer(disk.path, part.path, fx))


def op_wipe(disk: Disk, part: Part) -> Op:
    diskops.check_destructive(disk, part)
    script = plan_wipe(part.path)

    def fx(_d, p):
        p.fstype, p.label, p.used_b, p.free_b = "", "", None, None
        p.pending = p.pending or "wipe"
    return Op("wipe", part.path, "", disk.path, lambda *_: script, _changer(disk.path, part.path, fx))


def op_hide(disk: Disk, part: Part, hide: bool) -> Op:
    script = diskops.build_hide(disk, part, hide)
    gpt = disk.pttype == "gpt"

    def fx(_d, p):
        if gpt:
            flags = int(p.partflags or "0", 16)
            flags = flags | (1 << 62) if hide else flags & ~(1 << 62)
            p.partflags = hex(flags)
        p.pending = p.pending or ("hide" if hide else "show")
    return Op("hide" if hide else "show", part.path, "", disk.path, lambda *_: script,
              _changer(disk.path, part.path, fx))


def op_activate(disk: Disk, part: Part) -> Op:
    diskops.check_activate(disk, part)
    dpath, num = disk.path, part.num

    def fx(_d, p):
        p.pending = p.pending or "active"
    return Op("active", part.path, "", dpath, lambda bk, st, ow: plan_activate(dpath, num, bk, st, ow),
              _changer(dpath, part.path, fx))


def op_merge(disk: Disk, part: Part, keep_second: bool = False) -> Op:
    sec0 = diskops.check_merge(disk, part)
    _not_pending(part)
    _not_pending(sec0)
    sec, plan = diskops.build_merge(disk, part, keep_second)
    dpath, ppath, spath = disk.path, part.path, sec.path
    new_end = sec.end_b

    def fx(disks):
        d = _disk(disks, dpath)
        p = _part(d, ppath)
        d.parts.remove(_part(d, spath))
        p.size_b = new_end - p.start_b + 1
        p.used_b = p.free_b = None
        p.pending = "merge"
    return Op("merge", f"{ppath}+{spath}", "", dpath, lambda *_: plan.command, fx)


def op_clone(src_disk: Disk, src: Part, dst_disk: Disk, dst: Part, fix: bool) -> Op:
    _not_pending(src)
    if src.path == dst.path:
        raise PlanError("Источник и приёмник совпадают")
    if src.protected:
        raise PlanError(f"Раздел {src.path} системный: копировать его из работающей системы нельзя")
    diskops.check_destructive(dst_disk, dst)
    script = diskops.build_clone(src, dst, fix)
    s_path, d_path, d_disk = src.path, dst.path, dst_disk.path
    fstype, label = src.fstype, src.label

    def fx(disks):
        d = _disk(disks, d_disk)
        p = _part(d, d_path)
        p.fstype, p.label, p.used_b, p.free_b = fstype, label, None, None
        p.pending = "clone"
    return Op("clone", f"{s_path} → {d_path}", "", d_disk, lambda *_: script, fx)


def op_convert(disk: Disk) -> Op:
    target = diskops.check_convert(disk)
    dpath = disk.path

    def fx(disks):
        _disk(disks, dpath).pttype = "dos" if target == "MBR" else "gpt"
    return Op("convert", dpath, f"→ {target}", dpath,
              lambda bk, st, ow: plan_convert_table(dpath, target, bk, st), fx)


__all__ = ["op_shrink", "op_grow", "op_create", "op_delete", "op_format", "op_label", "op_wipe", "op_hide",
           "op_activate", "op_merge", "op_clone", "op_convert"]
