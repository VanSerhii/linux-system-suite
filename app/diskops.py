# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Подготовка операций над разделами: проверки и команды (без GTK и без запуска)."""
from __future__ import annotations

import shlex
import shutil

from core.disk_logic import (Geometry, PlanError, group_snapshots, parse_backup_name, plan_restore_tables,
                             parse_sfdisk_dump, plan_snapshot, plan_grow, plan_mount, plan_split, plan_unmount, align_range, min_gib_with_margin, parse_min_size,
                             CHECK_TOOL, plan_activate, plan_check, plan_clone, plan_convert_table, plan_create, plan_trim, plan_delete, plan_format, plan_label, plan_merge, plan_shrink, plan_toggle_hidden,
                             plan_wipe, probe_min_script, plan_factory_reset)
from core.disk_model import Disk, Part, Segment

SHRINK_FS = ("ext2", "ext3", "ext4", "ntfs")
SUPPORTED_TABLES = ("gpt", "dos")


def _which(tool: str) -> bool:
    return shutil.which(tool) is not None


def resize_mode(disk: Disk, part: Part, have=None):
    """Как менять размер: "inplace" - с сохранением данных; "reformat" - раздел меняется и ФС создаётся заново
    (данные стираются; только для флешек и FAT/exFAT, у которых нет программы для изменения на месте); None - нельзя."""
    have = have or _which
    fs = part.fstype.lower()
    if fs in SHRINK_FS:
        return "inplace"
    if fs == "vfat" and have("fatresize"):
        return "inplace"
    if fs in ("vfat", "exfat") and (disk.removable or disk.usb) and not part.whole and have(FORMAT_TOOLS[fs]):
        return "reformat"
    return None


def required_tools(op: str, fs: str) -> list:
    tools = ["parted"]      # для vfat/exfat нужная программа проверена в resize_mode
    if fs.startswith("ext"):
        tools += ["e2fsck", "resize2fs", "dumpe2fs"]
    elif fs == "ntfs":
        tools += ["ntfsresize", "ntfsfix"]
    return tools


def missing_tools(op: str, fs: str, have=_which) -> list:
    return [t for t in required_tools(op, fs) if not have(t)]


def _check_common(disk: Disk, part: Part, allow_esp: bool = False):
    if disk.pttype not in SUPPORTED_TABLES and not part.whole:
        raise PlanError("Поддерживаются только таблицы GPT и MBR")
    if disk.readonly:
        raise PlanError("Диск только для чтения")
    if part.protected and not (allow_esp and part.is_esp):
        raise PlanError(f"Раздел {part.path} системный (смонтирован в {part.mountpoint or 'swap'}): "
                        "операции над ним из работающей системы запрещены")


MAC_MSG = ("Раздел macOS ({fs}): изменение размера, перенос, копирование и объединение на Linux невозможны без риска "
           "потерять данные. Эти операции выполняйте в macOS (Дисковая утилита).")


def _no_mac(part: Part):
    if part.fstype.lower() in ("apfs", "hfsplus", "hfs"):
        raise PlanError(MAC_MSG.format(fs=part.fstype))


def _need_table(part: Part):
    if part.whole:
        raise PlanError("На этом носителе нет таблицы разделов: операция недоступна")


def check_shrink(disk: Disk, part: Part):
    _check_common(disk, part)
    _need_table(part)
    _no_mac(part)
    if resize_mode(disk, part) is None:
        raise PlanError(f"Сжатие для файловой системы «{part.fstype or 'raw'}» не поддерживается")


def probe_script(part: Part, reformat: bool = False) -> str:
    return probe_min_script(part.fstype, part.path, reformat)


def probe_min_gib(part: Part, probe_lines) -> float:
    """Минимальный размер раздела (ГиБ, с запасом) по выводу пробы."""
    return min_gib_with_margin(parse_min_size(part.fstype, probe_lines))


def shrink_bounds(part: Part, probe_lines) -> tuple:
    """(минимум ГиБ с запасом, максимум ГиБ) для ползунка."""
    lo = probe_min_gib(part, probe_lines)
    hi = (part.size_b - 1024 ** 2) / 1024 ** 3
    if lo >= hi:
        raise PlanError("Свободного места внутри раздела недостаточно для сжатия")
    return lo, hi


def build_shrink(disk: Disk, part: Part, new_gib: float, min_gib: float):
    check_shrink(disk, part)
    return plan_shrink(Geometry(part.start_b, part.size_b), new_gib, min_gib, part.fstype,
                       part.path, disk.path, part.num, resize_mode(disk, part) == "reformat", part.label)


def next_partition(disk: Disk, part: Part):
    later = [p for p in disk.parts if p.start_b > part.start_b]
    return min(later, key=lambda p: p.start_b) if later else None


def merge_gap(part: Part, sec: Part) -> int:
    """Свободное место между разделами (байты); оно войдёт в итоговый раздел."""
    return max(0, sec.start_b - (part.end_b + 1))


def check_merge(disk: Disk, part: Part) -> Part:
    """Возвращает раздел, который будет поглощён: ближайший следующий за выбранным.

    Между ними нет других разделов (берётся ближайший), поэтому свободный
    промежуток безопасно войдёт в итоговый раздел.
    """
    _check_common(disk, part)
    _need_table(part)
    _no_mac(part)
    if disk.pttype == "dos" and part.num >= 5:
        raise PlanError("Логические разделы MBR пока не поддерживаются")
    if resize_mode(disk, part) is None:
        raise PlanError("Объединение поддерживается для ext, NTFS и FAT/exFAT на флешках (расширяется первый раздел)")
    sec = next_partition(disk, part)
    if sec is None:
        raise PlanError("После выбранного раздела нет раздела для объединения")
    if sec.protected:
        raise PlanError(f"Раздел {sec.path} системный: поглотить его нельзя")
    if disk.pttype == "dos" and sec.num >= 5:
        raise PlanError("Логические разделы MBR пока не поддерживаются")
    return sec


def can_keep_second(disk: Disk, part: Part, sec: Part) -> bool:
    """Файлы второго раздела можно сохранить: он читается (есть ФС) и первый меняется на месте, без форматирования."""
    return resize_mode(disk, part) is not None and sec.fstype.lower() in ("vfat", "exfat", "ntfs", "ext2", "ext3", "ext4") \
        and not sec.protected


def build_merge(disk: Disk, part: Part, keep_second: bool = False):
    sec = check_merge(disk, part)
    if keep_second and not can_keep_second(disk, part, sec):
        raise PlanError("Файлы второго раздела сохранить нельзя")
    plan = plan_merge(Geometry(part.start_b, part.size_b), Geometry(sec.start_b, sec.size_b),
                      part.fstype, part.path, sec.path, disk.path, part.num, sec.num,
                      tolerance=max(merge_gap(part, sec), 2 * 1024 ** 2),
                      reformat=resize_mode(disk, part) == "reformat", label=part.label,
                      keep_second=keep_second, folder=sec.label or sec.name, sec_fs=sec.fstype)
    return sec, plan


def needs_unmount_for_probe(part: Part, disk: Disk = None) -> bool:
    """ntfsresize и fatresize умеют оценить минимальный размер только у размонтированного тома."""
    if not part.mounts:
        return False
    if part.fstype == "ntfs":
        return True
    return part.fstype.lower() == "vfat" and (disk is None or resize_mode(disk, part) == "inplace")


def unmount_script(part: Part) -> str:
    return f"sync && umount {shlex.quote(part.path)}"


# ----------------------------------------------------- метка, формат, скрытие, удаление, стирание
LABEL_FS = ("ext2", "ext3", "ext4", "ntfs", "vfat", "exfat")
FORMAT_TOOLS = {"ext4": "mkfs.ext4", "ntfs": "mkfs.ntfs", "exfat": "mkfs.exfat",
                "vfat": "mkfs.vfat", "hfsplus": "mkfs.hfsplus"}
LABEL_TOOLS = {"ext": "e2label", "ntfs": "ntfslabel", "vfat": "fatlabel", "exfat": "exfatlabel"}


def fs_title(fs: str) -> str:
    """Название в списках: vfat - это и есть FAT32 (форматируется с ключом -F 32)."""
    return {"vfat": "FAT32 (vfat)"}.get(fs, fs)


def format_choices(have=_which) -> list:
    """Файловые системы, для которых в системе есть mkfs-программа."""
    return [fs for fs, tool in FORMAT_TOOLS.items() if have(tool)]


def check_label(disk: Disk, part: Part, have=None):
    have = have or _which
    if disk.readonly:
        raise PlanError("Диск только для чтения")
    if part.fstype not in LABEL_FS:
        raise PlanError(f"Смена метки для «{part.fstype or 'raw'}» не поддерживается")
    tool = LABEL_TOOLS["ext" if part.fstype.startswith("ext") else part.fstype]
    if not have(tool):
        raise PlanError(f"Не хватает программы {tool}")


def build_label(part: Part, label: str) -> str:
    return plan_label(part.path, part.fstype, label.strip())


def check_destructive(disk: Disk, part: Part, allow_esp: bool = False):
    """Форматирование, удаление и стирание: системные разделы запрещены (раздел EFI можно удалять: allow_esp)."""
    _check_common(disk, part, allow_esp)


def build_format(disk: Disk, part: Part, fs: str, label: str) -> str:
    check_destructive(disk, part)
    return plan_format(part.path, fs, label)


def build_wipe(disk: Disk, part: Part) -> str:
    check_destructive(disk, part)
    return plan_wipe(part.path)


def build_delete(disk: Disk, part: Part, bk_dir: str, stamp: str, owner: str) -> str:
    check_destructive(disk, part, allow_esp=True)
    _need_table(part)
    if disk.pttype == "dos" and part.num >= 5:
        raise PlanError("Логические разделы MBR пока не поддерживаются")
    return plan_delete(disk.path, part.path, part.num, bk_dir, stamp, owner)


def hide_options(disk: Disk, part: Part) -> list:
    """Возможные действия: ["hide"], ["show"] (GPT знает состояние) или оба (MBR)."""
    _need_table(part)
    if disk.pttype not in SUPPORTED_TABLES:
        raise PlanError("Поддерживаются только таблицы GPT и MBR")
    if part.protected:
        raise PlanError(f"Раздел {part.path} системный: скрывать его нельзя")
    if disk.pttype == "gpt":
        return ["hide", "show"]      # состояние флага lsblk не всегда виден: даём оба действия
    if not any(x in part.fstype.lower() for x in ("fat", "ntfs")):
        raise PlanError("На диске MBR скрыть можно только раздел FAT или NTFS")
    return ["hide", "show"]


def build_hide(disk: Disk, part: Part, hide: bool) -> str:
    if ("hide" if hide else "show") not in hide_options(disk, part):
        raise PlanError("Действие недоступно для этого раздела")
    return plan_toggle_hidden(disk.path, part.num, disk.pttype == "gpt", hide, part.fstype)


# ----------------------------------------------------- создание раздела
TWO_TIB = 2 * 1024 ** 4


def free_segments(disks) -> list:
    """[(диск, сегмент)] - свободные места, где можно создать раздел (с учётом ограничений таблицы)."""
    out = []
    for d in disks:
        if d.readonly or d.pttype not in SUPPORTED_TABLES:
            continue
        if d.pttype == "dos" and (len(d.parts) >= 4 or any(p.num >= 5 for p in d.parts)):
            continue                        # логические/расширенные разделы MBR пока не поддерживаются
        for seg in d.segments():
            if seg.kind == "free":
                try:
                    align_range(seg.start_b, seg.start_b + seg.size_b - 1)
                except PlanError:
                    continue
                out.append((d, seg))
    return out


def next_number(disk: Disk) -> int:
    used = {p.num for p in disk.parts}
    limit = 128 if disk.pttype == "gpt" else 4
    for n in range(1, limit + 1):
        if n not in used:
            return n
    raise PlanError("Нет свободного номера раздела")


def create_bounds_gib(seg: Segment) -> float:
    s, e = align_range(seg.start_b, seg.start_b + seg.size_b - 1)
    return (e - s + 1) / 1024 ** 3


def build_create(disk: Disk, seg: Segment, size_gib: float, fs: str, label: str,
                 bk_dir: str, stamp: str, owner: str) -> str:
    if disk.readonly or disk.pttype not in SUPPORTED_TABLES:
        raise PlanError("Диск недоступен для разметки")
    if not any(s.start_b == seg.start_b and s.size_b == seg.size_b for _d, s in free_segments([disk])):
        raise PlanError("Здесь нельзя создать раздел (нет места или ограничение таблицы)")
    full = create_bounds_gib(seg)
    want = None if size_gib >= full - 0.005 else int(size_gib * 1024 ** 3)
    start, end = align_range(seg.start_b, seg.start_b + seg.size_b - 1, want)
    return plan_create(disk.path, disk.pttype, next_number(disk), start, end, fs, label, bk_dir, stamp, owner)


def create_tools(fs: str) -> list:
    t = ["parted", "sfdisk"]
    if fs != "none":
        t.append(FORMAT_TOOLS[fs])
    return [x for x in t if not _which(x)]


# ----------------------------------------------------- конвертация GPT <-> MBR
def convert_target(disk: Disk) -> str:
    if disk.pttype == "gpt":
        return "MBR"
    if disk.pttype == "dos":
        return "GPT"
    raise PlanError("Поддерживаются только таблицы GPT и MBR")


def check_convert(disk: Disk):
    target = convert_target(disk)
    if disk.readonly:
        raise PlanError("Диск только для чтения")
    busy = [p.path for p in disk.parts if p.mounts]
    if busy:
        raise PlanError("Сначала размонтируйте разделы диска (или не трогайте системный диск): " + ", ".join(busy))
    if target == "MBR":
        if len(disk.parts) > 4:
            raise PlanError("В MBR максимум 4 основных раздела, а на диске их больше")
        if disk.size_b > TWO_TIB or any(p.end_b >= TWO_TIB for p in disk.parts):
            raise PlanError("MBR не умеет адресовать область больше 2 ТиБ")
    for tool in (["gdisk"] if target == "MBR" else ["sgdisk"]):
        if not _which(tool):
            raise PlanError(f"Не хватает программы {tool}")
    return target


def build_convert(disk: Disk, bk_dir: str, stamp: str) -> str:
    return plan_convert_table(disk.path, check_convert(disk), bk_dir, stamp)


# ----------------------------------------------------- проверка ошибок и TRIM
def check_scan(disk: Disk, part: Part):
    if part.fstype not in CHECK_TOOL:
        raise PlanError(f"Проверка для «{part.fstype or 'raw'}» не поддерживается")
    if not _which(CHECK_TOOL[part.fstype]):
        raise PlanError(f"Не хватает программы {CHECK_TOOL[part.fstype]}")
    if part.mounts:
        raise PlanError("mounted")          # интерфейс покажет понятный текст


def build_scan(disk: Disk, part: Part) -> str:
    check_scan(disk, part)
    return plan_check(part.path, part.fstype)


def trim_mounts(part: Part) -> list:
    return [m for m in part.mounts if m and not m.startswith("[")]


def build_trim(part: Part) -> str:
    if not _which("fstrim"):
        raise PlanError("Не хватает программы fstrim")
    return plan_trim(part.mounts)


# ----------------------------------------------------- копирование тома
def clone_targets(disks, src: Part) -> list:
    """[(диск, раздел)] - куда можно скопировать src: другой раздел не меньше источника, не системный."""
    _no_mac(src)
    _need_table(src)
    if src.protected:
        raise PlanError(f"Раздел {src.path} системный: копировать его из работающей системы нельзя")
    out = []
    for d in disks:
        if d.readonly or d.pttype not in SUPPORTED_TABLES:
            continue
        for p in d.parts:
            if p.path != src.path and p.size_b >= src.size_b and not p.protected and not p.whole:
                out.append((d, p))
    return out


def clone_missing_tools(src: Part, dst: Part, fix: bool, have=_which) -> list:
    if not fix:
        return []
    grow = dst.size_b - src.size_b >= 1024 ** 2
    if src.fstype.startswith("ext"):
        need = ["e2fsck", "tune2fs"] + (["resize2fs"] if grow else [])
    elif src.fstype == "ntfs" and grow:
        need = ["ntfsresize"]
    else:
        need = []
    return [t for t in need if not have(t)]


def build_clone(src: Part, dst: Part, fix: bool) -> str:
    return plan_clone(src.path, dst.path, src.size_b, dst.size_b, dst.mountpoint, dst.fstype,
                      fs=src.fstype, fix=fix)


# ----------------------------------------------------- активный раздел (MBR)
def check_activate(disk: Disk, part: Part, have=None):
    have = have or _which
    _need_table(part)
    if disk.readonly:
        raise PlanError("Диск только для чтения")
    if disk.pttype == "gpt":
        raise PlanError("gpt")                      # интерфейс покажет пояснение
    if disk.pttype != "dos":
        raise PlanError("Поддерживаются только таблицы GPT и MBR")
    if part.num > 4:
        raise PlanError("logic")
    if not have("sfdisk"):
        raise PlanError("Не хватает программы sfdisk")


def build_activate(disk: Disk, part: Part, bk_dir: str, stamp: str, owner: str) -> str:
    check_activate(disk, part)
    return plan_activate(disk.path, part.num, bk_dir, stamp, owner)


# ----------------------------------------------------- разделить том
def check_split(disk: Disk, part: Part):
    _need_table(part)
    check_shrink(disk, part)
    if disk.pttype == "dos" and (part.num >= 5 or len(disk.parts) >= 4 or any(p.num >= 5 for p in disk.parts)):
        raise PlanError("На MBR уже 4 основных раздела или есть логические: новый раздел создать нельзя")
    return next_number(disk)


def split_missing_tools(part: Part, new_fs: str, have=_which) -> list:
    return sorted(set(missing_tools("shrink", part.fstype, have) + create_tools(new_fs)))


def build_split(disk: Disk, part: Part, first_gib: float, min_gib: float, new_fs: str, label: str,
                bk_dir: str, stamp: str, owner: str) -> str:
    new_num = check_split(disk, part)
    return plan_split(disk.path, disk.pttype, part.path, part.num, Geometry(part.start_b, part.size_b),
                      first_gib, min_gib, part.fstype, new_num, new_fs, label, bk_dir, stamp, owner)


# ----------------------------------------------------- точка монтирования / обзор файлов
def real_mounts(part: Part) -> list:
    return [m for m in part.mounts if m and not m.startswith("[")]


def check_mountable(part: Part):
    if part.fstype in ("", "swap", "crypto_LUKS", "LVM2_member", "linux_raid_member", "zfs_member", "bitlocker"):
        raise PlanError(f"Раздел с типом «{part.fstype or 'raw'}» смонтировать нельзя")


def build_mount(part: Part, mountdir: str, read_only: bool) -> str:
    check_mountable(part)
    return plan_mount(part.path, part.fstype, mountdir, read_only)


def build_unmount(part: Part) -> str:
    if part.protected:
        raise PlanError("protected")
    if not real_mounts(part):
        raise PlanError("Раздел не смонтирован")
    return plan_unmount(part.path)


def suggest_mountdir(part: Part) -> str:
    import re
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", part.label or part.name) or part.name
    return f"/mnt/{base}"


def parse_udisks_mount(lines) -> str:
    """Путь из «Mounted /dev/sdb1 at /run/media/u/X.» (udisksctl)."""
    import re
    for ln in reversed(list(lines)):
        m = re.search(r"\bat (/.+?)\.?\s*$", ln.strip())
        if m:
            return m.group(1)
    return ""


# ----------------------------------------------------- изменение размера: увеличение и границы
GROW_FS = ("ext2", "ext3", "ext4", "ntfs")
GIB_F = 1024 ** 3


def room_after(disk: Disk, part: Part) -> int:
    """Свободное место сразу за разделом (байты)."""
    for seg in disk.segments():
        if seg.kind == "free" and seg.start_b == part.end_b + 1:
            return seg.size_b
    return 0


def room_before(disk: Disk, part: Part) -> int:
    for seg in disk.segments():
        if seg.kind == "free" and seg.start_b + seg.size_b == part.start_b:
            return seg.size_b
    return 0


def resize_range(disk: Disk, part: Part, lo_gib: float):
    """(минимум, текущий, максимум) размера в ГиБ для диалога: уменьшать можно до lo, увеличивать - на room_after."""
    cur = part.size_b / GIB_F
    return min(lo_gib, cur), cur, (part.size_b + room_after(disk, part)) / GIB_F


def build_grow(disk: Disk, part: Part, new_gib: float):
    _check_common(disk, part)
    _no_mac(part)
    if resize_mode(disk, part) is None:
        raise PlanError(f"Увеличение для «{part.fstype or 'raw'}» не поддерживается")
    room = room_after(disk, part)
    if room < 1024 ** 2:
        raise PlanError("После раздела нет свободного места")
    return plan_grow(Geometry(part.start_b, part.size_b), new_gib, part.end_b + room, part.fstype,
                     part.path, disk.path, part.num, resize_mode(disk, part) == "reformat", part.label)


# ----------------------------------------------------- снимки таблиц и откат
def list_snapshots(bk_dir: str) -> list:
    """[(метка времени, [файлы])], новые первыми; читает только имена файлов."""
    import os
    try:
        names = os.listdir(bk_dir)
    except OSError:
        return []
    return group_snapshots(names)


def snapshot_describe(files) -> str:
    out = []
    for fn in sorted(files):
        p = parse_backup_name(fn)
        out.append(f"{p[0]}" + (f" ({p[2]})" if p[2] else ""))
    return ", ".join(out)


def pretty_stamp(stamp: str) -> str:
    d, t = stamp.split("_")
    return f"{d[6:8]}.{d[4:6]}.{d[:4]} {t[:2]}:{t[2:4]}:{t[4:6]}"


def build_restore(files, disks, bk_dir: str, owner: str = "") -> str:
    by_name = {d.name: d for d in disks}
    protected = set()
    for fn in files:
        p = parse_backup_name(fn)
        if not p:
            raise PlanError(f"Неверное имя снимка: {fn}")
        dsk = by_name.get(p[0])
        if dsk is None:
            raise PlanError(f"nodisk:{p[0]}")
        if any(x.mounts for x in dsk.parts):
            raise PlanError(f"busy:{p[0]}")
        if any(x.protected for x in dsk.parts):
            protected.add(p[0])
    return plan_restore_tables(files, bk_dir, protected, owner)


def build_manual_snapshot(disks, bk_dir: str, stamp: str, owner: str = "") -> str:
    # съёмные носители (флешки, карты) в общий снимок не входят: их вынимают, а имя sdb потом достаётся другому устройству
    devs = [d.name for d in disks if d.pttype in SUPPORTED_TABLES and not (d.removable or d.usb)]
    if not devs:
        raise PlanError("nodisks")
    cmd = plan_snapshot(devs, bk_dir, stamp, "manual", strict=False)
    if owner:
        cmd += f"; rc=$?; chown -R {owner} {shlex.quote(bk_dir)}; exit $rc"
    return cmd


def snapshot_preview(bk_dir: str, files, disks) -> list:
    """Для каждого диска снимка: что сейчас и что будет после отката.
    [(путь_диска, now|None, after, одинаково)], now/after = (тип_таблицы, [(имя, размер_байт)])."""
    import os
    out = []
    by_name = {d.name: d for d in disks}
    for fn in sorted(files):
        dev = parse_backup_name(fn)[0]
        try:
            with open(os.path.join(bk_dir, fn), encoding="utf-8", errors="replace") as fh:
                dump = parse_sfdisk_dump(fh.read())
        except OSError:
            continue
        sep = "p" if dev[-1:].isdigit() else ""
        after_parts = sorted(dump["parts"], key=lambda x: x[1])
        after = (dump["label"] or "?", [(f"{dev}{sep}{n}", size * 512) for n, _st, size in after_parts])
        disk = by_name.get(dev)
        if disk is None:
            out.append(("/dev/" + dev, None, after, False))
            continue
        now_parts = sorted(disk.parts, key=lambda x: x.start_b)
        now = (disk.pttype or "?", [(p.name, p.size_b) for p in now_parts])
        same = [(p.num, p.start_b // 512, p.size_b // 512) for p in now_parts] == \
            [(n, st, size) for n, st, size in after_parts]
        out.append((disk.path, now, after, same))
    return out


def delete_snapshot_set(bk_dir: str, files) -> int:
    """Удаляет файлы набора снимков (только корректные имена, только в каталоге бэкапов). Возвращает число удалённых."""
    import os
    n = 0
    for fn in files:
        if parse_backup_name(fn) is None or os.sep in fn:
            continue
        try:
            os.remove(os.path.join(bk_dir, fn))
            n += 1
        except OSError:
            pass
    return n


# ----------------------------------------------------- какие пункты меню действительно сработают
def _ok(fn, *a) -> bool:
    try:
        fn(*a)
        return True
    except PlanError:
        return False


def available_ops(disk: Disk, part: Part, disks=None, have=_which) -> set:
    """Пункты меню раздела (ключи op_*), которые для него действительно выполнимы прямо сейчас.

    Всё, что точно закончилось бы отказом (флешка без таблицы разделов, нет нужной программы, диск только
    для чтения, раздел системный), в меню не попадает. Проверки те же, что выполняются при запуске операции.
    """
    ops = set()
    if _ok(check_shrink, disk, part) and not missing_tools("shrink", part.fstype, have):
        ops.add("op_resize")
        if _ok(check_split, disk, part):
            ops.add("op_split")
    if disks is not None and _ok(clone_targets, disks, part):
        if clone_targets(disks, part):
            ops.add("op_clone")
    if _ok(check_destructive, disk, part, True) and not part.whole and have("parted"):
        ops.add("op_delete")
    if _ok(check_destructive, disk, part):
        if format_choices(have):
            ops.add("op_format")
        ops.add("op_wipe")
        if not part.whole and have("parted"):
            need = part.size_b + 2 * 1024 ** 2
            if disks is not None and not part.pending and any(sg.size_b >= need for _d, sg in free_segments(disks)):
                ops.add("op_move")
    if _ok(check_merge, disk, part):
        ops.add("op_merge")
    if _ok(check_label, disk, part, have):
        ops.add("op_label")
    if _ok(check_activate, disk, part, have):
        ops.add("op_active")
    if _ok(hide_options, disk, part):
        ops.add("op_hide")
    mounted = bool(real_mounts(part))
    if part.fstype == "apfs" or mounted or _ok(check_mountable, part):
        ops.add("op_mount")
        ops.add("op_browse")
    if part.fstype in CHECK_TOOL and have(CHECK_TOOL[part.fstype]):
        ops.add("op_check")
    if trim_mounts(part) and have("fstrim") and not (disk.removable or disk.rotational):
        ops.add("op_trim")
    from core.bootusb import is_boot_usb
    if is_boot_usb(disk):         # перенос, сжатие и т.п. сломали бы загрузку флешки
        ops -= {"op_resize", "op_split", "op_move", "op_merge", "op_active", "op_clone", "op_delete"}
    return ops


def disk_can_convert(disk: Disk, have=_which) -> bool:
    """Пункт «преобразовать таблицу» для диска: есть таблица GPT/MBR, диск не только для чтения, есть нужная программа."""
    from core.bootusb import is_boot_usb
    if disk.readonly or disk.pttype not in SUPPORTED_TABLES or is_boot_usb(disk):
        return False
    return have("gdisk" if disk.pttype == "gpt" else "sgdisk")


# ----------------------------------------------------- форматировать диск целиком («как с завода»)
def check_usbwipe(disk: Disk):
    """Полная очистка диска: не только для чтения, без системных разделов (корень, /boot, /home, swap...)."""
    if disk.readonly:
        raise PlanError("Диск только для чтения")
    if any(p.protected for p in disk.parts):
        raise PlanError("На диске есть системный раздел (используется работающей системой): его целиком стереть нельзя")
    if not _which("parted") or not _which("wipefs"):
        raise PlanError("Не хватает программ parted или wipefs")
    if not format_choices():
        raise PlanError("Нет программ для создания файловой системы")


def usbwipe_ok(disk: Disk, have=None) -> bool:
    have = have or _which
    if disk.readonly or any(p.protected for p in disk.parts):
        return False
    return have("parted") and have("wipefs") and bool(format_choices(have))


def build_usbwipe(disk: Disk, fs: str, label: str, bk_dir: str, stamp: str, owner: str = "", table: str = "msdos") -> str:
    check_usbwipe(disk)
    if fs not in format_choices():
        raise PlanError(f"Формат {fs} недоступен")
    return plan_factory_reset(disk.path, [p.path for p in disk.parts if not p.whole], disk.size_b, fs, label,
                              bk_dir, stamp, owner, table)
