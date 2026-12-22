# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Поиск потерянных файлов на диске через PhotoRec/TestDisk (пакет testdisk).

Источник только читается. Результат сохраняется в папку на ДРУГОМ диске, иначе найденное затёрло бы то,
что ещё можно спасти."""
from __future__ import annotations

import json
import os
import re
import shlex
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

PACKAGE = "testdisk"
TOOL = "photorec"

# семейства файлов -> расширения (названия, как их знает PhotoRec)
FAMILIES: Dict[str, List[str]] = {
    "photo": ["jpg", "png", "gif", "bmp", "tif", "heic", "cr2", "nef", "arw", "dng", "orf", "raf", "rw2"],
    "video": ["mov", "mp4", "avi", "mkv", "asf", "mpg", "flv", "wmv"],
    "audio": ["mp3", "wav", "flac", "ogg", "m4a", "wma"],
    "doc": ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "rtf", "txt"],
    "archive": ["zip", "rar", "7z", "gz", "bz2", "xz", "tar"],
}
# по какому расширению файла считать, к какому семейству он относится
_EXT_FAMILY = {e: f for f, exts in FAMILIES.items() for e in exts}
_EXT_FAMILY.update({"jpeg": "photo", "tiff": "photo", "mpeg": "video", "m4v": "video", "docm": "doc"})

_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")
_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


@dataclass
class Part:
    path: str
    name: str
    size: int
    fstype: str
    label: str
    disk: str          # устройство диска целиком (/dev/sda)
    model: str
    mounted: bool
    kind: str          # part / loop / disk


TEST_IMG = "/var/tmp/suite_ui_test"


def inject_backfiles(text: str, losetup_json: str) -> str:
    """В lsblk нет столбца BACK-FILE: добавляем файл-источник петлевых устройств из `losetup -lJ`."""
    try:
        data = json.loads(text)
        loops = {l.get("name"): l.get("back-file") or "" for l in json.loads(losetup_json).get("loopdevices", [])}
    except (ValueError, AttributeError, TypeError):
        return text

    def walk(rows):
        for r in rows:
            if r.get("type") == "loop":
                r["back-file"] = loops.get(r.get("path") or r.get("name"), "")
            walk(r.get("children") or [])
    walk(data.get("blockdevices", []))
    return json.dumps(data)


def _is_test_loop(r) -> bool:
    """Из петлевых устройств показываем только наш тестовый образ (не snap-пакеты и т.п.)."""
    return (r.get("back-file") or "").startswith(TEST_IMG)


def parse_lsblk(text: str, show_loop: bool = False) -> List[Part]:
    """Разделы для выбора. lsblk -Jbpo PATH,NAME,TYPE,PKNAME,SIZE,FSTYPE,LABEL,MODEL,MOUNTPOINTS"""
    try:
        rows = json.loads(text).get("blockdevices", [])
    except (ValueError, AttributeError):
        return []
    flat = []

    def walk(r, parent):
        flat.append((r, parent))
        for c in r.get("children") or []:
            walk(c, r)
    for r in rows:
        walk(r, None)
    out = []
    for r, parent in flat:
        typ = r.get("type")
        if typ not in ("part", "loop") and not (typ == "disk" and not r.get("children")):
            continue
        if typ == "loop" and not (show_loop and _is_test_loop(r)):
            continue
        if r.get("fstype") in ("swap", "crypto_LUKS_never") or not r.get("path"):
            continue
        try:
            size = int(r.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size < 1 << 20:
            continue
        mps = [m for m in (r.get("mountpoints") or []) if m]
        disk = (parent or r).get("path") or r["path"]
        model = ((parent or r).get("model") or "").strip()
        out.append(Part(r["path"], r.get("name") or os.path.basename(r["path"]), size, r.get("fstype") or "",
                        (r.get("label") or "").strip(), disk, model, bool(mps), typ))
    return out


@dataclass
class DiskInfo:
    path: str
    model: str
    size: int
    pttype: str        # gpt / dos / "" (таблицы нет)
    parts: int
    mounted: bool
    sector: int


def parse_disks(text: str, show_loop: bool = False) -> List[DiskInfo]:
    """Диски целиком (в том числе пустые - без таблицы разделов). lsblk -Jbp -o PATH,TYPE,SIZE,MODEL,PTTYPE,LOG-SEC,MOUNTPOINTS"""
    try:
        rows = json.loads(text).get("blockdevices", [])
    except (ValueError, AttributeError):
        return []
    out = []
    for r in rows:
        if r.get("type") not in ("disk", "loop") or (r.get("type") == "loop" and not (show_loop and _is_test_loop(r))):
            continue
        try:
            size = int(r.get("size") or 0)
            sec = int(r.get("log-sec") or 512)
        except (TypeError, ValueError):
            continue
        if size < 16 << 20:
            continue
        ch = r.get("children") or []
        mounted = any(m for c in ch for m in (c.get("mountpoints") or []) if m) or any(
            m for m in (r.get("mountpoints") or []) if m)
        out.append(DiskInfo(r["path"], (r.get("model") or "").strip(), size, r.get("pttype") or "",
                            sum(1 for c in ch if c.get("type") == "part"), mounted, sec if sec in (512, 4096) else 512))
    return out


def check_output(src: Part, outdir: str, dev_of: Callable[[str], Optional[tuple]]) -> Optional[str]:
    """None, если папку для результата выбрать можно; иначе ключ причины.
    dev_of(путь) -> (раздел, диск целиком) для папки (на тестах подменяется)."""
    if not outdir or not os.path.isabs(outdir) or ".." in outdir.split("/"):
        return "bad"
    if outdir == "/" or outdir.startswith(("/proc", "/sys", "/dev", "/boot", "/etc", "/usr")):
        return "system"
    where = dev_of(outdir)
    if where:
        part, disk = where
        if part == src.path:
            return "same_part"
        if disk and disk == src.disk:
            return "same_disk"
    return None


def photorec_script(src: Part, outdir: str, families: List[str], whole: bool, user: str) -> str:
    """Скрипт запуска PhotoRec (от root): только чтение источника, результат - в outdir, владелец - пользователь."""
    img = src.kind == "image" and src.path.startswith("/") and src.path.endswith((".img", ".raw", ".dd")) \
        and "\n" not in src.path
    if (not _DEV.match(src.path) and not img) or ".." in src.path.split("/"):
        raise ValueError("Недопустимое устройство")
    if not _USER.match(user or ""):
        raise ValueError("Недопустимое имя пользователя")
    fams = [f for f in families if f in FAMILIES]
    if not fams:
        raise ValueError("Не выбраны типы файлов")
    exts = []
    for f in fams:
        exts += [e for e in FAMILIES[f] if e not in exts]
    d, q, u, t = shlex.quote(outdir.rstrip("/") + "/"), shlex.quote(src.path), shlex.quote(user), TOOL
    tail = ",wholespace" if whole else ",freespace"
    # Названия типов в разных версиях PhotoRec отличаются: если он отвечает «syntax error: <тип>», этот тип
    # исключаем и запускаем заново (такой запуск завершается сразу).
    return (
        f"export TERM=vt100; command -v {t} >/dev/null || {{ echo 'Не установлена программа {t} (пакет {PACKAGE})'; exit 1; }}; "
        f"D={d}; mkdir -p \"$D\" && cd \"$D\" || exit 1; trap 'chown -R {u}:{u} \"$D\" 2>/dev/null' EXIT; trap 'exit 143' TERM INT HUP; EXTS='{' '.join(exts)}'; HEADF=$(mktemp); RC=0; SZ=$(blockdev --getsize64 {q} 2>/dev/null || stat -Lc %s {q} 2>/dev/null || echo 0); "
        f"for TRY in $(seq 1 80); do "
        f"CMD=\"partition_none,fileopt,everything,disable\"; for e in $EXTS; do CMD=\"$CMD,$e,enable\"; done; "
        f"CMD=\"$CMD{tail},search\"; "
        f"{t} /log /d \"$D\" /cmd {q} \"$CMD\" >\"$HEADF\" 2>&1 & PID=$!; "
        f"while kill -0 $PID 2>/dev/null; do "
        f"RB=$(awk '/^read_bytes/{{print $2}}' /proc/$PID/io 2>/dev/null); "
        f"if [ -n \"$RB\" ] && [ \"${{SZ:-0}}\" -gt 0 ] 2>/dev/null; then P=$((RB*100/SZ)); [ $P -gt 99 ] && P=99; echo \"PROGRESS $P\"; fi; "
        f"sleep 2; done; wait $PID; RC=$?; head -c 20000 \"$HEADF\" > \"$HEADF.h\"; mv \"$HEADF.h\" \"$HEADF\"; "
        f"BAD=$(grep -a -i -o 'syntax error[^:]*: *[A-Za-z0-9_]*' \"$HEADF\" | head -n 1 | sed 's/.*: *//'); "
        f"[ -z \"$BAD\" ] && break; "
        f"NEW=''; GONE=''; for e in $EXTS; do case \"$e\" in \"$BAD\"|*\"$BAD\") GONE=\"$GONE $e\";; *) NEW=\"$NEW $e\";; esac; done; "
        f"if [ -z \"$GONE\" ]; then echo \"Ошибка параметров PhotoRec: $BAD\"; RC=2; break; fi; "
        f"EXTS=\"$NEW\"; echo \"SKIP$GONE\"; done; "
        f"rm -f \"$HEADF\"; echo \"RC=$RC\"; tail -n 30 \"${{D}}photorec.log\" 2>/dev/null | sed 's/^/LOG /'; "
        f"chown -R {u}:{u} \"$D\" 2>/dev/null; exit $RC"
    )


def analyse_script(src_disk: str) -> str:
    """Поиск потерянных разделов: TestDisk только читает и печатает найденное."""
    if not _DEV.match(src_disk) or ".." in src_disk:
        raise ValueError("Недопустимое устройство")
    q = shlex.quote(src_disk)
    return (f"command -v testdisk >/dev/null || {{ echo 'Не установлена программа testdisk (пакет {PACKAGE})'; exit 1; }}; "
            f"testdisk /cmd {q} analyse,quit 2>&1 | tail -n 60")


def count_recovered(outdir: str) -> Dict[str, int]:
    """Сколько файлов каждого семейства уже найдено в папке результата (recup_dir.N)."""
    res = {k: 0 for k in FAMILIES}
    res["other"] = 0
    try:
        for root, _d, files in os.walk(outdir):
            if "recup_dir" not in root:
                continue
            for f in files:
                ext = f.rsplit(".", 1)[-1].lower() if "." in f else ""
                res[_EXT_FAMILY.get(ext, "other")] += 1
    except OSError:
        pass
    return res


def human_summary_keys(counts: Dict[str, int]) -> List[tuple]:
    return [(k, v) for k, v in counts.items() if v]
