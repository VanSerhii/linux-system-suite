# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Чистая логика Linux System Suite: без GTK, без запуска процессов.

Все функции только считают и собирают строки команд, поэтому их можно
проверять тестами без дисков и без прав root.
Единицы: START у lsblk всегда в секторах по 512 байт (даже с -b),
SIZE с флагом -b в байтах. Здесь везде байты, если в имени не указано иное.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

SECTOR = 512
MIB = 1024 ** 2
GIB = 1024 ** 3
GPT_HIDDEN_BIT = 62
PROTECTED_MOUNTS = ("/", "/boot", "/boot/efi", "/home", "/var", "/usr")


class PlanError(ValueError):
    """Операция невозможна; текст можно показать пользователю."""


@dataclass(frozen=True)
class Geometry:
    start_b: int
    size_b: int

    @property
    def end_b(self) -> int:
        """Последний байт раздела (включительно)."""
        return self.start_b + self.size_b - 1


def parse_lsblk_start_size(line: str) -> Geometry:
    """Разбирает вывод `lsblk -bno START,SIZE DEV` -> байты."""
    parts = line.split()
    if len(parts) != 2:
        raise PlanError(f"Неожиданный вывод lsblk: {line!r}")
    start_sectors, size_b = int(parts[0]), int(parts[1])
    return Geometry(start_sectors * SECTOR, size_b)


def is_gpt_hidden(partflags: str) -> bool:
    """GPT: скрытый раздел = бит 62 в атрибутах (PARTFLAGS приходит как hex)."""
    txt = (partflags or "").strip()
    if not txt:
        return False
    try:
        return bool(int(txt, 16) & (1 << GPT_HIDDEN_BIT))
    except ValueError:
        return False


def is_protected(mountpoint: str, fstype: str) -> bool:
    return mountpoint in PROTECTED_MOUNTS or fstype == "swap"


def plan_rebuild(parent: str, part_dev: str, part_num: int, fs: str, label: str, new_end_b: int, new_size_b: int,
                 sec_dev: str = "", sec_num: int = 0, sec_fs: str = "", keep_second: bool = False,
                 folder: str = "") -> str:
    """Изменение раздела FAT/exFAT без программ изменения размера: файлы временно копируются в /var/tmp, раздел
    (и при объединении - второй раздел) меняется по таблице, файловая система создаётся заново (метка сохраняется,
    идентификатор тома новый), файлы возвращаются. Всё, что может не получиться (место, чтение), проверяется ДО
    изменений; если сбой случится позже - копия остаётся в /var/tmp/lss-merge.*/data, об этом сообщается."""
    q = shlex.quote
    cp = "cp -rT --no-preserve=mode,ownership"
    name = re.sub(r"[^\w.-]", "_", folder or "Merged", flags=re.UNICODE).strip("._") or "Merged"
    two = bool(sec_dev)
    keep = two and keep_second

    def mopt(fsname: str, ro: bool) -> str:
        # FAT по умолчанию монтируется с iocharset=iso8859-1: русские имена файлов нельзя ни прочитать, ни создать
        opts = (["ro"] if ro else []) + (["iocharset=utf8"] if fsname.lower() == "vfat" else [])
        return f"-o {','.join(opts)} " if opts else ""
    devs = " ".join([q(part_dev)] + ([q(sec_dev)] if two else []))
    um = (f"sync && for x in {devs}; do "
          f"if findmnt -rn -S \"$x\" >/dev/null; then umount \"$x\" || exit 1; fi; done")
    pre = [f"mount {mopt(fs, True)}{q(part_dev)} \"$tmp/src\"",
           "used=$(df -B1 --output=used \"$tmp/src\" | tail -n1 | tr -d ' ')"]
    if keep:
        pre += ["mkdir \"$tmp/src2\"", f"mount {mopt(sec_fs, True)}{q(sec_dev)} \"$tmp/src2\"",
                "used=$((used + $(df -B1 --output=used \"$tmp/src2\" | tail -n1 | tr -d ' ')))"]
    pre += ["avail=$(df -B1 --output=avail /var/tmp | tail -n1 | tr -d ' ')",
            "[ \"$avail\" -gt $((used + used / 10 + 104857600)) ]",
            f"[ $((used + used / 50 + 16777216)) -lt {int(new_size_b)} ]",
            f"{cp} \"$tmp/src\" \"$tmp/data\"", "umount \"$tmp/src\""]
    if keep:
        pre += [f"mkdir -p \"$tmp/data/\"{q(name)}", f"{cp} \"$tmp/src2\" \"$tmp/data/\"{q(name)}", "umount \"$tmp/src2\""]
    prep = " && ".join(pre)
    resize = (f"printf 'Yes\\n' | LC_ALL=C parted ---pretend-input-tty {q(parent)} resizepart {part_num} {int(new_end_b)}B")
    post = ([f"parted -s {q(parent)} rm {sec_num}"] if two else []) + [
        resize, f"partprobe {q(parent)}", "udevadm settle", "sleep 1", plan_format(part_dev, fs, label or "Volume"),
        f"mount {mopt(fs, False)}{q(part_dev)} \"$tmp/dst\"", f"{cp} \"$tmp/data\" \"$tmp/dst\"", "sync", "umount \"$tmp/dst\""]
    return (f"{um}; tmp=$(mktemp -d /var/tmp/lss-merge.XXXXXX) && mkdir \"$tmp/src\" \"$tmp/data\" \"$tmp/dst\" && "
            f"{{ {{ {prep}; }} || {{ umount \"$tmp/src\" \"$tmp/src2\" 2>/dev/null; rm -rf \"$tmp\"; "
            f"echo 'Не хватает места в /var/tmp или в новом разделе, либо файлы не читаются. Диск не изменён.'; exit 1; }}; }} && "
            f"{{ {{ {' && '.join(post)}; }} || {{ umount \"$tmp/dst\" 2>/dev/null; "
            f"echo \"ОШИБКА после изменения раздела. Копия файлов сохранена в $tmp/data - не удаляйте эту папку, пока не скопируете файлы\"; "
            f"exit 1; }}; }} && rm -rf \"$tmp\"")


# ---------------------------------------------------------------- сжатие
@dataclass(frozen=True)
class ShrinkPlan:
    new_mb: int
    new_end_b: int
    command: str


def plan_shrink(geom: Geometry, new_gib: float, min_gib: float, fs: str,
                dev: str, parent: str, part_num: int, reformat: bool = False, label: str = "") -> ShrinkPlan:
    """Сжатие: файловая система -> потом таблица разделов.

    Конец раздела = начало + целое число МиБ - 1, и файловая система
    получает ровно столько же МиБ, поэтому она никогда не больше раздела.
    """
    new_mb = int(new_gib * 1024)
    if new_mb * MIB >= geom.size_b:
        raise PlanError("Новый размер должен быть меньше текущего")
    if new_gib < min_gib:
        raise PlanError("Новый размер меньше занятого данными места")
    fs_l = fs.lower()
    q_dev, q_par = shlex.quote(dev), shlex.quote(parent)
    if "ext" in fs_l:
        fs_cmd = f"e2fsck -fy {q_dev} && resize2fs {q_dev} {new_mb}M"
    elif "ntfs" in fs_l:
        # ntfsresize: «M» = 1000*1000 байт, «Mi» = 1024*1024. Нужны именно МиБ,
        # иначе ФС получается на ~5% меньше раздела и запасной загрузочный сектор
        # оказывается не в конце раздела (ntfsfix: «alternate boot sector... BAD»).
        # ntfsresize после прошлых операций (флаг «проверить диск») задаёт вопрос
        # «Are you sure ... (y/[n])?» даже с -f; без ответа он выходит, ничего не меняя.
        fs_cmd = f"printf 'y\\n' | ntfsresize -f -s {new_mb}Mi {q_dev}"
    elif reformat and fs_l in ("vfat", "exfat"):
        return ShrinkPlan(new_mb, geom.start_b + new_mb * MIB - 1,
                          plan_rebuild(parent, dev, part_num, fs_l, label, geom.start_b + new_mb * MIB - 1, new_mb * MIB))
    elif fs_l == "vfat":
        fs_cmd = f"fatresize -s {new_mb * MIB} {q_dev}"
    else:
        raise PlanError(f"Сжатие для {fs} не поддерживается")
    new_end = geom.start_b + new_mb * MIB - 1
    umount = (f"if findmnt -rn -S {q_dev} >/dev/null; then "
              f"sync && umount {q_dev} || exit 1; fi")
    # parted при уменьшении спрашивает «Yes/No»; в режиме -s ответ «No» и код 1.
    # Отвечаем Yes через псевдо-терминал; LC_ALL=C, чтобы вопрос не зависел от языка.
    resize = f"printf 'Yes\\n' | LC_ALL=C parted ---pretend-input-tty {q_par} resizepart {part_num} {new_end}B"
    cmd = f"{umount}; {fs_cmd} && {resize}"
    if "ntfs" in fs_l:
        # ntfsresize при уменьшении не пишет запасной загрузочный сектор (проверено на стенде:
        # на границе ФС и в конце раздела нули). ntfsfix создаёт его в конце уже нового раздела;
        # флаг «проверить диск при загрузке Windows» остаётся (его ставит и сам ntfsresize).
        cmd += f" && ntfsfix {q_dev}"
    return ShrinkPlan(new_mb, new_end, cmd)


# ------------------------------------------------------------ увеличение
def plan_grow(geom: Geometry, new_gib: float, max_end_b: int, fs: str, dev: str, parent: str,
              part_num: int, reformat: bool = False, label: str = "") -> ShrinkPlan:
    """Увеличение раздела за счёт свободного места ПОСЛЕ него: сначала таблица разделов, потом ФС."""
    new_mb = int(new_gib * 1024)
    new_end = geom.start_b + new_mb * MIB - 1
    if new_end <= geom.start_b + geom.size_b - 1:
        raise PlanError("Новый размер должен быть больше текущего")
    if new_end > max_end_b:
        raise PlanError("После раздела не хватает свободного места")
    fs_l = fs.lower()
    q_dev, q_par = shlex.quote(dev), shlex.quote(parent)
    if "ext" in fs_l:
        fs_cmd = f"{{ e2fsck -fy {q_dev}; [ $? -le 1 ]; }} && resize2fs {q_dev}"
    elif "ntfs" in fs_l:
        fs_cmd = f"printf 'y\\n' | ntfsresize -f {q_dev}"
    elif fs_l in ("vfat", "exfat"):
        # fatresize при увеличении ненадёжен (падает, делает ФС длиннее раздела): пересоздаём ФС с копией файлов
        return ShrinkPlan(new_mb, new_end, plan_rebuild(parent, dev, part_num, fs_l, label, new_end, new_mb * MIB))
    else:
        raise PlanError(f"Увеличение для {fs} не поддерживается")
    cmd = f"{_umount_guard(dev)}; parted -s {q_par} resizepart {part_num} {new_end}B && {fs_cmd}"
    return ShrinkPlan(new_mb, new_end, cmd)


# ------------------------------------------------------------- слияние
@dataclass(frozen=True)
class MergePlan:
    new_end_b: int
    command: str


def plan_merge(main: Geometry, sec: Geometry, fs: str, main_dev: str, sec_dev: str,
               parent: str, main_num: int, sec_num: int,
               tolerance: int = 2 * MIB, reformat: bool = False, label: str = "",
               keep_second: bool = False, folder: str = "", sec_fs: str = "") -> MergePlan:
    """Объединение: только с разделом, идущим сразу ПОСЛЕ основного."""
    gap = sec.start_b - (main.start_b + main.size_b)
    if gap < 0 or gap > tolerance:
        raise PlanError("Объединять можно только с разделом, который идёт сразу после выбранного")
    new_end = sec.end_b
    q = shlex.quote
    fs_l = fs.lower()
    if "ext" in fs_l:
        grow = f"e2fsck -fy {q(main_dev)} && resize2fs {q(main_dev)}"
    elif "ntfs" in fs_l:
        grow = f"printf 'y\\n' | ntfsresize -f {q(main_dev)}"
    else:
        grow = "true"
    if fs_l in ("vfat", "exfat"):
        return MergePlan(new_end, plan_rebuild(parent, main_dev, main_num, fs_l, label, new_end,
                                               new_end - main.start_b + 1, sec_dev, sec_num, sec_fs, keep_second, folder))
    umount_both = (f"sync && for x in {q(sec_dev)} {q(main_dev)}; do "
                   f"if findmnt -rn -S \"$x\" >/dev/null; then umount \"$x\" || exit 1; fi; done")
    core = (f"parted -s {q(parent)} rm {sec_num} && "
            f"parted -s {q(parent)} resizepart {main_num} {new_end}B && {grow}")
    if not keep_second:
        return MergePlan(new_end, f"{umount_both}; {core}")
    name = re.sub(r"[^\w.-]", "_", folder or "Merged", flags=re.UNICODE).strip("._") or "Merged"
    cp = "cp -rT --no-preserve=mode,ownership"
    # 1) файлы второго раздела копируются во временную папку (места должно хватить, иначе - отказ ДО любых изменений);
    # 2) раздел объединяется; 3) файлы кладутся в папку на объединённом разделе
    cmd = (f"{umount_both}; "
           f"tmp=$(mktemp -d /var/tmp/lss-merge.XXXXXX) && mkdir \"$tmp/src\" \"$tmp/data\" \"$tmp/dst\" && "
           f"mount -o ro {q(sec_dev)} \"$tmp/src\" && "
           f"used=$(df -B1 --output=used \"$tmp/src\" | tail -n1 | tr -d ' ') && "
           f"avail=$(df -B1 --output=avail /var/tmp | tail -n1 | tr -d ' ') && "
           f"{{ [ \"$avail\" -gt $((used + used / 10 + 104857600)) ] || "
           f"{{ echo 'Недостаточно свободного места в /var/tmp для временной копии файлов второго раздела'; "
           f"umount \"$tmp/src\"; rm -rf \"$tmp\"; exit 1; }}; }} && "
           f"{{ {cp} \"$tmp/src\" \"$tmp/data\" || {{ umount \"$tmp/src\"; rm -rf \"$tmp\"; exit 1; }}; }} && "
           f"umount \"$tmp/src\" && {{ {{ {core} && "
           f"partprobe {q(parent)} && udevadm settle && sleep 1 && "
           f"mount {q(main_dev)} \"$tmp/dst\" && mkdir -p \"$tmp/dst/\"{q(name)} && "
           f"{cp} \"$tmp/data\" \"$tmp/dst/\"{q(name)} && sync && umount \"$tmp/dst\"; }} || "
           f"{{ umount \"$tmp/dst\" 2>/dev/null; echo \"ОШИБКА после удаления второго раздела. Его файлы сохранены в $tmp/data - не удаляйте эту папку, пока не скопируете их\"; "
           f"exit 1; }}; }} && rm -rf \"$tmp\"")
    return MergePlan(new_end, cmd)
    if reformat:
        raise PlanError("Сохранить файлы второго раздела нельзя: первый раздел при этом форматируется заново")
    name = re.sub(r"[^\w.-]", "_", folder or "Merged", flags=re.UNICODE).strip("._") or "Merged"
    cp = "cp -rT --no-preserve=mode,ownership"

    def mopt(fsname: str, ro: bool) -> str:
        # FAT по умолчанию монтируется с iocharset=iso8859-1: русские имена файлов нельзя ни прочитать, ни создать
        opts = (["ro"] if ro else []) + (["iocharset=utf8"] if fsname.lower() == "vfat" else [])
        return f"-o {','.join(opts)} " if opts else ""
    # 1) файлы второго раздела копируются во временную папку (места должно хватить, иначе - отказ ДО любых изменений);
    # 2) раздел объединяется; 3) файлы кладутся в папку на объединённом разделе
    cmd = (f"{umount_both}; "
           f"tmp=$(mktemp -d /var/tmp/lss-merge.XXXXXX) && mkdir \"$tmp/src\" \"$tmp/data\" \"$tmp/dst\" && "
           f"mount {mopt(sec_fs, True)}{q(sec_dev)} \"$tmp/src\" && "
           f"used=$(df -B1 --output=used \"$tmp/src\" | tail -n1 | tr -d ' ') && "
           f"avail=$(df -B1 --output=avail /var/tmp | tail -n1 | tr -d ' ') && "
           f"{{ [ \"$avail\" -gt $((used + used / 10 + 104857600)) ] || "
           f"{{ echo 'Недостаточно свободного места в /var/tmp для временной копии файлов второго раздела'; "
           f"umount \"$tmp/src\"; rm -rf \"$tmp\"; exit 1; }}; }} && "
           f"{{ {cp} \"$tmp/src\" \"$tmp/data\" || {{ umount \"$tmp/src\"; rm -rf \"$tmp\"; exit 1; }}; }} && "
           f"umount \"$tmp/src\" && {{ {{ {core} && "
           f"partprobe {q(parent)} && udevadm settle && sleep 1 && "
           f"mount {mopt(fs, False)}{q(main_dev)} \"$tmp/dst\" && mkdir -p \"$tmp/dst/\"{q(name)} && "
           f"{cp} \"$tmp/data\" \"$tmp/dst/\"{q(name)} && sync && umount \"$tmp/dst\"; }} || "
           f"{{ umount \"$tmp/dst\" 2>/dev/null; echo \"ОШИБКА после удаления второго раздела. Его файлы сохранены в $tmp/data - не удаляйте эту папку, пока не скопируете их\"; "
           f"exit 1; }}; }} && rm -rf \"$tmp\"")
    return MergePlan(new_end, cmd)


# ------------------------------------------------------------ извлечение
def unmount_fuse_cmd(mp: str) -> str:
    """fusermount3, а при неудаче обычный umount; успех = код 0."""
    q = shlex.quote(mp)
    return (f"if mountpoint -q {q}; then "
            f"fusermount3 -uz {q} 2>/dev/null || {{ sync && umount {q}; }}; fi")


# ---------------------------------------------------------------- JPEG
def jpeg_end(data: bytes) -> int | None:
    """Длина JPEG с начала data или None, если файл повреждён/неполон.

    Идёт по сегментам до SOS, затем по сжатым данным до первого FFD9.
    Внутри сжатых данных FF всегда стоит перед 00 или RSTn (D0-D7).
    """
    n = len(data)
    if n < 4 or data[0:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= n:
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:          # заполняющие байты
            i += 1
            continue
        if marker == 0xD9:
            return i + 2
        if marker in (0x01,) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = int.from_bytes(data[i + 2:i + 4], "big")
        if seg_len < 2:
            return None
        i += 2 + seg_len
        if marker == 0xDA:          # SOS: дальше сжатые данные
            while i + 1 < n:
                if data[i] == 0xFF:
                    nxt = data[i + 1]
                    if nxt == 0xD9:
                        return i + 2
                    if nxt == 0x00 or 0xD0 <= nxt <= 0xD7 or nxt == 0xFF:
                        i += 2 if nxt != 0xFF else 1
                        continue
                    break           # другой маркер: продолжить разбор сегментов
                i += 1
            else:
                return None
    return None


# ------------------------------------------------- форматирование и метки
_MKFS = {
    "ext4": "mkfs.ext4 -F -L {label} {dev}",
    "ntfs": "mkfs.ntfs -f -L {label} {dev}",
    "exfat": "mkfs.exfat -L {label} {dev}",
    "vfat": "mkfs.vfat -F 32 -n {label11} {dev}",
    "hfsplus": "mkfs.hfsplus -v {label} {dev}",
}


def _umount_guard(dev: str) -> str:
    q = shlex.quote(dev)
    return f"if findmnt -rn -S {q} >/dev/null; then sync && umount {q} || exit 1; fi"


def plan_format(dev: str, fs: str, label: str) -> str:
    if fs not in _MKFS:
        raise PlanError(f"Формат {fs} не поддерживается")
    label = (label or "Volume").strip() or "Volume"
    cmd = _MKFS[fs].format(label=shlex.quote(label),
                           label11=shlex.quote(label[:11].upper()),
                           dev=shlex.quote(dev))
    return f"{_umount_guard(dev)}; {cmd}"


LABEL_MAX = {"ext2": 16, "ext3": 16, "ext4": 16, "ntfs": 128, "vfat": 11, "exfat": 15}


def plan_label(dev: str, fs: str, label: str) -> str:
    fs = fs.lower()
    if fs not in LABEL_MAX:
        raise PlanError(f"Смена метки для {fs or 'неизвестной ФС'} не поддерживается")
    if len(label.encode("utf-8")) > LABEL_MAX[fs] and fs.startswith(("ext", "vfat", "exfat")):
        raise PlanError(f"Метка слишком длинная (максимум {LABEL_MAX[fs]} байт для {fs})")
    if len(label) > LABEL_MAX[fs]:
        raise PlanError(f"Метка слишком длинная (максимум {LABEL_MAX[fs]} символов для {fs})")
    if "\n" in label or "\0" in label:
        raise PlanError("Метка содержит недопустимые символы")
    q_dev, q_lbl = shlex.quote(dev), shlex.quote(label)
    if fs.startswith("ext"):
        return f"e2label {q_dev} {q_lbl}"
    if fs == "ntfs":
        return f"{_umount_guard(dev)}; ntfslabel {q_dev} {q_lbl}"
    if fs == "vfat":
        return f"fatlabel {q_dev} {shlex.quote(label.upper())}"
    return f"exfatlabel {q_dev} {q_lbl}"


def plan_wipe(dev: str) -> str:
    """Быстрая зачистка: сигнатуры ФС + первые 64 МиБ нулями; dev экранирован."""
    q = shlex.quote(dev)
    return f"{_umount_guard(dev)}; wipefs -a {q} && dd if=/dev/zero of={q} bs=4M count=16 status=none"


# ------------------------------------------------------------ клонирование
def plan_clone(src: str, dst: str, src_size_b: int, dst_size_b: int,
               dst_mountpoint: str = "", dst_fstype: str = "", fs: str = "", fix: bool = False) -> str:
    """Побайтовая копия раздела src -> dst. fix: после копии новый UUID (ext) и растягивание ФС до раздела."""
    if src == dst:
        raise PlanError("Источник и приёмник совпадают")
    if dst_size_b < src_size_b:
        raise PlanError("Приёмник меньше источника")
    if is_protected(dst_mountpoint, dst_fstype):
        raise PlanError("Приёмник используется системой")
    qs, qd = shlex.quote(src), shlex.quote(dst)
    cmd = (f"sync && {_umount_guard(dst)} && {_umount_guard(src)} && "
           f"dd if={qs} of={qd} bs=4M conv=fsync status=none && partprobe {qd}")
    if fix:
        grow = dst_size_b - src_size_b >= MIB
        if fs.startswith("ext"):
            cmd += f" && {{ e2fsck -fy {qd}; [ $? -le 1 ]; }} && tune2fs -U random {qd}"
            if grow:
                cmd += f" && resize2fs {qd}"
        elif fs == "ntfs" and grow:
            cmd += f" && printf 'y\\n' | ntfsresize -f {qd}"
    return cmd


def plan_activate(parent: str, num: int, bk_dir: str, stamp: str, owner: str = "") -> str:
    """MBR: сделать основной раздел num активным (флаг у остальных снимается). Копия таблицы заранее."""
    if not 1 <= num <= 4:
        raise PlanError("Активным может быть только основной раздел (1-4)")
    q, q_bk = shlex.quote(parent), shlex.quote(bk_dir)
    cmd = (f"mkdir -p {q_bk} && sfdisk -d {q} > {q_bk}/{backup_name(parent, stamp, 'active')} && "
           f"sfdisk --activate {q} {num} && partprobe {q}")
    if owner:
        if not _OWNER_RE.match(owner):
            raise PlanError("Неверный владелец")
        cmd += _chown_tail(owner, q_bk)
    return cmd


# -------------------------------------------------------------- дубликаты
def find_duplicates(paths, chunk: int = 1024 * 1024):
    """Группы одинаковых файлов: сначала по размеру, затем SHA-256 всего файла.

    Символические ссылки и пустые файлы пропускаются. Возвращает список
    групп (списков путей), в каждой не меньше двух файлов.
    """
    import hashlib
    import os
    by_size: dict[int, list[str]] = {}
    for p in paths:
        try:
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            sz = os.path.getsize(p)
        except OSError:
            continue
        if sz > 0:
            by_size.setdefault(sz, []).append(p)
    groups = []
    for same in by_size.values():
        if len(same) < 2:
            continue
        by_hash: dict[str, list[str]] = {}
        for p in same:
            h = hashlib.sha256()
            try:
                with open(p, "rb") as f:
                    for block in iter(lambda: f.read(chunk), b""):
                        h.update(block)
            except OSError:
                continue
            by_hash.setdefault(h.hexdigest(), []).append(p)
        groups.extend(sorted(g) for g in by_hash.values() if len(g) > 1)
    return sorted(groups)


# --------------------------------------------------------------- бэкапы

_DEV_RE = re.compile(r"^[A-Za-z0-9]+$")          # sda, nvme0n1, mmcblk0, vda
_STAMP_RE = re.compile(r"^\d{8}_\d{6}$")


def backup_name(dev: str, stamp: str, tag: str = "") -> str:
    """<диск>_<ГГГГММДД>_<ЧЧММСС>[_<метка>].sfdisk, например sdb_20261211_030000_auto.sfdisk.

    Диск всегда первым: восстановление берёт его из имени файла. Прежние
    имена вида auto_sdb_... давали устройство /dev/auto и не восстанавливались.
    """
    base = dev.rstrip("/").split("/")[-1]
    if not _DEV_RE.match(base) or not _STAMP_RE.match(stamp):
        raise PlanError("Недопустимое имя диска или метка времени")
    tag = re.sub(r"[^A-Za-z0-9-]", "", tag)
    return f"{base}_{stamp}{'_' + tag if tag else ''}.sfdisk"


def parse_backup_name(fn: str):
    """-> (диск, метка времени, тег) или None, если имя не по формату."""
    if not fn.endswith(".sfdisk"):
        return None
    parts = fn[:-len(".sfdisk")].split("_")
    if len(parts) < 3 or not _DEV_RE.match(parts[0]):
        return None
    stamp = f"{parts[1]}_{parts[2]}"
    if not _STAMP_RE.match(stamp):
        return None
    return parts[0], stamp, "_".join(parts[3:])


def group_snapshots(filenames):
    """Группы файлов с одной меткой времени, новые первыми: [(stamp, [файлы])]."""
    groups: dict[str, list[str]] = {}
    for fn in sorted(filenames):
        p = parse_backup_name(fn)
        if p:
            groups.setdefault(p[1], []).append(fn)
    return sorted(groups.items(), key=lambda kv: kv[0], reverse=True)


def plan_restore_tables(files, bk_dir: str, protected_devs=(), owner: str = ""):
    """Команда отката таблиц разделов из снимков.

    Порядок: 1) бэкап текущего состояния; 2) для КАЖДОГО диска проверка, что это тот же диск
    (label-id в снимке и сейчас совпадают) - до того, как что-либо изменено; 3) сам откат."""
    if not files:
        raise PlanError("Нет файлов снимка")
    q_bk = shlex.quote(bk_dir)
    devs = []
    for fn in files:
        p = parse_backup_name(fn)
        if not p:
            raise PlanError(f"Неверное имя снимка: {fn}")
        if p[0] in protected_devs:
            raise PlanError(f"Диск {p[0]} содержит системные разделы")
        devs.append(p[0])
    steps = []
    for dev in devs:
        qd = shlex.quote("/dev/" + dev)
        steps.append(f"sfdisk -d {qd} > {q_bk}/{dev}_$(date +%Y%m%d_%H%M%S)_prerestore.sfdisk")
    for fn, dev in zip(files, devs):
        qd, qf = shlex.quote("/dev/" + dev), shlex.quote(bk_dir.rstrip("/") + "/" + fn)
        steps.append(
            f"cur=$(sfdisk -d {qd} | sed -n 's/^label-id: *//p'); old=$(sed -n 's/^label-id: *//p' {qf}); "
            f"if [ -n \"$cur\" ] && [ -n \"$old\" ] && [ \"$cur\" != \"$old\" ]; then "
            f"echo \"Диск {dev} - не тот, что в снимке (идентификатор таблицы отличается): откат отменён\"; exit 1; fi")
    for fn, dev in zip(files, devs):
        qd, qf = shlex.quote("/dev/" + dev), shlex.quote(bk_dir.rstrip("/") + "/" + fn)
        steps.append(f"sfdisk --force {qd} < {qf} && partprobe {qd}")
    cmd = f"mkdir -p {q_bk} && " + " && ".join(f"( {x} )" for x in steps)
    if owner:
        if not _OWNER_RE.match(owner):
            raise PlanError("Неверный владелец")
        cmd += _chown_tail(owner, q_bk)
    return cmd


def parse_sfdisk_dump(text: str) -> dict:
    """Разбор вывода `sfdisk -d`: {"label": "gpt"|"dos", "label_id": str, "parts": [(номер, начало_сектор, размер_секторов)]}."""
    out = {"label": "", "label_id": "", "parts": []}
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("label:"):
            out["label"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("label-id:"):
            out["label_id"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("/dev/") and ":" in ln:
            dev, rest = ln.split(":", 1)
            m_start = re.search(r"start=\s*(\d+)", rest)
            m_size = re.search(r"size=\s*(\d+)", rest)
            m_num = re.search(r"(\d+)$", dev.strip())
            if m_start and m_size and m_num:
                out["parts"].append((int(m_num.group(1)), int(m_start.group(1)), int(m_size.group(1))))
    return out


def plan_snapshot(devs, bk_dir: str, stamp: str, tag: str = "manual", strict: bool = True) -> str:
    """strict=False: диск, который не удалось прочитать (флешку вынули, картридер пуст), пропускается,
    а снимок остальных дисков всё равно делается. Пустой файл-пустышка не остаётся."""
    q_bk = shlex.quote(bk_dir)
    parts = [f"mkdir -p {q_bk}"]
    for dev in devs:
        f = f"{q_bk}/{backup_name(dev, stamp, tag)}"
        cmd = f"sfdisk -d {shlex.quote('/dev/' + dev)} > {f}"
        if not strict:
            cmd = f"{{ {cmd} && [ -s {f} ] || {{ rm -f {f}; echo {shlex.quote('skip ' + dev)}; }}; }}"
        parts.append(cmd)
    return " && ".join(parts)


# ----------------------------------------------- восстановление раздела
def plan_recover_partition(dev: str, pttype: str, label: str, start_b: int, end_b: int) -> str:
    """Создание записи раздела на найденном месте (данные не форматируются)."""
    if start_b < MIB:
        raise PlanError("Начало слишком близко к таблице разделов (< 1 МиБ)")
    if end_b <= start_b:
        raise PlanError("Конец раздела должен быть больше начала")
    pt = (pttype or "").lower()
    name = "primary" if pt in ("dos", "msdos", "mbr") else (label or "Recovered_Vol")
    start_al = (start_b // SECTOR) * SECTOR
    q = shlex.quote(dev)
    return (f"parted -s {q} mkpart {shlex.quote(name)} {start_al}B {end_b}B "
            f"&& sync && partprobe {q}")


# --------------------------------------------- скрыть / загрузочный флаг
_OWNER_RE = re.compile(r"^\d+:\d+$")


def _chown_tail(owner: str, q_bk: str) -> str:
    """Отдать бэкапы пользователю, НЕ скрывая код возврата основной команды."""
    return f"; rc=$?; chown -R {owner} {q_bk}; exit $rc"


def plan_delete(parent: str, part_dev: str, num: int, bk_dir: str, stamp: str, owner: str = "") -> str:
    """Удаление раздела: отмонтировать, сохранить таблицу (sfdisk -d), удалить, перечитать.

    owner = "uid:gid" - вернуть пользователю права на папку с копиями (скрипт идёт от root).
    """
    if num < 1:
        raise PlanError("Неверный номер раздела")
    q_par, q_bk = shlex.quote(parent), shlex.quote(bk_dir)
    cmd = (f"{_umount_guard(part_dev)}; mkdir -p {q_bk} && "
           f"sfdisk -d {q_par} > {q_bk}/{backup_name(parent, stamp, 'delete')} && "
           f"parted -s {q_par} rm {int(num)} && partprobe {q_par}")
    if owner:
        if not _OWNER_RE.match(owner):
            raise PlanError("Неверный владелец копии")
        cmd += _chown_tail(owner, q_bk)
    return cmd


def plan_toggle_hidden(parent: str, num: int, is_gpt: bool, hide: bool, fs: str = "") -> str:
    """GPT: бит 62 для любой ФС. MBR: parted умеет флаг hidden только для FAT/NTFS."""
    q = shlex.quote(parent)
    if is_gpt:
        return f"sgdisk -A {num}:{'set' if hide else 'clear'}:{GPT_HIDDEN_BIT} {q}"
    if not any(x in fs.lower() for x in ("fat", "ntfs")):
        raise PlanError("На диске MBR скрыть можно только раздел FAT или NTFS")
    return f"parted -s {q} set {num} hidden {'on' if hide else 'off'}"


# ------------------------------------------------------ тип таблицы диска
def plan_convert_table(dev: str, target: str, bk_dir: str, stamp: str) -> str:
    q, q_bk = shlex.quote(dev), shlex.quote(bk_dir)
    bk = f"mkdir -p {q_bk} && sfdisk -d {q} > {q_bk}/{backup_name(dev, stamp, 'convert')}"
    if target == "GPT":
        return f"{bk} && sgdisk -g {q} && partprobe {q}"
    if target == "MBR":
        return (f"{bk} && out=$(printf 'r\\ng\\ny\\nw\\ny\\n' | gdisk {q} 2>&1); partprobe {q}; udevadm settle; "
                f"if [ \"$(lsblk -ndo PTTYPE {q})\" = dos ]; then echo 'Таблица разделов: MBR'; "
                f"else printf '%s\\n' \"$out\"; exit 1; fi")
    raise PlanError("Тип таблицы: GPT или MBR")


def plan_factory_reset(dev: str, part_devs, size_b: int, fs: str, label: str, bk_dir: str, stamp: str,
                       owner: str = "", table: str = "msdos") -> str:
    """Диск «как с завода»: все разделы и сигнатуры стёрты, таблица MBR, один раздел на весь носитель с ФС.

    Порядок: бэкап таблицы; размонтирование; стирание сигнатур разделов и диска; обнуление начала и конца диска
    (там таблицы GPT/MBR и её копия); новая таблица и раздел; форматирование. Только для съёмных носителей (проверяет вызывающий)."""
    q, q_bk = shlex.quote(dev), shlex.quote(bk_dir)
    if table not in ("msdos", "gpt"):
        raise PlanError("Тип таблицы: GPT или MBR")
    if size_b < 64 * MIB:
        raise PlanError("Носитель слишком маленький")
    if "\n" in label or "\0" in label:
        raise PlanError("Метка содержит недопустимые символы")
    steps = [f"mkdir -p {q_bk}", f"(sfdisk -d {q} > {q_bk}/{backup_name(dev, stamp, 'usbwipe')} || true)", "sync"]
    for pd in list(part_devs) + [dev]:
        steps.append(_umount_guard(pd))
    steps.append("{ " + "; ".join(f"wipefs -a {shlex.quote(pd)} >/dev/null 2>&1" for pd in part_devs) + "; true; }" if part_devs else "true")
    tail_mib = size_b // MIB - 16
    steps += [f"wipefs -a {q}",
              f"dd if=/dev/zero of={q} bs=1M count=16 conv=fsync status=none",
              f"dd if=/dev/zero of={q} bs=1M seek={tail_mib} count=16 conv=fsync status=none",
              f"parted -s {q} mklabel {table} mkpart primary 1MiB 100%",
              f"partprobe {q}", "udevadm settle", "sleep 1"]
    new = part_dev_name(dev, 1)
    steps += [f"test -b {shlex.quote(new)}", plan_format(new, fs, label.strip() or "Volume")]
    cmd = " && ".join(steps)
    if owner:
        if not _OWNER_RE.match(owner):
            raise PlanError("Неверный владелец")
        cmd += _chown_tail(owner, q_bk)
    return cmd


def plan_init_gpt(dev: str, bk_dir: str, stamp: str, label: str = "NewDisk") -> str:
    q, q_bk = shlex.quote(dev), shlex.quote(bk_dir)
    part1 = f"{dev}p1" if dev[-1:].isdigit() else f"{dev}1"
    return (f"mkdir -p {q_bk} && (sfdisk -d {q} > {q_bk}/{backup_name(dev, stamp, 'init')} || true) && "
            f"parted -s {q} mklabel gpt mkpart primary ext4 0% 100% && partprobe {q} && sleep 1 && "
            f"mkfs.ext4 -F -L {shlex.quote(label)} {shlex.quote(part1)}")


# ------------------------------------------------- разделить том
def plan_split(parent: str, pttype: str, part_dev: str, num: int, geom: Geometry, new_gib: float,
               min_gib: float, fs: str, new_num: int, new_fs: str, new_label: str,
               bk_dir: str, stamp: str, owner: str = "") -> str:
    """Сжать раздел до new_gib и создать новый раздел в освободившемся месте (до прежнего конца)."""
    shrink = plan_shrink(geom, new_gib, min_gib, fs, part_dev, parent, num)
    st, en = align_range(shrink.new_end_b + 1, geom.start_b + geom.size_b - 1)
    create = plan_create(parent, pttype, new_num, st, en, new_fs, new_label, bk_dir, stamp)
    q, q_bk = shlex.quote(parent), shlex.quote(bk_dir)
    cmd = (f"mkdir -p {q_bk} && sfdisk -d {q} > {q_bk}/{backup_name(parent, stamp, 'split')} && "
           f"{{ {shrink.command}; }} && {{ {create}; }}")
    if owner:
        if not _OWNER_RE.match(owner):
            raise PlanError("Неверный владелец")
        cmd += _chown_tail(owner, q_bk)
    return cmd


# ------------------------------------------------- точка монтирования
_MOUNT_DENY_FS = ("", "swap", "crypto_LUKS", "LVM2_member", "linux_raid_member", "zfs_member", "bitlocker")


def check_mount_dir(path: str) -> str:
    """Допустимая папка для ручного монтирования (белый список корней); возвращает нормализованный путь."""
    import posixpath
    if not path or not path.startswith("/") or "\n" in path or "\0" in path:
        raise PlanError("Нужен абсолютный путь без служебных символов")
    if ".." in path.split("/"):
        raise PlanError("В пути не должно быть «..»")
    norm = posixpath.normpath(path)
    parts = norm.strip("/").split("/")
    ok = ((parts[0] == "run" and parts[:2] == ["run", "media"] and len(parts) >= 3)
          or (parts[0] == "home" and len(parts) >= 3)
          or (parts[0] in ("mnt", "media", "srv", "opt", "tmp") and len(parts) >= 2))
    if not ok:
        raise PlanError("Монтировать можно в /mnt, /media, /run/media, /srv, /opt, /tmp или в подпапку домашней папки")
    return norm


def plan_mount(dev: str, fs: str, mountdir: str, read_only: bool = False) -> str:
    if fs in _MOUNT_DENY_FS:
        raise PlanError(f"Раздел с типом «{fs or 'raw'}» смонтировать нельзя")
    d = shlex.quote(check_mount_dir(mountdir))
    q = shlex.quote(dev)
    opt = "-o ro " if read_only else ""
    return (f"if findmnt -rn -S {q} >/dev/null; then echo 'Раздел уже смонтирован'; exit 1; fi; "
            f"mkdir -p {d} && {{ [ -z \"$(ls -A {d})\" ] || {{ echo 'Папка не пуста: монтирование скрыло бы её содержимое'; exit 1; }}; }} "
            f"&& mount {opt}{q} {d}")


def plan_unmount(dev: str) -> str:
    q = shlex.quote(dev)
    return f"sync && umount {q}"


# ------------------------------------------------- проверка ошибок и TRIM
_CHECK = {"ext2": "e2fsck -fn {dev}", "ext3": "e2fsck -fn {dev}", "ext4": "e2fsck -fn {dev}",
          "ntfs": "ntfsfix -n {dev}", "vfat": "fsck.vfat -n {dev}", "exfat": "fsck.exfat -n {dev}"}
CHECK_TOOL = {"ext2": "e2fsck", "ext3": "e2fsck", "ext4": "e2fsck", "ntfs": "ntfsfix",
              "vfat": "fsck.vfat", "exfat": "fsck.exfat"}


def plan_check(dev: str, fs: str) -> str:
    """Проверка ФС БЕЗ исправлений (только чтение). Раздел должен быть размонтирован."""
    if fs not in _CHECK:
        raise PlanError(f"Проверка для «{fs or 'raw'}» не поддерживается")
    return f"{_umount_guard(dev)}; " + _CHECK[fs].format(dev=shlex.quote(dev))


def plan_trim(mounts) -> str:
    real = [m for m in mounts if m and not m.startswith("[")]
    if not real:
        raise PlanError("Нет точки монтирования")
    return " && ".join(f"fstrim -v -- {shlex.quote(m)}" for m in real)


# ------------------------------------------------- создание раздела
_PARTED_FS = {"ext4": "ext4", "ntfs": "ntfs", "exfat": "ntfs", "vfat": "fat32", "hfsplus": "hfs+", "none": ""}


def part_dev_name(dev: str, num: int) -> str:
    return f"{dev}p{num}" if dev[-1:].isdigit() else f"{dev}{num}"


def align_range(free_start_b: int, free_end_b: int, size_b: int | None = None):
    """Границы нового раздела по сетке 1 МиБ внутри свободного места: (start, end) байт, end включительно.
    size_b=None - занять всё свободное место."""
    start = -(-free_start_b // MIB) * MIB
    limit = ((free_end_b + 1) // MIB) * MIB - 1          # последний байт, оставляющий целые МиБ
    if limit - start + 1 < MIB:
        raise PlanError("Свободное место меньше 1 МиБ")
    if size_b is None:
        return start, limit
    size = (size_b // MIB) * MIB
    if size < MIB:
        raise PlanError("Размер раздела меньше 1 МиБ")
    if start + size - 1 > limit:
        raise PlanError("Раздел не помещается в свободное место")
    return start, start + size - 1


def plan_create(dev: str, pttype: str, num: int, start_b: int, end_b: int, fs: str, label: str,
                bk_dir: str, stamp: str, owner: str = "") -> str:
    """Новый раздел номер num в [start_b, end_b] + (по желанию) файловая система. Бэкап таблицы заранее."""
    if pttype not in ("gpt", "dos"):
        raise PlanError("Поддерживаются только таблицы GPT и MBR")
    if fs not in _PARTED_FS:
        raise PlanError(f"Файловая система {fs} не поддерживается")
    if not 1 <= num <= (128 if pttype == "gpt" else 4):
        raise PlanError("Нет свободного номера раздела" + (" (в MBR максимум 4 основных)" if pttype == "dos" else ""))
    if start_b % MIB or (end_b + 1) % MIB or end_b <= start_b:
        raise PlanError("Границы раздела должны быть кратны 1 МиБ")
    if "\n" in label or "\0" in label:
        raise PlanError("Метка содержит недопустимые символы")
    if fs in LABEL_MAX and len(label.encode("utf-8")) > LABEL_MAX[fs]:
        raise PlanError(f"Метка слишком длинная (максимум {LABEL_MAX[fs]} для {fs})")
    q, q_bk = shlex.quote(dev), shlex.quote(bk_dir)
    name = "primary" if pttype == "dos" else shlex.quote(label.strip() or "primary")
    pfs = _PARTED_FS[fs]
    bk = f"{q_bk}/{backup_name(dev, stamp, 'create')}"
    cmd = (f"mkdir -p {q_bk} && sfdisk -d {q} > {bk} && "
           f"parted -s -a none {q} mkpart {name} {pfs + ' ' if pfs else ''}{start_b}B {end_b}B && "
           f"partprobe {q} && udevadm settle")
    if fs != "none":
        new = part_dev_name(dev, num)
        cmd += f" && sleep 1 && test -b {shlex.quote(new)} && {plan_format(new, fs, label.strip() or 'Volume')}"
    if owner:
        if not _OWNER_RE.match(owner):
            raise PlanError("Неверный владелец")
        cmd += _chown_tail(owner, q_bk)
    return cmd


# ------------------------------------------------- минимальный размер ФС
def probe_min_script(fs: str, dev: str, reformat: bool = False) -> str:
    """Скрипт (от root), печатающий данные о минимальном размере ФС. Ничего не меняет."""
    q = shlex.quote(dev)
    fs_l = fs.lower()
    if reformat and fs_l in ("vfat", "exfat"):
        return "echo REFORMAT"
    if fs_l == "vfat":
        return f"LC_ALL=C fatresize -i {q} 2>&1"
    if "ext" in fs_l:
        return (f"LC_ALL=C resize2fs -P {q} 2>&1; "
                f"LC_ALL=C dumpe2fs -h {q} 2>&1 | grep -i '^Block size'")
    if "ntfs" in fs_l:
        return f"LC_ALL=C ntfsresize -i -f {q} 2>&1"
    raise PlanError(f"Сжатие для {fs} не поддерживается")


def parse_min_size(fs: str, lines) -> int:
    """Минимальный размер ФС в байтах из вывода probe_min_script."""
    import re
    text = "\n".join(lines)
    if "REFORMAT" in text:
        return 0                  # раздел создаётся заново: «занятого» места нет
    if fs.lower() == "vfat":
        m = re.search(r"Min size:\s*(\d+)", text)
        if m:
            return int(m.group(1))
    if "ext" in fs.lower():
        m = re.search(r"Estimated minimum size of the filesystem:\s*(\d+)", text)
        b = re.search(r"Block size:\s*(\d+)", text, re.I)
        if m and b:
            return int(m.group(1)) * int(b.group(1))
    elif "ntfs" in fs.lower():
        m = re.search(r"You might resize at\s+(\d+)\s+bytes", text)
        if m:
            return int(m.group(1))
    raise PlanError("Не удалось определить минимальный размер файловой системы "
                    "(для NTFS раздел должен быть размонтирован и без ошибок)")


def min_gib_with_margin(min_bytes: int) -> float:
    """Нижняя граница для ползунка: минимум + 5% + 0.1 ГиБ запаса."""
    return min_bytes / GIB * 1.05 + 0.1
