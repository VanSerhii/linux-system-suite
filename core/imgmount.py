# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Открыть файл-копию диска (.img) как обычный диск: подключение ТОЛЬКО НА ЧТЕНИЕ через udisksctl (без root).

Копия подключается как loop-устройство с флагом read-only (-r), разделы монтируются с -o ro: ни образ, ни его файлы
изменить нельзя.
"""
from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from typing import List, Optional

EXTS = (".img", ".raw", ".dd", ".iso")
_LOOP = re.compile(r"^/dev/loop[0-9]+(p[0-9]+)?$")


@dataclass
class Mounted:
    device: str
    point: str
    root: bool = False       # подключено запасным способом от имени администратора


def check_image(path: str) -> Optional[str]:
    """None, если файл подходит; иначе ключ причины."""
    if not path or "\n" in path or not os.path.isabs(path) or ".." in path.split("/"):
        return "bad"
    if not path.lower().endswith(EXTS):
        return "ext"
    if not os.path.isfile(path):
        return "missing"
    return None


def mount_script(path: str) -> str:
    if check_image(path) is not None:
        raise ValueError("Недопустимый файл копии")
    q = shlex.quote(path)
    return (
        "export LC_ALL=C; command -v udisksctl >/dev/null || { echo NO_UDISKS; exit 1; }; "
        f"OUT=$(udisksctl loop-setup -r -f {q} 2>&1); echo \"$OUT\"; "
        "DEV=$(echo \"$OUT\" | grep -o '/dev/loop[0-9]*' | head -1); "
        "[ -n \"$DEV\" ] || { echo NO_LOOP; exit 1; }; "
        "udevadm settle 2>/dev/null; sleep 1; "
        "PARTS=$(lsblk -lnpo PATH,TYPE \"$DEV\" 2>/dev/null | awk '$2==\"part\"{print $1}'); "
        "if [ -z \"$PARTS\" ]; then PARTS=$DEV; fi; "
        "for P in $PARTS; do udisksctl mount -b \"$P\" -o ro 2>&1 || echo \"FAIL $P\"; done; "
        "echo \"LOOP $DEV\"; exit 0"
    )


def parse_mount(text: str):
    """(loop-устройство, [Mounted], [(устройство, причина)])."""
    loop = ""
    mounts: List[Mounted] = []
    fails: List[tuple] = []
    for ln in (text or "").splitlines():
        ln = ln.strip()
        m = re.match(r"^LOOP (/dev/loop\d+)$", ln)
        if m:
            loop = m.group(1)
            continue
        m = re.match(r"^Mounted (/dev/\S+) at (.+?)\.?$", ln)
        if m:
            mounts.append(Mounted(m.group(1), m.group(2)))
            continue
        m = re.match(r"^MOUNTED (/dev/\S+) (.+)$", ln)
        if m:
            mounts.append(Mounted(m.group(1), m.group(2), True))
            continue
        m = re.match(r"^Error mounting (/dev/\S+?):.*AlreadyMounted.*already mounted at [`'\"](.+?)['\"]", ln)
        if m:                                   # система уже подключила раздел сама - это успех
            mounts.append(Mounted(m.group(1), m.group(2)))
            continue
        m = re.match(r"^Error mounting (/dev/\S+?):\s*(.*)$", ln)
        if m:
            fails.append((m.group(1), m.group(2)))
            continue
        m = re.match(r"^FAIL (/dev/\S+)\s*(.*)$", ln)
        if m and not any(f[0] == m.group(1) for f in fails):
            fails.append((m.group(1), m.group(2)))
    return loop, mounts, fails


def fallback_script(devs: List[str], user: str) -> str:
    """Запасное подключение от root (только чтение): без воспроизведения журнала, чтобы открылись и «грязные» разделы."""
    if not devs or any(not _LOOP.match(d) for d in devs) or not re.match(r"^[a-z_][a-z0-9_-]*$", user or ""):
        raise ValueError("Недопустимое устройство")
    parts = ["export LC_ALL=C; U=$(id -u " + user + "); G=$(id -g " + user + ")"]
    for d in devs:
        n = d.split("/")[-1]
        parts.append(
            f"D={d}; X=$(findmnt -lno TARGET -S \"$D\" 2>/dev/null | head -1); "
            "if [ -n \"$X\" ]; then echo \"MOUNTED $D $X\"; continue; fi; "
            f"P=/run/media/{user}/suite_{n}; T=$(blkid -o value -s TYPE \"$D\" 2>/dev/null); mkdir -p \"$P\"; "
            "case \"$T\" in "
            "ext2|ext3|ext4) O=ro,noload,nosuid,nodev; TT=\"\" ;; "
            "xfs) O=ro,norecovery,nouuid,nosuid,nodev; TT=\"\" ;; "
            "ntfs) O=ro,nosuid,nodev,uid=$U,gid=$G; TT=\"-t ntfs3\" ;; "
            "vfat|exfat) O=ro,nosuid,nodev,uid=$U,gid=$G; TT=\"\" ;; "
            "\"\") echo \"FAIL $D файловая система не распознана\"; rmdir \"$P\" 2>/dev/null; continue ;; "
            "*) O=ro,nosuid,nodev; TT=\"\" ;; esac; "
            "if ERR=$(mount $TT -o \"$O\" \"$D\" \"$P\" 2>&1); then echo \"MOUNTED $D $P\"; "
            "else echo \"FAIL $D $(echo $ERR | tr '\\n' ' ' | cut -c1-160)\"; rmdir \"$P\" 2>/dev/null; fi"
        )
    return "; ".join(parts[:1]) + "; for _ in 1; do " + "; done; for _ in 1; do ".join(parts[1:]) + "; done; exit 0"


_CHECK = ("sleep 1; if losetup -l -n -O NAME 2>/dev/null | grep -qx {loop}; then echo RC=1; else echo RC=0; fi; exit 0")


def unmount_script(loop: str, mounts: List[Mounted]) -> str:
    """Отключение без прав администратора (через udisksctl). Успех - когда loop-устройства больше нет."""
    if not _LOOP.match(loop or "") or any(not _LOOP.match(m.device) for m in mounts):
        raise ValueError("Недопустимое устройство")
    cmds = [f"udisksctl unmount -b {m.device} 2>&1 || true" for m in mounts if not m.root]
    cmds.append(f"udisksctl loop-delete -b {loop} 2>&1 || true")
    return "export LC_ALL=C; " + "; ".join(cmds) + "; " + _CHECK.format(loop=loop)


def teardown_script(loop: str) -> str:
    """Полное отключение от root одним запросом пароля: размонтировать все разделы копии и освободить loop-устройство."""
    if not _LOOP.match(loop or "") or "p" in loop.split("loop")[-1]:
        raise ValueError("Недопустимое устройство")
    return (
        "export LC_ALL=C; "
        f"for D in $(lsblk -lnpo PATH {loop} 2>/dev/null); do "
        "N=0; while [ $N -lt 5 ]; do M=$(findmnt -lno TARGET -S \"$D\" 2>/dev/null | head -1); [ -n \"$M\" ] || break; "
        "umount \"$M\" 2>&1 || break; case \"$M\" in /run/media/*|/media/*|/mnt/*) rmdir \"$M\" 2>/dev/null;; esac; "
        "N=$((N+1)); done; done; "
        f"(udisksctl loop-delete -b {loop} 2>&1 || losetup -d {loop} 2>&1) || true; " + _CHECK.format(loop=loop)
    )


def target_dir(dest_dir: str, name: str) -> str:
    safe = re.sub(r"[^\w .-]+", "_", name or "copy").strip(" .") or "copy"
    return dest_dir.rstrip("/") + "/" + safe


def copy_script(src: str, dest_dir: str, name: str) -> str:
    """Копирование всех файлов подключённой копии в папку (источник только читается). Прогресс: строки «NN%»."""
    for p in (src, dest_dir):
        if not p or "\n" in p or not os.path.isabs(p) or ".." in p.split("/"):
            raise ValueError("Недопустимый путь")
    qs, qd = shlex.quote(src.rstrip("/") + "/"), shlex.quote(target_dir(dest_dir, name) + "/")
    return (
        "export LC_ALL=C; "
        f"mkdir -p {qd} || exit 1; "
        "if command -v rsync >/dev/null; then "
        f"rsync -a --no-inc-recursive --info=progress2 {qs} {qd} 2>&1 | tr '\\r' '\\n'; RC=${{PIPESTATUS[0]}}; "
        f"else cp -a {qs}. {qd} 2>&1; RC=$?; fi; "
        "echo RC=$RC; exit 0"
    )


def parse_progress(line: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,3})%", line or "")
    return min(100, int(m.group(1))) if m else None
