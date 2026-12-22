# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Проверка поверхности диска (аналог «Виктории»): измеряется время чтения каждого блока.

Режимы (MODES):
  verify  - только чтение, ничего не пишется;
  remap   - нечитаемые секторы перезаписываются нулями: диск сам переназначает их на запасные (данные в них и так потеряны);
  refresh - медленные и нечитаемые блоки читаются и записываются обратно (читаемое сохраняется), нечитаемое - нулями;
  erase   - медленные и нечитаемые блоки затираются нулями (данные в них уничтожаются).
Режимы с записью нельзя запускать на диске со смонтированными разделами или подкачкой - скрипт откажется (RC=3).

Скрипт запускается от root и печатает строки:
  PROGRESS <0-100>, SPEED <МБ/с>, HIST <n0> .. <n5> <ошибки>, CELLS <200 символов 0-6 или .>, BAD <номер блока>,
  FIXED <n>, STILL <n>, WERR <номер блока>, RC=<код>
Классы по времени чтения 1 МиБ: 0 <8 мс, 1 <25, 2 <75, 3 <250, 4 <1000, 5 >=1000 мс, 6 - ошибка чтения.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

CELLS = 200
LIMITS_MS = (8, 25, 75, 250, 1000)          # на 1 МиБ
NAMES = ("быстрые", "нормальные", "медленные", "очень медленные", "почти зависшие", "критические", "ошибки")
_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")

MODES = ("verify", "remap", "refresh", "erase")
WRITE_MODES = ("remap", "refresh", "erase")

PROGRAM = r'''
import os, sys, time, mmap
dev = os.environ["DEV"]; bs = int(os.environ["BS"]); cells_n = int(os.environ["CELLS"])
mode = os.environ.get("MODE", "verify"); writing = mode != "verify"
ss = int(os.environ.get("SS", "512"))
direct = os.environ.get("DIRECT") == "1" and hasattr(os, "O_DIRECT")
flags = ((os.O_RDWR | getattr(os, "O_DSYNC", 0)) if writing else os.O_RDONLY) | (os.O_DIRECT if direct else 0)
try:
    fd = os.open(dev, flags)
except OSError:
    fd = os.open(dev, os.O_RDWR if writing else os.O_RDONLY)
faults = set(int(x) for x in os.environ.get("SIM_FAULTS", "").split(",") if x)   # только для тестов
size = os.lseek(fd, 0, os.SEEK_END)
if size <= 0:
    print("RC=2", flush=True); sys.exit(2)
total_blk = (size + bs - 1) // bs
lo = min(total_blk - 1, max(0, int(os.environ.get("LO_LBA", "0")) * ss // bs))
hi_lba = os.environ.get("HI_LBA", "")
hi = total_blk if not hi_lba else min(total_blk, (int(hi_lba) + 1) * ss // bs + ((int(hi_lba) + 1) * ss % bs > 0))
nblk = max(1, hi - lo)
buf = mmap.mmap(-1, bs)
lim = [float(x) for x in os.environ["LIMITS"].split(",")]
hist = [0] * 7
fixed = still = 0
cells = ["."] * cells_n
bad = 0
t_last = time.monotonic(); b_last = 0; t0 = t_last

def cls(ms_mib):
    for i, l in enumerate(lim):
        if ms_mib < l:
            return i
    return 5

def emit(i, force=False):
    global t_last, b_last
    now = time.monotonic()
    if not force and now - t_last < 1.0:
        return
    sp = (i - b_last) * bs / 1048576.0 / max(now - t_last, 1e-6)
    print("PROGRESS %d" % min(100, i * 100 // nblk), flush=True)
    print("SPEED %.1f" % sp, flush=True)
    print("HIST " + " ".join(str(x) for x in hist), flush=True)
    print("CELLS " + "".join(cells), flush=True)
    if writing:
        print("FIXED %d" % fixed, flush=True)
        print("STILL %d" % still, flush=True)
    t_last = now; b_last = i

def rd(off, n, view):
    """Чтение с учётом тестовых «дефектных» секторов; True при успехе."""
    if faults and any(off <= f * ss < off + n for f in faults):
        return False
    try:
        return os.preadv(fd, [view[:n]], off) == n
    except OSError:
        return False

def wr(off, data):
    try:
        ok = os.pwritev(fd, [data], off) == len(data)
    except OSError:
        return False
    if ok and faults:
        for f in list(faults):
            if off <= f * ss < off + len(data):
                faults.discard(f)
    return ok

def timed(off, n):
    t = time.perf_counter()
    ok = rd(off, n, memoryview(buf))
    ms = (time.perf_counter() - t) * 1000.0 * (1048576.0 / n)
    return (cls(ms) if ok else 6), ok

def treat(off, n, ok):
    """Исправление блока; True, если запись прошла."""
    if mode == "erase":
        return wr(off, bytes(n))
    if ok:
        return wr(off, bytes(memoryview(buf)[:n]))
    allok = True
    sec = mmap.mmap(-1, ss)
    for so in range(0, n, ss):
        if rd(off + so, ss, memoryview(sec)):
            if mode == "refresh":
                allok = wr(off + so, bytes(sec[:ss])) and allok
        else:
            allok = wr(off + so, bytes(ss)) and allok
    return allok

i = 0
while i < nblk and (lo + i) * bs < size:
    off = (lo + i) * bs
    n = min(bs, size - off)
    c, ok = timed(off, n)
    if writing and (c == 6 or (mode != "remap" and c >= 3)):
        wrote = treat(off, n, ok)
        c2, ok2 = timed(off, n)
        if not wrote:
            print("WERR %d" % (off // ss), flush=True)
        if ok2:
            fixed += 1
        else:
            still += 1
        c = c2
    hist[c] += 1
    c0 = min(cells_n - 1, i * cells_n // nblk)
    c1 = min(cells_n - 1, max(c0, ((i + 1) * cells_n - 1) // nblk))
    for ci in range(c0, c1 + 1):
        cur = cells[ci]
        if cur == "." or int(cur) < c:
            cells[ci] = str(c)
    if c == 6:
        bad += 1
        if bad <= 300:
            print("BAD %d" % (off // ss), flush=True)
    i += 1
    emit(i)
emit(nblk, True)
print("RC=0", flush=True)
'''


def surface_script(dev: str, block_kib: int = 1024, direct: bool = True, allow_file: bool = False,
                   mode: str = "verify", sector: int = 512, sim_faults: str = "",
                   lo_lba: int = 0, hi_lba: int = -1) -> str:
    if ".." in dev.split("/") or "\n" in dev or not (_DEV.match(dev) or (allow_file and dev.startswith("/"))):
        raise ValueError("Недопустимое устройство")
    if mode not in MODES:
        raise ValueError("Недопустимый режим")
    bs = block_kib * 1024
    if bs not in (128 * 1024, 256 * 1024, 512 * 1024, 1024 * 1024, 4 * 1024 * 1024):
        raise ValueError("Недопустимый размер блока")
    if sector not in (512, 4096):
        sector = 512
    if sim_faults and (not allow_file or not re.match(r"^[0-9,]+$", sim_faults)):
        raise ValueError("Недопустимые тестовые сбои")
    lim = ",".join(str(x) for x in LIMITS_MS)
    q = _q(dev)
    rng = f" LO_LBA={max(0, int(lo_lba))}" + (f" HI_LBA={int(hi_lba)}" if int(hi_lba) >= 0 else "")
    guard = smart = after = ""
    if mode in WRITE_MODES:
        # защита: пишем только на диск, у которого ничего не смонтировано и нет подкачки
        guard = (f"if lsblk -nr -o MOUNTPOINTS {q} 2>/dev/null | grep -q .; then "
                 "echo 'На диске есть подключённые разделы или подкачка — запись запрещена'; echo RC=3; exit 3; fi; ")
        if not allow_file:
            smart = f"echo '### SMART_BEFORE'; (smartctl -A {q} 2>&1 | head -60) || true; "
            after = f"echo '### SMART_AFTER'; (smartctl -A {q} 2>&1 | head -60) || true; "
    return (
        "export LC_ALL=C; command -v python3 >/dev/null || { echo 'Нужен python3'; exit 1; }; " + guard + smart +
        f"export DEV={q} BS={bs} CELLS={CELLS} LIMITS={lim} DIRECT={1 if direct else 0} MODE={mode} SS={sector}" + rng
        + (f" SIM_FAULTS={sim_faults}" if sim_faults else "") + "; "
        "python3 -I - <<'SURFACE_PY'\n" + PROGRAM + "\nSURFACE_PY\n" + after
    )


def _q(s: str) -> str:
    import shlex
    return shlex.quote(s)


def parse_hist(line: str) -> Optional[List[int]]:
    m = re.match(r"^HIST((?: \d+){7})$", line.strip())
    return [int(x) for x in m.group(1).split()] if m else None


def parse_cells(line: str) -> Optional[str]:
    m = re.match(r"^CELLS ([.0-6]+)$", line.strip())
    return m.group(1) if m else None


def info_script(dev: str) -> str:
    """Паспорт и таблица SMART одним вызовом (только чтение)."""
    if not _DEV.match(dev or "") or ".." in dev:
        raise ValueError("Недопустимое устройство")
    q = _q(dev)
    return (f"command -v smartctl >/dev/null || {{ echo 'NO_SMARTCTL'; exit 0; }}; "
            f"out=$(smartctl -a {q} 2>&1); "
            "if echo \"$out\" | grep -qiE 'Unknown USB bridge|Unable to detect device type|Read Device Identity failed'; "
            f"then out=$(smartctl -d sat -a {q} 2>&1); fi; echo \"$out\"; exit 0")


_INFO_KEYS = (("model", ("device model", "model number", "product")), ("serial", ("serial number",)),
              ("firmware", ("firmware version", "revision")), ("capacity", ("user capacity", "total nvm capacity")),
              ("sector", ("sector sizes", "sector size", "logical block size")),
              ("rotation", ("rotation rate",)), ("form", ("form factor",)), ("transport", ("transport protocol", "sata version is")))


def parse_info(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for ln in (text or "").splitlines():
        if ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        for key, names in _INFO_KEYS:
            if k in names and key not in out and v:
                out[key] = v
        if "overall-health" in k or k == "smart health status":
            out["health"] = "FAILED" if "fail" in v.lower() else "PASSED"
    return out


def parse_attrs(text: str) -> List[Dict[str, object]]:
    """Таблица атрибутов ATA: id, name, value, worst, thresh, raw, health ok/warn/bad. Для NVMe - пары «ключ: значение»."""
    rows: List[Dict[str, object]] = []
    seen = set()
    nvme = False
    for ln in (text or "").splitlines():
        if "SMART/Health Information" in ln:
            nvme = True
            continue
        p = ln.split()
        if not nvme and len(p) >= 10 and p[0].isdigit() and p[3].isdigit() and p[5].isdigit():
            aid = int(p[0])
            if aid in seen:
                continue
            seen.add(aid)
            val, worst, thr = int(p[3]), int(p[4]) if p[4].isdigit() else 0, int(p[5])
            raw = " ".join(p[9:])
            rn = _rawint(raw)
            h = "ok"
            if thr > 0 and val <= thr:
                h = "bad"
            elif p[1] in ("Reallocated_Sector_Ct", "Current_Pending_Sector", "Offline_Uncorrectable", "Reported_Uncorrect",
                          "Reallocated_Event_Count") and rn > 0:
                h = "bad" if rn >= 50 else "warn"
            elif thr > 0 and val <= thr + 10:
                h = "warn"
            rows.append({"id": aid, "name": p[1], "value": val, "worst": worst, "thresh": thr, "raw": raw, "health": h})
        elif nvme and ":" in ln:
            k, v = ln.split(":", 1)
            k, v = k.strip(), v.strip()
            if k and v and k.lower() not in ("smart/health information (nvme log 0x02)",):
                h = "ok"
                if k == "Critical Warning" and _rawint(v) != 0:
                    h = "bad"
                elif k in ("Media and Data Integrity Errors",) and _rawint(v) > 0:
                    h = "bad"
                elif k == "Available Spare" and _rawint(v) < 10:
                    h = "bad"
                rows.append({"id": len(rows) + 1, "name": k, "value": 0, "worst": 0, "thresh": 0, "raw": v, "health": h})
    return rows


def _rawint(s: str) -> int:
    m = re.search(r"-?\d[\d,]*", s or "")
    try:
        return int(m.group(0).replace(",", "")) if m else 0
    except ValueError:
        return 0


def verdict(hist: List[int]) -> str:
    """ok / warn / bad по итоговой гистограмме."""
    total = sum(hist) or 1
    if hist[6] > 0 or hist[5] > 0:
        return "bad"
    if hist[4] > 0 or (hist[3] + hist[4]) * 100 / total > 1:
        return "warn"
    return "ok"


def summary(hist: List[int]) -> Dict[str, int]:
    return {NAMES[i]: hist[i] for i in range(7)}
