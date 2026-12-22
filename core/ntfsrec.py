# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Восстановление удалённых файлов NTFS с исходными именами (ntfsundelete из пакета ntfs-3g). Источник только читается."""
from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from typing import Dict, List

from .recover_logic import _EXT_FAMILY

_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")
_USER = re.compile(r"^[a-z_][a-z0-9_-]*\$?$")
_LINE = re.compile(r"^\s*(\d+)\s+(\S+)\s+(\d+)%\s+(\d{4}-\d\d-\d\d)\s+(\d+)\s+(.+?)\s*$")


@dataclass
class NtfsItem:
    inode: int
    pct: int           # какая часть файла цела
    date: str
    size: int
    name: str
    family: str


def _src(path: str) -> str:
    ok = _DEV.match(path or "") or ((path or "").startswith("/") and "\n" not in path and path.endswith((".img", ".raw", ".dd")))
    if not ok or ".." in path.split("/"):
        raise ValueError("Недопустимый источник")
    return shlex.quote(path)


def scan_script(src: str, force: bool = False) -> str:
    q = _src(src)
    f = "-f " if force else ""
    return (f"export LC_ALL=C; command -v ntfsundelete >/dev/null || {{ echo 'NO_TOOL ntfsundelete'; exit 0; }}; "
            f"ntfsundelete {f}-s {q} 2>&1; echo \"NRC=$?\"; exit 0")


def parse_scan(lines: List[str]) -> List[NtfsItem]:
    items = []
    for ln in lines:
        m = _LINE.match(ln)
        if not m:
            continue
        inode, flags, pct, date, size, name = m.groups()
        if flags.upper().startswith("D") or name in ("<none>", "") or name.startswith("<"):
            continue
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        items.append(NtfsItem(int(inode), int(pct), date, int(size), name, _EXT_FAMILY.get(ext, "other")))
    return items


def scan_failed(lines: List[str]) -> str:
    """'' - нормально; иначе причина: notool / nontfs / other."""
    t = "\n".join(lines)
    if "NO_TOOL" in t:
        return "notool"
    if re.search(r"not a valid NTFS|NTFS signature|Failed to mount|Invalid argument", t, re.I):
        return "nontfs"
    if re.search(r"NRC=(?!0)\d+", t):
        return "other"
    return ""


def filter_items(items: List[NtfsItem], family: str = "all", query: str = "", whole_only: bool = True) -> List[NtfsItem]:
    q = (query or "").strip().lower()
    return [i for i in items if (family == "all" or i.family == family) and (not q or q in i.name.lower())
            and (not whole_only or i.pct >= 100)]


def safe_filename(name: str) -> str:
    n = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", os.path.basename(name.replace("\\", "/"))).strip(" .")
    return (n or "file")[:120]


def plan_names(items: List[NtfsItem]) -> Dict[int, str]:
    """Уникальные имена в папке результата: a.jpg, a (1).jpg ..."""
    used, res = set(), {}
    for it in items:
        base = safe_filename(it.name)
        stem, ext = os.path.splitext(base)
        cand, k = base, 1
        while cand.lower() in used:
            cand = f"{stem} ({k}){ext}"
            k += 1
        used.add(cand.lower())
        res[it.inode] = cand
    return res


def restore_script(src: str, items: List[NtfsItem], outdir: str, user: str, force: bool = False) -> str:
    q = _src(src)
    if not items:
        raise ValueError("Ничего не выбрано")
    if not _USER.match(user or ""):
        raise ValueError("Недопустимое имя пользователя")
    if not os.path.isabs(outdir) or ".." in outdir.split("/"):
        raise ValueError("Недопустимая папка")
    names = plan_names(items)
    d, u = shlex.quote(outdir.rstrip("/") + "/NTFS_restored"), shlex.quote(user)
    f = "-f " if force else ""
    cmds = []
    for it in items:
        cmds.append(f"ntfsundelete {f}-u -i {int(it.inode)} -o {shlex.quote(names[it.inode])} -d \"$D\" {q} >/dev/null 2>&1 "
                    f"&& echo \"OK {int(it.inode)}\" || echo \"FAIL {int(it.inode)}\"")
    return (f"export LC_ALL=C; command -v ntfsundelete >/dev/null || {{ echo 'Не установлена программа ntfsundelete (пакет ntfs-3g)'; exit 1; }}; "
            f"D={d}; mkdir -p \"$D\" || exit 1; " + "; ".join(cmds) + f"; chown -R {u}:{u} \"$D\" 2>/dev/null; exit 0")
