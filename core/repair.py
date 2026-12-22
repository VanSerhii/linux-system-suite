# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Починка вместо поиска: таблица GPT, загрузочный сектор NTFS, суперблок ext2/3/4.
Проверки только читают. Исправления записывают, поэтому перед ними сохраняется копия служебных данных."""
from __future__ import annotations

import re
import shlex
import time
from typing import Dict, List
from . import appid

BACKUP_DIR = appid.BACKUP_ROOT
_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")


def _q(path: str, allow_file: bool = False) -> str:
    ok = _DEV.match(path or "") or (allow_file and (path or "").startswith("/") and "\n" not in path)
    if not ok or ".." in path.split("/"):
        raise ValueError("Недопустимое устройство")
    return shlex.quote(path)


def _stamp(dev: str, kind: str, backup_dir: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", dev.strip("/"))
    return shlex.quote(f"{backup_dir}/{kind}-{name}-{time.strftime('%Y%m%d-%H%M%S')}")


# ---------------- GPT ----------------
def gpt_check_script(disk: str) -> str:
    return f"command -v sgdisk >/dev/null || {{ echo 'NO_TOOL sgdisk'; exit 0; }}; sgdisk -v {_q(disk)} 2>&1; exit 0"


def parse_gpt(text: str) -> Dict[str, object]:
    t = text or ""
    if "NO_TOOL" in t:
        return {"state": "notool", "main_bad": False, "backup_bad": False, "problems": 0}
    main_bad = bool(re.search(r"invalid main GPT header|main (GPT )?header is corrupt|Main header", t, re.I)
                    and re.search(r"invalid main|corrupt|CRC", t, re.I))
    backup_bad = bool(re.search(r"invalid backup GPT header|backup (GPT )?header is corrupt|secondary header is placed too early|"
                                r"backup.*CRC", t, re.I))
    m = re.search(r"Identified (\d+) problem", t)
    problems = int(m.group(1)) if m else 0
    if "No problems found" in t:
        state = "ok"
    elif re.search(r"not a valid GPT|MBR.*converting|Found invalid GPT and valid MBR|Creating new GPT", t, re.I) and not main_bad:
        state = "nogpt"
    elif main_bad or backup_bad or problems:
        state = "problem"
    else:
        state = "unknown"
    return {"state": state, "main_bad": main_bad, "backup_bad": backup_bad, "problems": problems}


def gpt_repair_script(disk: str, main_bad: bool, backup_bad: bool, backup_dir: str = BACKUP_DIR) -> str:
    q = _q(disk)
    if not (main_bad or backup_bad):
        raise ValueError("Нечего исправлять")
    if main_bad:                       # главная копия плоха - берём запасную
        keys = "r\\nb\\nc\\nw\\ny\\n"
    else:                              # запасная плоха - пересоздаём из главной
        keys = "r\\nd\\ne\\nw\\ny\\n"
    return (
        "command -v gdisk >/dev/null && command -v sgdisk >/dev/null || { echo 'Нужен пакет gdisk'; exit 1; }; "
        f"mkdir -p {shlex.quote(backup_dir)}; BK={_stamp(disk, 'gpt', backup_dir)}.bin; "
        f"sgdisk --backup=\"$BK\" {q} >/dev/null 2>&1 || {{ echo 'Не удалось сохранить копию таблицы - исправление отменено'; exit 1; }}; "
        "echo \"BACKUP $BK\"; "
        f"printf '{keys}' | gdisk {q} >/dev/null 2>&1; RC=$?; "
        f"partprobe {q} 2>/dev/null; udevadm settle 2>/dev/null; sgdisk -v {q} 2>&1 | tail -n 3; echo \"RC=$RC\"; exit $RC"
    )


# ---------------- NTFS ----------------
def ntfs_check_script(part: str) -> str:
    return f"command -v ntfsfix >/dev/null || {{ echo 'NO_TOOL ntfsfix'; exit 0; }}; ntfsfix -n {_q(part, True)} 2>&1; exit 0"


def parse_ntfs(text: str) -> Dict[str, object]:
    t = text or ""
    if "NO_TOOL" in t:
        return {"state": "notool", "hibernated": False, "dirty": False}
    hib = bool(re.search(r"hibernat|fast restart|Windows is hibernated", t, re.I))
    dirty = bool(re.search(r"is dirty|volume is scheduled|dirty", t, re.I))
    boot_bad = bool(re.search(r"signature is missing|boot sector|Failed to read|NTFS_SB|Invalid argument", t, re.I)
                    and not re.search(r"was processed successfully", t))
    corrupt = bool(re.search(r"corrupt|Failed to|Error|invalid", t, re.I)) and "was processed successfully" not in t
    ok = "was processed successfully" in t and not boot_bad
    if ok and not dirty:
        state = "ok"
    elif ok and dirty:
        state = "dirty"
    elif boot_bad or corrupt:
        state = "problem"
    else:
        state = "unknown"
    return {"state": state, "hibernated": hib, "dirty": dirty}


def ntfs_repair_script(part: str, backup_dir: str = BACKUP_DIR, allow_file: bool = False) -> str:
    q = _q(part, allow_file)
    return (
        "command -v ntfsfix >/dev/null || { echo 'Нужен пакет ntfs-3g'; exit 1; }; "
        f"mkdir -p {shlex.quote(backup_dir)}; BK={_stamp(part, 'ntfs-boot', backup_dir)}.bin; "
        f"dd if={q} of=\"$BK\" bs=512 count=16 2>/dev/null || {{ echo 'Не удалось сохранить копию загрузочного сектора - исправление отменено'; exit 1; }}; "
        "echo \"BACKUP $BK\"; "
        f"ntfsfix {q} 2>&1 | tail -n 8; RC=${{PIPESTATUS[0]}}; echo \"RC=$RC\"; exit $RC"
    )


# ---------------- ext2/3/4 ----------------
def ext_check_script(part: str, allow_file: bool = False) -> str:
    return (f"command -v e2fsck >/dev/null || {{ echo 'NO_TOOL e2fsck'; exit 0; }}; "
            f"e2fsck -fn {_q(part, allow_file)} 2>&1 | tail -n 25; echo \"E2RC=${{PIPESTATUS[0]}}\"; exit 0")


def parse_ext(text: str) -> Dict[str, object]:
    t = text or ""
    if "NO_TOOL" in t:
        return {"state": "notool", "sb_bad": False, "rc": None}
    m = re.search(r"E2RC=(\d+)", t)
    rc = int(m.group(1)) if m else None
    sb_bad = bool(re.search(r"Bad magic number|superblock could not be read|not a valid ext|Superblock has an invalid", t, re.I))
    if rc is not None and rc <= 1 and not sb_bad:
        state = "ok"
    elif sb_bad or (rc is not None and rc >= 8):
        state = "problem"
        sb_bad = sb_bad or rc == 8
    elif rc is not None:
        state = "problem"
    else:
        state = "unknown"
    return {"state": state, "sb_bad": sb_bad, "rc": rc}


def ext_repair_script(part: str, sb_bad: bool, backup_dir: str = BACKUP_DIR, allow_file: bool = False) -> str:
    q = _q(part, allow_file)
    if sb_bad:
        body = (
            "OKFIX=0; for pair in '32768 4096' '8193 1024' '16384 2048'; do set -- $pair; "
            f"e2fsck -fy -b $1 -B $2 {q} >/dev/null 2>&1; R=$?; "
            "if [ $R -le 1 ]; then echo \"SUPERBLOCK $1 (блок $2)\"; OKFIX=1; RC=0; break; fi; done; "
            "[ $OKFIX = 1 ] || RC=8; "
        )
    else:
        body = f"e2fsck -fy {q} >/dev/null 2>&1; RC=$?; [ $RC -le 1 ] && RC=0; "
    return (
        "command -v e2fsck >/dev/null || { echo 'Нужен пакет e2fsprogs'; exit 1; }; "
        f"mkdir -p {shlex.quote(backup_dir)}; BK={_stamp(part, 'ext-head', backup_dir)}.bin; "
        f"dd if={q} of=\"$BK\" bs=1M count=2 2>/dev/null || {{ echo 'Не удалось сохранить копию начала раздела - исправление отменено'; exit 1; }}; "
        "echo \"BACKUP $BK\"; " + body + f"e2fsck -fn {q} 2>&1 | tail -n 2; echo \"RC=$RC\"; exit $RC"
    )


# ---------------- раздел без распознанной файловой системы ----------------
def probe_script(part: str, allow_file: bool = False) -> str:
    """Читает: есть ли на «неизвестном» разделе резервный суперблок ext или резервный загрузочный сектор NTFS."""
    q = _q(part, allow_file)
    return (
        f"SZ=$(blockdev --getsize64 {q} 2>/dev/null || stat -Lc %s {q} 2>/dev/null || echo 0); "
        "if command -v e2fsck >/dev/null; then for pair in '32768 4096' '8193 1024' '16384 2048'; do set -- $pair; "
        f"e2fsck -fn -b $1 -B $2 {q} >/dev/null 2>&1; R=$?; if [ $R -le 4 ]; then echo \"EXT_BACKUP $1\"; break; fi; done; fi; "
        f"if [ \"$SZ\" -gt 1048576 ]; then OEM=$(dd if={q} bs=512 skip=$((SZ/512-1)) count=1 2>/dev/null | head -c 11 | tail -c 8); "
        "[ \"$OEM\" = 'NTFS    ' ] && echo NTFS_BACKUP; fi; exit 0"
    )


def parse_probe(text: str) -> str:
    """'ext' / 'ntfs' / '' (не распознано)."""
    t = text or ""
    if "EXT_BACKUP" in t:
        return "ext"
    if "NTFS_BACKUP" in t:
        return "ntfs"
    return ""


# ---------------- сводная проверка диска ----------------
def diag_script(disk: str, has_gpt: bool, checks: List[tuple], allow_file: bool = False) -> str:
    """checks: [(kind, path)], kind: ntfs/ext/probe. Каждая секция помечена строкой '### kind path'.
    Каждая проверка идёт в своей подоболочке: её exit не должен обрывать следующие проверки."""
    out = []
    if has_gpt:
        out.append(f"echo '### gpt {disk}'; ( {gpt_check_script(disk)} )")
    for kind, path in checks:
        if kind == "ntfs":
            s = ntfs_check_script(path)
        elif kind == "ext":
            s = ext_check_script(path, allow_file)
        else:
            s = probe_script(path, allow_file)
        out.append(f"echo '### {kind} {path}'; ( {s} )")
    return "; ".join(out) if out else "echo 'NOTHING'"


def split_sections(lines: List[str]) -> List[tuple]:
    """[(kind, path, text)] из вывода diag_script."""
    res, cur = [], None
    for ln in lines:
        if ln.startswith("### "):
            parts = ln[4:].split(" ", 1)
            cur = [parts[0], parts[1].strip() if len(parts) > 1 else "", []]
            res.append(cur)
        elif cur is not None:
            cur[2].append(ln)
    return [(k, p, "\n".join(t)) for k, p, t in res]
