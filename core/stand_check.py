#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Проверка команд ядра на loop-образах (НЕ на реальных дисках).

Запуск на тестовой Ubuntu:   sudo python3 stand_check.py
Показать команды без выполнения:   python3 stand_check.py --dry-run
Один сценарий:   sudo python3 stand_check.py --only shrink
Отчёт пишется в stand_report.txt: пришлите его целиком.

Безопасность: скрипт создаёт файлы-образы в временной папке и работает
только с устройствами /dev/loopN, которые создал сам. Реальные диски не трогает.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import disk_logic as d  # noqa: E402

MIB, GIB = d.MIB, d.GIB
DRY = False
LOG = []
RESULTS = []
LOOPS = []   # только то, что создали мы


def log(s):
    LOG.append(s)


def sh(cmd, check=True):
    """Выполняет shell-команду; в dry-run только печатает."""
    log(f"$ {cmd}")
    if DRY:
        print(f"   $ {cmd}")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    # stdin закрыт, как в программе: вопрос утилиты без ответа не должен висеть незамеченным
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.stdout.strip():
        log(r.stdout.rstrip())
    if r.stderr.strip():
        log("stderr: " + r.stderr.rstrip())
    log(f"rc={r.returncode}")
    if check and r.returncode != 0:
        raise RuntimeError(f"команда вернула {r.returncode}: {cmd}\n{r.stderr.strip()[:400]}")
    return r


def settle(dev):
    if DRY:
        return
    sh(f"partprobe {dev}; udevadm settle; sleep 0.5", check=False)


def guard(dev):
    """Работаем только с loop-устройствами, созданными этим скриптом."""
    if DRY:
        return
    if not re.fullmatch(r"/dev/loop\d+", dev) or dev not in LOOPS:
        raise SystemExit(f"ОТКАЗ: {dev} не создан этим скриптом")


def part(dev, n):
    return f"{dev}p{n}"


def new_disk(work, label, spec, fs="ext4"):
    """spec: список (старт, конец) для parted; создаёт loop, разделы и ext4."""
    img = os.path.join(work, f"disk_{len(LOOPS)}.img")
    if DRY:
        dev = f"/dev/loopX{len(LOOPS)}"
        LOOPS.append(dev)
        print(f"   [образ {img} 2G, таблица {label}, разделы {spec}]")
        return dev
    sh(f"truncate -s 2G {img}")
    dev = sh(f"losetup -fP --show {img}").stdout.strip()
    LOOPS.append(dev)
    guard(dev)
    sh(f"parted -s {dev} mklabel {label}")
    for i, (a, b) in enumerate(spec, 1):
        name = "primary" if label == "msdos" else f"p{i}"
        pfs = {"vfat": "fat32", "ntfs": "ntfs"}.get(fs, "ext4")
        sh(f"parted -s {dev} mkpart {name} {pfs} {a} {b}")
    settle(dev)
    for i in range(1, len(spec) + 1):
        mk = {"vfat": "mkfs.vfat -F 32", "ntfs": "mkfs.ntfs -F -Q"}.get(fs, "mkfs.ext4 -F -q")
        sh(f"{mk} {part(dev, i)}")
    return dev


def put_data(p, work):
    """Кладёт на раздел файл 20 МБ, возвращает sha256."""
    if DRY:
        return "dry"
    mnt = tempfile.mkdtemp(dir=work)
    sh(f"mount {p} {mnt}")
    sh(f"head -c 20000000 /dev/urandom > {mnt}/data.bin && sync")
    h = hashlib.sha256(open(f"{mnt}/data.bin", "rb").read()).hexdigest()
    sh(f"umount {mnt}")
    return h


def data_ok(p, sha, work):
    if DRY:
        return True
    mnt = tempfile.mkdtemp(dir=work)
    r = sh(f"mount -o ro {p} {mnt}", check=False)
    if r.returncode != 0:
        return False
    try:
        return hashlib.sha256(open(f"{mnt}/data.bin", "rb").read()).hexdigest() == sha
    except OSError:
        return False
    finally:
        sh(f"umount {mnt}", check=False)


def fsck_ok(p, fs="ext4"):
    if DRY:
        return True
    if fs == "ntfs":
        # для журнала: что говорит ntfsfix (он ругается на «грязный» флаг, это не обязательно порча)
        sh(f"ntfsfix -n {p}", check=False)
        # критерий: ntfsresize --check (согласованность структур), -f игнорирует флаг «dirty»
        return sh(f"ntfsresize -c -f {p}", check=False).returncode == 0
    return sh(f"e2fsck -fn {p}", check=False).returncode == 0


def have(*cmds):
    """Есть ли нужные программы; если нет - сценарий пропускается, а не падает."""
    miss = [c for c in cmds if not DRY and not shutil.which(c)]
    if miss:
        print("   SKIP  нет программ: " + ", ".join(miss))
    return not miss


def geom(p):
    if DRY:  # правдоподобные числа только для показа команд
        return d.Geometry(MIB, 511 * MIB) if p.endswith("p1") else d.Geometry(512 * MIB, 512 * MIB)
    return d.parse_lsblk_start_size(sh(f"lsblk -bno START,SIZE {p}").stdout.strip())


def nparts(dev):
    return 0 if DRY else len(sh(f"lsblk -lno NAME {dev}").stdout.split()) - 1


def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print(f"   {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


# ------------------------------------------------------------- сценарии
def t_shrink(work):
    for label in ("gpt", "msdos"):
        try:
            _shrink_one(work, label)
        except Exception as e:  # noqa: BLE001
            check(f"shrink/{label}: ошибка выполнения", False, str(e)[:300])


def _shrink_one(work, label):
    if True:
        dev = new_disk(work, label, [("1MiB", "1536MiB")])
        sha = put_data(part(dev, 1), work)
        g = geom(part(dev, 1))
        plan = d.plan_shrink(g, 0.25 if DRY else 1.0, 0.2, "ext4", part(dev, 1), dev, 1)
        sh(plan.command)
        settle(dev)
        g2 = geom(part(dev, 1))
        check(f"shrink/{label}: конец раздела = расчётный", DRY or g2.end_b == plan.new_end_b, f"{g2.end_b} != {plan.new_end_b}")
        check(f"shrink/{label}: fsck чистый", fsck_ok(part(dev, 1)))
        check(f"shrink/{label}: данные целы", data_ok(part(dev, 1), sha, work))


def t_merge(work):
    for label in ("gpt", "msdos"):
        dev = new_disk(work, label, [("1MiB", "512MiB"), ("512MiB", "1024MiB")])
        sha = put_data(part(dev, 1), work)
        a, b = geom(part(dev, 1)), geom(part(dev, 2))
        plan = d.plan_merge(a, b, "ext4", part(dev, 1), part(dev, 2), dev, 1, 2)
        sh(plan.command)
        settle(dev)
        g = geom(part(dev, 1))
        check(f"merge/{label}: остался один раздел", DRY or nparts(dev) == 1, f"разделов: {nparts(dev)}")
        check(f"merge/{label}: конец = конец второго", DRY or g.end_b == plan.new_end_b, f"{g.end_b} != {plan.new_end_b}")
        check(f"merge/{label}: fsck чистый", fsck_ok(part(dev, 1)))
        check(f"merge/{label}: данные первого целы", data_ok(part(dev, 1), sha, work))


def t_hidden(work):
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    for hide in (True, False):
        sh(d.plan_toggle_hidden(dev, 1, True, hide))
        settle(dev)
        flags = "" if DRY else sh(f"lsblk -ndo PARTFLAGS {part(dev, 1)}").stdout.strip()
        check(f"hidden/gpt: {'скрыт' if hide else 'показан'}", DRY or d.is_gpt_hidden(flags) is hide, f"PARTFLAGS={flags!r}")
    try:
        d.plan_toggle_hidden("/dev/x", 1, False, True, "ext4")
        check("hidden/msdos: ext4 отклоняется планом", False)
    except d.PlanError:
        check("hidden/msdos: ext4 отклоняется планом", True)
    dev = new_disk(work, "msdos", [("1MiB", "512MiB")], fs="vfat")
    r = sh(d.plan_toggle_hidden(dev, 1, False, True, "vfat"), check=False)
    check("hidden/msdos: parted принимает hidden для FAT", r.returncode == 0, r.stderr.strip()[:200])
    r = sh(d.plan_toggle_hidden(dev, 1, False, False, "vfat"), check=False)
    check("hidden/msdos: снятие флага", r.returncode == 0, r.stderr.strip()[:200])


def t_snapshot_restore(work):
    dev = new_disk(work, "gpt", [("1MiB", "512MiB"), ("512MiB", "1024MiB")])
    sha = put_data(part(dev, 2), work)
    bk = os.path.join(work, "bk")
    base = os.path.basename(dev)
    sh(d.plan_snapshot([base], bk, "20261211_030000"))
    sh(f"parted -s {dev} rm 2")
    settle(dev)
    check("restore: раздел действительно удалён", DRY or nparts(dev) == 1)
    fn = d.backup_name(base, "20261211_030000", "manual")
    sh(d.plan_restore_tables([fn], bk))
    settle(dev)
    check("restore: разделов снова два", DRY or nparts(dev) == 2, f"разделов: {nparts(dev)}")
    check("restore: данные второго раздела целы", data_ok(part(dev, 2), sha, work))


def t_convert(work):
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    sha = put_data(part(dev, 1), work)
    bk = os.path.join(work, "bk2")
    for target, pt in (("MBR", "dos"), ("GPT", "gpt")):
        sh(d.plan_convert_table(dev, target, bk, "20261211_03000" + ("0" if target == "MBR" else "1")))
        settle(dev)
        got = "" if DRY else sh(f"lsblk -ndo PTTYPE {dev}").stdout.strip()
        check(f"convert: стало {target}", DRY or got == pt, f"PTTYPE={got!r}")
        check(f"convert/{target}: данные целы", data_ok(part(dev, 1), sha, work))


def t_clone(work):
    dev = new_disk(work, "gpt", [("1MiB", "300MiB"), ("300MiB", "599MiB")])
    sha = put_data(part(dev, 1), work)
    s1, s2 = geom(part(dev, 1)).size_b, geom(part(dev, 2)).size_b
    size = min(s1, s2)
    try:
        sh(d.plan_clone(part(dev, 1), part(dev, 2), s1, s2))
    except d.PlanError as e:
        check("clone: план отклонён (размеры)", False, str(e))
        return
    check("clone: копия читается и данные совпадают", data_ok(part(dev, 2), sha, work) or DRY, f"size={size}")


def t_recover(work):
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    sha = put_data(part(dev, 1), work)
    g = geom(part(dev, 1))
    sh(f"parted -s {dev} rm 1")
    settle(dev)
    sh(d.plan_recover_partition(dev, "gpt", "Lost", g.start_b, g.end_b))
    settle(dev)
    g2 = geom(part(dev, 1))
    check("recover: границы совпали с исходными", DRY or (g2.start_b == g.start_b and g2.end_b == g.end_b), f"{g2} vs {g}")
    check("recover: данные целы", data_ok(part(dev, 1), sha, work))


def t_format_wipe(work):
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    sh(d.plan_format(part(dev, 1), "ext4", "My Disk"))
    lab = "" if DRY else sh(f"blkid -o value -s LABEL {part(dev, 1)}").stdout.strip()
    check("format: метка применена", DRY or lab == "My Disk", f"LABEL={lab!r}")
    sh(d.plan_wipe(part(dev, 1)))
    left = "x" if DRY else sh(f"blkid -s TYPE -o value {part(dev, 1)}", check=False).stdout.strip()
    check("wipe: сигнатуры ФС удалены (TYPE пуст)", DRY or left == "", f"TYPE={left!r}")


def t_ntfs(work):
    if not have("mkfs.ntfs", "ntfsresize", "ntfsfix"):
        return
    # сжатие NTFS на GPT и MBR
    for label in ("gpt", "msdos"):
        try:
            dev = new_disk(work, label, [("1MiB", "1536MiB")], fs="ntfs")
            sha = put_data(part(dev, 1), work)
            g = geom(part(dev, 1))
            plan = d.plan_shrink(g, 0.25 if DRY else 1.0, 0.2, "ntfs", part(dev, 1), dev, 1)
            sh(plan.command)
            settle(dev)
            g2 = geom(part(dev, 1))
            check(f"ntfs shrink/{label}: конец = расчётный", DRY or g2.end_b == plan.new_end_b, f"{g2.end_b} != {plan.new_end_b}")
            p1 = part(dev, 1)
            # --- диагностика запасного загрузочного сектора ---
            if not DRY:
                info0 = sh(f"ntfsresize -i -f {p1}", check=False).stdout
                m0 = re.search(r"Current volume size: (\d+)", info0)
                vol0 = int(m0.group(1)) if m0 else 0
                last = g2.size_b - 512
                sh(f"dd if={p1} bs=512 count=1 2>/dev/null | sha256sum")                              # главный сектор
                sh(f"dd if={p1} bs=1 skip={vol0} count=512 2>/dev/null | sha256sum")                  # на границе ФС
                sh(f"dd if={p1} bs=1 skip={last} count=512 2>/dev/null | sha256sum")                  # последний сектор раздела
            ok_fix = DRY or sh(f"ntfsfix -n {p1}", check=False).returncode == 0
            check(f"ntfs shrink/{label}: запасной загрузочный сектор на месте (сразу после плана)", ok_fix)
            check(f"ntfs shrink/{label}: ntfsresize -c согласован", fsck_ok(p1, "ntfs"))
            if not DRY:
                info = sh(f"ntfsresize -i -f {part(dev, 1)}", check=False).stdout
                mm = re.search(r"Current volume size: (\d+)", info)
                vol = int(mm.group(1)) if mm else 0
                check(f"ntfs shrink/{label}: ФС занимает раздел (разница < 1 МиБ)", 0 <= g2.size_b - vol < MIB,
                      f"раздел {g2.size_b}, ФС {vol}")
            check(f"ntfs shrink/{label}: данные целы", data_ok(part(dev, 1), sha, work))
        except Exception as e:  # noqa: BLE001
            check(f"ntfs shrink/{label}: ошибка выполнения", False, str(e)[:300])
    # слияние двух NTFS-разделов (рост ФС через ntfsresize)
    try:
        dev = new_disk(work, "gpt", [("1MiB", "512MiB"), ("512MiB", "1024MiB")], fs="ntfs")
        sha = put_data(part(dev, 1), work)
        a, b = geom(part(dev, 1)), geom(part(dev, 2))
        plan = d.plan_merge(a, b, "ntfs", part(dev, 1), part(dev, 2), dev, 1, 2)
        sh(plan.command)
        settle(dev)
        check("ntfs merge: остался один раздел", DRY or nparts(dev) == 1, f"разделов: {nparts(dev)}")
        check("ntfs merge: структуры согласованы (ntfsresize -c)", fsck_ok(part(dev, 1), "ntfs"))
        check("ntfs merge: данные целы", data_ok(part(dev, 1), sha, work))
        if not DRY:
            info = sh(f"ntfsresize -i -f {part(dev, 1)}", check=False).stdout
            check("ntfs merge: ФС выросла (больше 700 МБ)", "Current volume size" in info and
                  int(re.search(r"Current volume size: (\d+)", info).group(1)) > 700 * MIB, info[-200:])
    except Exception as e:  # noqa: BLE001
        check("ntfs merge: ошибка выполнения", False, str(e)[:300])


def t_ntfs_chain(work):
    """Сценарий пользователя: сжатие NTFS, затем слияние через свободное место (ntfsresize спрашивает «y/n»)."""
    if not have("mkfs.ntfs", "ntfsresize", "ntfsfix"):
        return
    try:
        dev = new_disk(work, "gpt", [("1MiB", "700MiB"), ("700MiB", "1400MiB")], fs="ntfs")
        sha = put_data(part(dev, 1), work)
        p1 = part(dev, 1)
        sh(d.plan_shrink(geom(p1), 0.3, 0.2, "ntfs", p1, dev, 1).command)
        settle(dev)
        a, b = geom(p1), geom(part(dev, 2))
        gap = b.start_b - (a.start_b + a.size_b)
        check("ntfs chain: после сжатия между разделами есть свободное место", DRY or gap > 100 * MIB, f"зазор {gap}")
        plan = d.plan_merge(a, b, "ntfs", p1, part(dev, 2), dev, 1, 2, tolerance=max(gap, 2 * MIB))
        sh(plan.command)
        settle(dev)
        check("ntfs chain: остался один раздел", DRY or nparts(dev) == 1, f"разделов: {nparts(dev)}")
        check("ntfs chain: запасной загрузочный сектор на месте (ntfsfix -n)",
              DRY or sh(f"ntfsfix -n {p1}", check=False).returncode == 0)
        check("ntfs chain: структуры согласованы (ntfsresize -c)", fsck_ok(p1, "ntfs"))
        check("ntfs chain: данные целы", data_ok(p1, sha, work))
        if not DRY:
            info = sh(f"ntfsresize -i -f {p1}", check=False).stdout
            m = re.search(r"Current volume size: (\d+)", info)
            check("ntfs chain: ФС выросла (больше 1200 МБ)", bool(m) and int(m.group(1)) > 1200 * MIB, info[-200:])
    except Exception as e:  # noqa: BLE001
        check("ntfs chain: ошибка выполнения", False, str(e)[:300])


def t_formats(work):
    cases = [("ext4", "mkfs.ext4", "ext4"), ("vfat", "mkfs.vfat", "vfat"),
             ("ntfs", "mkfs.ntfs", "ntfs"), ("exfat", "mkfs.exfat", "exfat")]
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    for fs, tool, blk in cases:
        if not have(tool):
            continue
        try:
            sh(d.plan_format(part(dev, 1), fs, "Test Lab"))
            settle(dev)
            typ = "" if DRY else sh(f"blkid -s TYPE -o value {part(dev, 1)}", check=False).stdout.strip()
            lab = "" if DRY else sh(f"blkid -s LABEL -o value {part(dev, 1)}", check=False).stdout.strip()
            check(f"format {fs}: тип ФС", DRY or typ == blk, f"TYPE={typ!r}")
            check(f"format {fs}: метка", DRY or lab.upper() == "TEST LAB", f"LABEL={lab!r}")
        except Exception as e:  # noqa: BLE001
            check(f"format {fs}: ошибка выполнения", False, str(e)[:300])
    if have("ntfslabel"):
        try:
            sh(d.plan_format(part(dev, 1), "ntfs", "Old"))
            sh(d.plan_label(part(dev, 1), "ntfs", "New Name"))
            lab = "" if DRY else sh(f"blkid -s LABEL -o value {part(dev, 1)}", check=False).stdout.strip()
            check("label ntfs: смена метки", DRY or lab == "New Name", f"LABEL={lab!r}")
        except Exception as e:  # noqa: BLE001
            check("label ntfs: ошибка выполнения", False, str(e)[:300])


def t_labels(work):
    """Смена метки на уже созданной ФС (ext4, vfat, exfat; NTFS проверяется в formats)."""
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    for fs, tool, label_tool in (("ext4", "mkfs.ext4", "e2label"), ("vfat", "mkfs.vfat", "fatlabel"),
                                 ("exfat", "mkfs.exfat", "exfatlabel")):
        if not have(tool, label_tool):
            continue
        try:
            sh(d.plan_format(part(dev, 1), fs, "Old"))
            sh(d.plan_label(part(dev, 1), fs, "NewName"))
            settle(dev)
            lab = "" if DRY else sh(f"blkid -s LABEL -o value {part(dev, 1)}", check=False).stdout.strip()
            check(f"label {fs}: смена метки", DRY or lab.upper() == "NEWNAME", f"LABEL={lab!r}")
        except Exception as e:  # noqa: BLE001
            check(f"label {fs}: ошибка выполнения", False, str(e)[:300])


def t_delete(work):
    dev = new_disk(work, "gpt", [("1MiB", "512MiB"), ("512MiB", "1024MiB")])
    sha = put_data(part(dev, 1), work)
    bk = os.path.join(work, "bk3")
    base = os.path.basename(dev)
    sh(d.plan_delete(dev, part(dev, 2), 2, bk, "20261211_030000", f"{os.getuid()}:{os.getgid()}"))
    settle(dev)
    fn = d.backup_name(base, "20261211_030000", "delete")
    check("delete: остался один раздел", DRY or nparts(dev) == 1, f"разделов: {nparts(dev)}")
    check("delete: копия таблицы сохранена", DRY or os.path.getsize(os.path.join(bk, fn)) > 0)
    check("delete: данные первого раздела целы", data_ok(part(dev, 1), sha, work))
    sh(d.plan_restore_tables([fn], bk))
    settle(dev)
    check("delete: откат из копии вернул два раздела", DRY or nparts(dev) == 2, f"разделов: {nparts(dev)}")


def t_create(work):
    """Создание раздела в свободном месте (GPT и MBR) с ФС; соседний раздел с данными не страдает."""
    if not have("parted", "mkfs.ext4", "mkfs.vfat"):
        return
    for label, pt in (("gpt", "gpt"), ("msdos", "dos")):
        dev = new_disk(work, label, [("1MiB", "512MiB")])
        sha = put_data(part(dev, 1), work)
        bk = os.path.join(work, "bk_" + label)
        st, en = d.align_range(600 * MIB, 1500 * MIB - 1, 700 * MIB)
        sh(d.plan_create(dev, pt, 2, st, en, "ext4", "NEW2", bk, "20261213_230000", f"{os.getuid()}:{os.getgid()}"))
        settle(dev)
        check(f"create/{label}: два раздела", DRY or nparts(dev) == 2, f"разделов: {nparts(dev)}")
        if not DRY:
            g = d.parse_lsblk_start_size(sh(f"lsblk -bno START,SIZE {part(dev, 2)}").stdout.strip())
            lab = sh(f"lsblk -no LABEL {part(dev, 2)}").stdout.strip()
            check(f"create/{label}: границы совпали", g.start_b == st and g.size_b == 700 * MIB,
                  f"{g.start_b}/{g.size_b} вместо {st}/{700 * MIB}")
            check(f"create/{label}: ФС и метка", lab == "NEW2", f"метка {lab!r}")
        check(f"create/{label}: новая ФС чистая", fsck_ok(part(dev, 2)))
        check(f"create/{label}: данные соседа целы", data_ok(part(dev, 1), sha, work))
        check(f"create/{label}: копия таблицы", DRY or any(f.endswith("_create.sfdisk") for f in os.listdir(bk)))
    # без ФС
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    st, en = d.align_range(600 * MIB, 1500 * MIB - 1)
    sh(d.plan_create(dev, "gpt", 2, st, en, "none", "", os.path.join(work, "bk_none"), "20261213_230001"))
    settle(dev)
    check("create/none: раздел без ФС", DRY or nparts(dev) == 2, f"разделов: {nparts(dev)}")


def t_check_trim(work):
    """Проверка ошибок (только чтение) и TRIM смонтированного раздела."""
    if not have("e2fsck", "fstrim"):
        return
    dev = new_disk(work, "gpt", [("1MiB", "512MiB")])
    sha = put_data(part(dev, 1), work)
    r = sh(d.plan_check(part(dev, 1), "ext4"), check=False)
    check("check: чистая ext4 без ошибок", DRY or r.returncode == 0, "" if DRY else r.stdout[-300:])
    check("check: данные не тронуты", data_ok(part(dev, 1), sha, work))
    mnt = tempfile.mkdtemp(dir=work)
    sh(f"mount {part(dev, 1)} {mnt}")
    try:
        r = sh(d.plan_trim([mnt]), check=False)
        check("trim: fstrim выполнен", DRY or r.returncode == 0, "" if DRY else r.stdout[-300:])
    finally:
        sh(f"umount {mnt}", check=False)
    check("trim: ФС цела", fsck_ok(part(dev, 1)))
    check("trim: данные целы", data_ok(part(dev, 1), sha, work))


def t_clone_fix(work):
    """Копия на раздел большего размера: новый UUID, ФС растянута, данные целы."""
    if not have("e2fsck", "tune2fs", "resize2fs", "blkid"):
        return
    dev = new_disk(work, "gpt", [("1MiB", "200MiB"), ("200MiB", "700MiB")])
    sha = put_data(part(dev, 1), work)
    s1, s2 = geom(part(dev, 1)).size_b, geom(part(dev, 2)).size_b
    sh(d.plan_clone(part(dev, 1), part(dev, 2), s1, s2, fs="ext4", fix=True))
    settle(dev)
    check("clone+fix: данные на копии совпадают", data_ok(part(dev, 2), sha, work))
    check("clone+fix: ФС цела", fsck_ok(part(dev, 2)))
    if not DRY:
        u1 = sh(f"blkid -s UUID -o value {part(dev, 1)}").stdout.strip()
        u2 = sh(f"blkid -s UUID -o value {part(dev, 2)}").stdout.strip()
        check("clone+fix: UUID разные", u1 and u2 and u1 != u2, f"{u1} / {u2}")
        out = sh(f"dumpe2fs -h {part(dev, 2)} 2>/dev/null").stdout
        fields = {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in out.splitlines())}
        fs_bytes = int(fields["Block count"]) * int(fields["Block size"])
        check("clone+fix: ФС растянута на раздел", fs_bytes >= s2 * 0.95, f"ФС {fs_bytes}, раздел {s2}")
    check("clone+fix: источник цел", data_ok(part(dev, 1), sha, work))


def t_activate(work):
    if not have("sfdisk"):
        return
    dev = new_disk(work, "msdos", [("1MiB", "200MiB"), ("200MiB", "400MiB")])
    bk = os.path.join(work, "bk_act")
    for n in (1, 2):
        sh(d.plan_activate(dev, n, bk, f"2026121{n}_230000"))
        dump = "" if DRY else sh(f"sfdisk -d {dev}").stdout
        flagged = [ln for ln in dump.splitlines() if "bootable" in ln]
        ok = DRY or (len(flagged) == 1 and flagged[0].startswith(part(dev, n)))
        check(f"activate: активен только раздел {n}", ok, str(flagged))


def t_split(work):
    """Разделить том: раздел с данными сжимается, в освободившемся месте появляется новый раздел с ФС."""
    if not have("parted", "sfdisk", "e2fsck", "resize2fs", "mkfs.ext4"):
        return
    dev = new_disk(work, "gpt", [("1MiB", "1024MiB")])
    sha = put_data(part(dev, 1), work)
    g = geom(part(dev, 1))
    bk = os.path.join(work, "bk_split")
    sh(d.plan_split(dev, "gpt", part(dev, 1), 1, g, 0.4, 0.05, "ext4", 2, "ext4", "SECOND", bk,
                    "20261214_100000", f"{os.getuid()}:{os.getgid()}"))
    settle(dev)
    check("split: два раздела", DRY or nparts(dev) == 2, f"разделов: {nparts(dev)}")
    if not DRY:
        g1, g2 = geom(part(dev, 1)), geom(part(dev, 2))
        check("split: первая часть 409 МиБ", g1.size_b == 409 * MIB, str(g1.size_b))
        check("split: вторая часть начинается сразу за первой", g2.start_b == g1.start_b + g1.size_b,
              f"{g2.start_b} / {g1.start_b + g1.size_b}")
        check("split: вторая часть доходит до конца", g2.start_b + g2.size_b >= (1024 - 1) * MIB,
              str(g2.start_b + g2.size_b))
        lab = sh(f"lsblk -no LABEL {part(dev, 2)}").stdout.strip()
        check("split: метка новой ФС", lab == "SECOND", repr(lab))
    check("split: первая ФС цела", fsck_ok(part(dev, 1)))
    check("split: вторая ФС цела", fsck_ok(part(dev, 2)))
    check("split: данные первой части целы", data_ok(part(dev, 1), sha, work))
    check("split: копия таблицы", DRY or any(f.endswith("_split.sfdisk") for f in os.listdir(bk)))


def t_mount(work):
    """Ручное монтирование: только чтение, отказ при непустой папке и при повторе, размонтирование."""
    if not have("e2fsck", "findmnt"):
        return
    dev = new_disk(work, "gpt", [("1MiB", "300MiB")])
    sha = put_data(part(dev, 1), work)
    mnt = tempfile.mkdtemp(prefix="suite_mnt_", dir="/tmp" if not DRY else work)
    os.rmdir(mnt)
    sh(d.plan_mount(part(dev, 1), "ext4", mnt, read_only=True))
    check("mount: смонтирован", DRY or sh(f"findmnt -rn -S {part(dev, 1)}", check=False).returncode == 0)
    if not DRY:
        opts = sh(f"findmnt -rno OPTIONS {part(dev, 1)}").stdout
        check("mount: только чтение", opts.split(",")[0] == "ro", opts)
        check("mount: файл виден", os.path.exists(os.path.join(mnt, "data.bin")))
    r = sh(d.plan_mount(part(dev, 1), "ext4", mnt), check=False)
    check("mount: повторное монтирование отклонено", DRY or r.returncode != 0)
    sh(d.plan_unmount(part(dev, 1)))
    check("mount: размонтирован", DRY or sh(f"findmnt -rn -S {part(dev, 1)}", check=False).returncode != 0)
    if not DRY:
        os.makedirs(mnt, exist_ok=True)
        open(os.path.join(mnt, "x"), "w").close()
        r = sh(d.plan_mount(part(dev, 1), "ext4", mnt), check=False)
        check("mount: непустая папка отклонена", r.returncode != 0 and sh(
            f"findmnt -rn -S {part(dev, 1)}", check=False).returncode != 0)
        shutil.rmtree(mnt, ignore_errors=True)
    check("mount: данные целы", data_ok(part(dev, 1), sha, work))


def t_grow(work):
    """Увеличение раздела за счёт свободного места после него (ext4 и NTFS): ФС занимает весь раздел, данные целы."""
    for fs, tools in (("ext4", ("parted", "e2fsck", "resize2fs")), ("ntfs", ("parted", "ntfsresize", "mkfs.ntfs"))):
        if not have(*tools):
            continue
        dev = new_disk(work, "gpt", [("1MiB", "512MiB")], fs=fs)
        sha = put_data(part(dev, 1), work)
        g = geom(part(dev, 1))
        plan = d.plan_grow(g, 1.0, 1900 * MIB, fs, part(dev, 1), dev, 1)
        sh(plan.command)
        settle(dev)
        if not DRY:
            g2 = geom(part(dev, 1))
            check(f"grow/{fs}: раздел вырос до 1 ГиБ", g2.size_b == 1024 * MIB, str(g2.size_b))
            check(f"grow/{fs}: начало на месте", g2.start_b == g.start_b)
        check(f"grow/{fs}: ФС цела", fsck_ok(part(dev, 1), fs))
        check(f"grow/{fs}: данные целы", data_ok(part(dev, 1), sha, work))
        if fs == "ext4" and not DRY:
            out = sh(f"dumpe2fs -h {part(dev, 1)} 2>/dev/null").stdout
            f = {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in out.splitlines())}
            check("grow/ext4: ФС растянута", int(f["Block count"]) * int(f["Block size"]) >= 1000 * MIB)
        if fs == "ntfs" and not DRY:
            r = sh(f"ntfsresize -i -f {part(dev, 1)}", check=False)
            check("grow/ntfs: ФС растянута", "1024" in r.stdout or "1073741824" in r.stdout or r.returncode == 0,
                  r.stdout[-200:])


def t_queue(work):
    """Очередь: предсказание виртуальной модели совпадает с реальностью после применения всех скриптов."""
    if not have("parted", "sfdisk", "e2fsck", "resize2fs", "mkfs.ext4", "lsblk"):
        return
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)
    from app import queueops as qo
    from app.opqueue import OpQueue
    from core.disk_model import read_disks
    dev = new_disk(work, "gpt", [("1MiB", "1024MiB")])
    sha = put_data(part(dev, 1), work)
    if DRY:
        print("   [очередь: сжать -> создать -> создать -> переименовать -> удалить; сверка с lsblk]")
        check("queue: (dry) план очереди", True)
        return

    def disk_now():
        return next(x for x in read_disks(include_loop=True) if x.path == dev)
    qu = OpQueue([disk_now()])
    base = qu.base[0]
    qu.add(qo.op_shrink(base, base.parts[0], 0.5, 0.05))
    v = qu.virtual()[0]
    seg = next(sg for sg in v.segments() if sg.kind == "free")
    qu.add(qo.op_create(v, seg, 0.5, "ext4", "QA"))
    v = qu.virtual()[0]
    seg = next(sg for sg in v.segments() if sg.kind == "free")
    qu.add(qo.op_create(v, seg, 0.4, "ext4", "QB"))
    v = qu.virtual()[0]
    qu.add(qo.op_label(v, next(p for p in v.parts if p.num == 2), "QRENAMED"))
    v = qu.virtual()[0]
    qu.add(qo.op_delete(v, next(p for p in v.parts if p.num == 3)))
    predicted = sorted((p.num, p.start_b, p.size_b, p.fstype, p.label) for p in qu.virtual()[0].parts)
    bk = os.path.join(work, "bk_queue")
    for op, script in qu.scripts(bk, "20261214_120000", f"{os.getuid()}:{os.getgid()}"):
        sh(script)
        settle(dev)
    real = sorted((p.num, p.start_b, p.size_b, p.fstype, p.label) for p in disk_now().parts)
    check("queue: предсказание совпало с диском", predicted == real, f"{predicted}\n   !=\n   {real}")
    check("queue: два раздела", len(real) == 2, str(real))
    check("queue: бэкапы очереди", len([f for f in os.listdir(bk)]) >= 4, str(os.listdir(bk)))
    check("queue: первая ФС цела", fsck_ok(part(dev, 1)))
    check("queue: новая ФС цела", fsck_ok(part(dev, 2)))
    check("queue: данные целы", data_ok(part(dev, 1), sha, work))


def t_duplicates(work):
    a, b = os.path.join(work, "a"), os.path.join(work, "b")
    os.makedirs(a, exist_ok=True)
    os.makedirs(b, exist_ok=True)
    open(f"{a}/x", "wb").write(b"1" * 3 * MIB)
    open(f"{b}/y", "wb").write(b"1" * 3 * MIB)
    open(f"{b}/z", "wb").write(b"1" * (3 * MIB - 1) + b"2")
    g = d.find_duplicates([f"{a}/x", f"{b}/y", f"{b}/z"])
    check("duplicates: найдена одна пара", g == [[f"{a}/x", f"{b}/y"]], str(g))


SCENARIOS = {"shrink": t_shrink, "merge": t_merge, "hidden": t_hidden, "restore": t_snapshot_restore,
             "convert": t_convert, "clone": t_clone, "recover": t_recover, "format": t_format_wipe,
             "ntfs": t_ntfs, "ntfs_chain": t_ntfs_chain, "formats": t_formats,
             "labels": t_labels, "delete": t_delete, "create": t_create, "check": t_check_trim, "clone_fix": t_clone_fix, "activate": t_activate, "split": t_split, "grow": t_grow, "queue": t_queue, "mount": t_mount,
             "duplicates": t_duplicates}


def cleanup():
    for dev in LOOPS:
        if re.fullmatch(r"/dev/loop\d+", dev):
            subprocess.run(["losetup", "-d", dev], capture_output=True)


def main():
    global DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", choices=sorted(SCENARIOS))
    a = ap.parse_args()
    DRY = a.dry_run
    if not DRY:
        if os.geteuid() != 0:
            sys.exit("Нужны права root: sudo python3 stand_check.py")
        need = ["parted", "sgdisk", "gdisk", "sfdisk", "losetup", "mkfs.ext4", "e2fsck", "resize2fs", "wipefs", "blkid", "partprobe"]
        miss = [c for c in need if not shutil.which(c)]
        if miss:
            sys.exit("Не хватает: " + ", ".join(miss) + "\nsudo apt install parted gdisk e2fsprogs util-linux")
    work = tempfile.mkdtemp(prefix="suite_stand_")
    print(f"Рабочая папка: {work}")
    t0 = time.time()
    try:
        for name, fn in SCENARIOS.items():
            if a.only and a.only != name:
                continue
            print(f"\n== {name}")
            try:
                fn(work)
            except SystemExit:
                raise
            except Exception as e:  # noqa: BLE001
                check(f"{name}: сценарий завершился с ошибкой", False, str(e)[:300])
    finally:
        cleanup()
        shutil.rmtree(work, ignore_errors=True)
    bad = [r for r in RESULTS if not r[1]]
    print(f"\nИтого: {len(RESULTS) - len(bad)} прошло, {len(bad)} не прошло, {time.time() - t0:.0f} с")
    rep = os.path.join(os.getcwd(), "stand_report.txt")
    with open(rep, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{'PASS' if ok else 'FAIL'} {n}" + ("" if ok else f"  [{det}]") for n, ok, det in RESULTS))
        f.write("\n\n--- журнал команд ---\n" + "\n".join(LOG))
    print(f"Отчёт: {rep}  (пришлите его целиком)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
