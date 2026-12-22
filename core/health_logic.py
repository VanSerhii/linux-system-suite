# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сводка «Здоровье системы»: быстрые проверки без root. Чистая логика (без GTK), чтобы её можно было тестировать."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import units

RANK = {"ok": 0, "info": 1, "warn": 2, "bad": 3}


@dataclass
class Item:
    key: str                     # disk / junk / kernels / auto / mem / reboot / smart
    status: str                  # ok / info / warn / bad
    args: Dict[str, str] = field(default_factory=dict)   # подстановки в текст tr("hl_<key>_<variant>")
    variant: str = "ok"
    target: str = ""             # ключ вкладки, куда ведёт кнопка


def disk_item(total: int, free: int, key: str = "disk", args: Optional[dict] = None) -> Item:
    pct = free * 100 // total if total else 100
    st = "bad" if pct < 5 else ("warn" if pct < 15 else "ok")
    a = dict(args or {})
    a["pct"] = str(100 - pct)
    return Item(key, st, a, st, "tab_disk" if st != "ok" else "")


def parse_size(text: str) -> int:
    """'1.2G', '512.0M', '48K' -> байты; нераспознанное -> 0."""
    m = re.match(r"^\s*([\d.]+)\s*([KMGT]?)i?B?\s*$", text or "", re.I)
    if not m:
        return 0
    mul = {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2).upper()]
    try:
        return int(float(m.group(1)) * mul)
    except ValueError:
        return 0


def parse_journal(text: str) -> int:
    """journalctl --disk-usage: «Archived and active journals take up 1.2G in the file system.»"""
    m = re.search(r"take up\s+([\d.]+\s*[KMGT]?)", text or "")
    return parse_size(m.group(1)) if m else 0


def dir_size(path: str, limit_files: int = 200000) -> int:
    total = n = 0
    for root, _dirs, files in os.walk(path, onerror=lambda _e: None):
        for f in files:
            n += 1
            if n > limit_files:
                return total
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def junk_item(cache: int, trash: int, apt: int, journal: int) -> Item:
    total = cache + trash + apt + journal
    gb = 1024 ** 3
    st = "warn" if total >= 5 * gb else ("info" if total >= 1 * gb else "ok")
    return Item("junk", st, {"size": human(total)}, st, "tab_clean" if st != "ok" else "")


def human(n: int) -> str:
    return units.human(n)


def kernels_item(removable: int, size: int) -> Item:
    if removable >= 2:
        return Item("kernels", "warn", {"n": str(removable), "size": human(size)}, "warn", "tab_kern")
    return Item("kernels", "ok", {}, "ok", "")


def parse_meminfo(text: str) -> Dict[str, int]:
    out = {}
    for ln in (text or "").splitlines():
        m = re.match(r"^(\w+):\s+(\d+)", ln)
        if m:
            out[m.group(1)] = int(m.group(2)) * 1024
    return out


def mem_item(info: Dict[str, int]) -> Item:
    tot, av = info.get("MemTotal", 0), info.get("MemAvailable", 0)
    if not tot:
        return Item("mem", "ok")
    pct_free = av * 100 // tot
    swap_t, swap_f = info.get("SwapTotal", 0), info.get("SwapFree", 0)
    swap_used = (swap_t - swap_f) * 100 // swap_t if swap_t else 0
    a = {"free": human(av), "total": human(tot)}
    if pct_free < 8 or swap_used > 70:
        return Item("mem", "bad", a, "bad", "tab_ram")
    if pct_free < 15 or swap_used > 40:
        return Item("mem", "warn", a, "warn", "tab_ram")
    return Item("mem", "ok", a, "ok", "")


def auto_item(enabled: int) -> Item:
    st = "warn" if enabled > 15 else ("info" if enabled > 8 else "ok")
    return Item("auto", st, {"n": str(enabled)}, st, "tab_auto" if st != "ok" else "")


def reboot_item(required: bool) -> Item:
    return Item("reboot", "warn" if required else "ok", {}, "warn" if required else "ok", "")


def overall(items: List[Item]) -> str:
    worst = max((RANK[i.status] for i in items), default=0)
    return {0: "ok", 1: "ok", 2: "warn", 3: "bad"}[worst]


def problems(items: List[Item]) -> int:
    return sum(1 for i in items if i.status in ("warn", "bad"))


# ---------- оценка, живой монитор ----------
PENALTY = {"ok": 0, "info": 3, "warn": 12, "bad": 30}


def score(items: List[Item]) -> int:
    """Оценка здоровья 0..100: из 100 вычитаются штрафы за найденные проблемы (кнопка «диски» не считается)."""
    total = 100 - sum(PENALTY.get(i.status, 0) for i in items if i.key != "smart")
    return max(0, min(100, total))


def grade(sc: int) -> str:
    return "great" if sc >= 90 else ("good" if sc >= 70 else ("fair" if sc >= 50 else "bad"))


def level(pct: float, warn: float = 70, bad: float = 90) -> str:
    """Цвет шкалы загрузки: ok / warn / bad."""
    return "bad" if pct >= bad else ("warn" if pct >= warn else "ok")


def parse_cpu_stat(text: str):
    """/proc/stat -> (простой, всего) суммарно по всем ядрам; (0, 0) если не распознано."""
    for ln in (text or "").splitlines():
        if ln.startswith("cpu "):
            try:
                v = [int(x) for x in ln.split()[1:]]
            except ValueError:
                return 0, 0
            idle = v[3] + (v[4] if len(v) > 4 else 0)
            return idle, sum(v[:8])
    return 0, 0


def cpu_percent(prev, cur) -> float:
    di, dt = cur[0] - prev[0], cur[1] - prev[1]
    if dt <= 0:
        return 0.0
    return max(0.0, min(100.0, 100.0 * (dt - di) / dt))


def parse_uptime(text: str) -> int:
    try:
        return int(float((text or "").split()[0]))
    except (ValueError, IndexError):
        return 0


def uptime_parts(sec: int):
    d, rest = divmod(max(0, sec), 86400)
    h, rest = divmod(rest, 3600)
    return d, h, rest // 60


def mem_used_pct(info: Dict[str, int]) -> float:
    tot = info.get("MemTotal", 0)
    return 100.0 * (tot - info.get("MemAvailable", 0)) / tot if tot else 0.0


def parse_mounts(text: str):
    """/proc/mounts -> [(устройство, точка, ФС)] только настоящие диски: без loop/snap/служебных, без дублей."""
    out, seen = [], set()
    for ln in (text or "").splitlines():
        p = ln.split()
        if len(p) < 3 or not p[0].startswith("/dev/") or p[0].startswith("/dev/loop"):
            continue
        mp = p[1].replace("\\040", " ")
        if mp.startswith(("/boot", "/snap", "/var/lib/snapd")) or p[0] in seen:
            continue
        seen.add(p[0])
        out.append((p[0], mp, p[2]))
    return out
