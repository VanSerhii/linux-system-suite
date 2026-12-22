# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Копия диска (ddrescue) и проверка здоровья (SMART). Исходный диск только читается."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import time
from typing import Callable, Dict, Optional

from . import recover_logic as rl

_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")
_USER = re.compile(r"^[a-z_][a-z0-9_-]*\$?$")


def _dev(path: str) -> str:
    if not _DEV.match(path or "") or ".." in path:
        raise ValueError("Недопустимое устройство")
    return shlex.quote(path)


# ---------------- SMART ----------------
def smart_script(dev: str) -> str:
    q = _dev(dev)
    return (f"command -v smartctl >/dev/null || {{ echo 'NO_SMARTCTL'; exit 0; }}; "
            f"(smartctl -H -A {q} || smartctl -d sat -H -A {q}) 2>&1; exit 0")


def _int(s: str) -> Optional[int]:
    m = re.search(r"-?\d[\d,]*", s or "")
    if not m:
        return None
    try:
        return int(m.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_smart(text: str) -> Dict[str, object]:
    """health (PASSED/FAILED/''), realloc, pending, uncorr, temp, hours, verdict: ok/warn/bad/unknown."""
    r: Dict[str, object] = {"health": "", "realloc": 0, "pending": 0, "uncorr": 0, "temp": None, "hours": None,
                            "verdict": "unknown", "nosmart": "NO_SMARTCTL" in (text or "")}
    seen = False
    for ln in (text or "").splitlines():
        low = ln.lower()
        if "overall-health" in low or "smart health status" in low:
            r["health"] = "FAILED" if "fail" in low else ("PASSED" if ("passed" in low or ": ok" in low) else "")
            seen = True
            continue
        p = ln.split()
        if len(p) >= 10 and p[0].isdigit():
            name, raw = p[1], _int(" ".join(p[9:])) or 0
            seen = True
            if name == "Reallocated_Sector_Ct":
                r["realloc"] = raw
            elif name == "Current_Pending_Sector":
                r["pending"] = raw
            elif name in ("Offline_Uncorrectable", "Reported_Uncorrect"):
                r["uncorr"] = max(int(r["uncorr"]), raw)
            elif name in ("Temperature_Celsius", "Airflow_Temperature_Cel", "Temperature_Internal"):
                r["temp"] = _int(" ".join(p[9:]))
            elif name == "Power_On_Hours":
                r["hours"] = raw
            continue
        if ":" in ln:
            k, v = ln.split(":", 1)
            k = k.strip().lower()
            if k == "media and data integrity errors":
                r["uncorr"] = max(int(r["uncorr"]), _int(v) or 0)
                seen = True
            elif k == "temperature":
                r["temp"] = _int(v)
            elif k == "power on hours":
                r["hours"] = _int(v)
            elif k == "critical warning" and _int(v) not in (None, 0):
                r["health"] = "FAILED"
    if not seen and not r["health"]:
        return r
    bad = r["health"] == "FAILED" or int(r["realloc"]) >= 50 or int(r["pending"]) >= 10 or int(r["uncorr"]) > 0
    warn = int(r["realloc"]) > 0 or int(r["pending"]) > 0 or (r["temp"] is not None and int(r["temp"]) >= 55)
    r["verdict"] = "bad" if bad else ("warn" if warn else "ok")
    return r


# ---------------- копия ----------------
def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s or "").strip("_.")[:40] or "disk"


def image_paths(model: str, dev: str, dest_dir: str, now: Optional[float] = None):
    ts = time.strftime("%Y%m%d-%H%M", time.localtime(now if now is not None else time.time()))
    base = f"{safe_name(model)}-{safe_name(os.path.basename(dev))}-{ts}"
    d = dest_dir.rstrip("/")
    return f"{d}/{base}.img", f"{d}/{base}.map"


def check_dest(src_disk: str, size: int, dest_dir: str, dev_of: Callable, free: Optional[int] = None) -> Optional[str]:
    """None - можно; иначе bad / system / same_disk / no_space."""
    fake = rl.Part(src_disk, src_disk, size, "", "", src_disk, "", False, "disk")
    why = rl.check_output(fake, dest_dir, dev_of)
    if why in ("same_part", "same_disk"):
        return "same_disk"
    if why:
        return why
    if free is None:
        p = dest_dir
        while p and not os.path.exists(p):
            p = os.path.dirname(p)
        try:
            free = shutil.disk_usage(p or "/").free
        except OSError:
            return "bad"
    return "no_space" if free < size else None


def read_mounts(text: str):
    """Точки монтирования реальных дисков из /proc/mounts, где обычно лежат пользовательские данные."""
    out = []
    for ln in text.splitlines():
        f = ln.split()
        if len(f) < 2 or not f[0].startswith("/dev/") or f[0].startswith("/dev/loop"):
            continue
        mp = f[1].replace("\\040", " ")
        if mp.startswith(("/media/", "/run/media/", "/mnt/")) or mp == "/home":
            out.append((f[0], mp))
    return out


def dest_candidates(src_disk: str, size: int, mounts, dev_of: Callable, free_of: Callable):
    """[(папка, свободно)] на ДРУГИХ дисках, где хватит места под копию; больше свободного места - выше."""
    res = []
    for _dev, mp in mounts:
        if check_dest(src_disk, size, mp, dev_of, free=10**30) is not None:
            continue
        try:
            fr = free_of(mp)
        except OSError:
            continue
        if fr >= size:
            res.append((mp, fr))
    return sorted(res, key=lambda x: -x[1])


PROG_FN = (
    'prog() { R=0; while read -r a s t; do [ "$t" = "+" ] && R=$((R+s)); done '
    '< <(grep -v "^#" "$MAP" 2>/dev/null | tail -n +2); '
    '[ "${SZ:-0}" -gt 0 ] && echo "PROGRESS $((R*100/SZ))"; }; '
)


def image_script(src: str, img: str, mapf: str, sector: int, user: str, retry: bool, interval: int = 3) -> str:
    q = _dev(src)
    if not _USER.match(user or ""):
        raise ValueError("Недопустимое имя пользователя")
    for p in (img, mapf):
        if not os.path.isabs(p) or ".." in p.split("/") or p.startswith("/dev/"):
            raise ValueError("Недопустимый путь копии")
    qi, qm, u = shlex.quote(img), shlex.quote(mapf), shlex.quote(user)
    sec = sector if sector in (512, 1024, 2048, 4096) else 512
    second = f'ddrescue -f -d -r3 -b {sec} {q} "$IMG" "$MAP" >/dev/null 2>&1; RC=$?; ' if retry else ""
    return (
        "export LC_ALL=C; command -v ddrescue >/dev/null || { echo 'Не установлена программа ddrescue (пакет gddrescue)'; exit 1; }; "
        f"IMG={qi}; MAP={qm}; mkdir -p \"$(dirname \"$IMG\")\" || exit 1; "
        "[ -b \"$IMG\" ] && { echo 'Копия не может быть блочным устройством'; exit 1; }; "
        "if [ -e \"$IMG\" ] && [ ! -e \"$MAP\" ]; then echo \"Файл уже существует: $IMG\"; exit 1; fi; "
        f"SZ=$(blockdev --getsize64 {q} 2>/dev/null || echo 0); " + PROG_FN +
        f"( while sleep {int(interval)}; do prog; done ) & PP=$!; "
        f"ddrescue -f -n -b {sec} {q} \"$IMG\" \"$MAP\" >/dev/null 2>&1; RC=$?; "
        + second +
        "kill $PP 2>/dev/null; prog; "
        "R=0; while read -r a s t; do [ \"$t\" = \"+\" ] && R=$((R+s)); done < <(grep -v '^#' \"$MAP\" 2>/dev/null | tail -n +2); "
        "echo \"RESCUED $R\"; echo \"TOTAL $SZ\"; echo \"RC=$RC\"; "
        f"chown {u}:{u} \"$IMG\" \"$MAP\" 2>/dev/null; exit $RC"
    )


