# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Поиск потерянных разделов по подписям файловых систем (без TestDisk).

По началу каждой файловой системы (загрузочный сектор NTFS/FAT/exFAT, суперблок ext/XFS/btrfs/APFS/HFS+)
узнаём точный размер раздела. Диск только читается. Этот же файл запускается от root как скрипт:
    python3 -I -c "<исходник>" УСТРОЙСТВО fast|full [конец1,конец2,...]
и печатает строки SIZE / PROGRESS / FOUND {json} / DONE."""
from __future__ import annotations

import json
import os
import struct
import sys
from dataclasses import asdict, dataclass
from typing import Callable, List, Optional

MIB = 1 << 20
READ = 0x11000                      # 68 КБ: хватает и для суперблока btrfs (0x10040)
MIN_SIZE = 1 * MIB


@dataclass
class Found:
    start: int                      # байт от начала диска
    size: int                       # байт
    fs: str
    label: str = ""

    @property
    def end(self) -> int:
        return self.start + self.size


def _u16(b, o): return struct.unpack_from("<H", b, o)[0]
def _u32(b, o): return struct.unpack_from("<I", b, o)[0]
def _u64(b, o): return struct.unpack_from("<Q", b, o)[0]
def _b32(b, o): return struct.unpack_from(">I", b, o)[0]
def _b64(b, o): return struct.unpack_from(">Q", b, o)[0]


def _txt(raw: bytes) -> str:
    return raw.split(b"\0")[0].decode("utf-8", "replace").strip()


def _fat_ok(b) -> bool:
    bps, spc = _u16(b, 11), b[13]
    return (b[510:512] == b"\x55\xaa" and bps in (512, 1024, 2048, 4096) and spc in (1, 2, 4, 8, 16, 32, 64, 128)
            and _u16(b, 14) > 0 and b[16] in (1, 2))


def probe(b: bytes) -> Optional[Found]:
    """Что начинается в начале буфера b (start=0 - подставит вызывающий). None, если ничего не узнали."""
    if len(b) < 4096:
        return None
    # NTFS
    if b[3:11] == b"NTFS    " and _u16(b, 11) in (512, 1024, 2048, 4096) and b[510:512] == b"\x55\xaa":
        total = _u64(b, 0x28)
        if total > 0:
            return Found(0, (total + 1) * _u16(b, 11), "ntfs")
    # exFAT
    if b[3:11] == b"EXFAT   " and b[510:512] == b"\x55\xaa":
        shift = b[0x6C]
        if 9 <= shift <= 12:
            return Found(0, _u64(b, 0x48) << shift, "exfat")
    # FAT32 / FAT16
    if _fat_ok(b):
        total = _u16(b, 0x13) or _u32(b, 0x20)
        bps = _u16(b, 11)
        if b[0x52:0x5A] == b"FAT32   " and total:
            return Found(0, total * bps, "vfat", _txt(b[0x47:0x52]))
        if b[0x36:0x3B] == b"FAT16" or b[0x36:0x3B] == b"FAT12" or b[0x36:0x3E] == b"FAT     ":
            if total:
                return Found(0, total * bps, "vfat", _txt(b[0x2B:0x36]))
    # ext2/3/4
    if _u16(b, 1024 + 56) == 0xEF53:
        blocks, logbs = _u32(b, 1024 + 4), _u32(b, 1024 + 24)
        if blocks and logbs <= 6 and _u32(b, 1024) and _u32(b, 1024 + 32):
            compat, incompat = _u32(b, 1024 + 92), _u32(b, 1024 + 96)
            if incompat & 0x80:
                blocks |= _u32(b, 1024 + 0x150) << 32
            fs = "ext4" if incompat & 0x240 else ("ext3" if compat & 0x4 else "ext2")
            return Found(0, blocks * (1024 << logbs), fs, _txt(b[1024 + 120:1024 + 136]))
    # XFS
    if b[0:4] == b"XFSB":
        bs, blocks = _b32(b, 4), _b64(b, 8)
        if bs in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536) and blocks:
            return Found(0, bs * blocks, "xfs", _txt(b[108:120]))
    # APFS (контейнер)
    if b[32:36] == b"NXSB":
        bs, blocks = _u32(b, 36), _u64(b, 40)
        if bs in (4096, 8192, 16384, 32768, 65536) and blocks:
            return Found(0, bs * blocks, "apfs")
    # HFS+
    if b[1024:1026] in (b"H+", b"HX"):
        bs, blocks = _b32(b, 1024 + 40), _b32(b, 1024 + 44)
        if bs >= 512 and blocks:
            return Found(0, bs * blocks, "hfsplus")
    # btrfs
    if len(b) >= 0x10000 + 0x200 and b[0x10040:0x10048] == b"_BHRfS_M":
        total = _u64(b, 0x10070)
        if total:
            return Found(0, total, "btrfs", _txt(b[0x1012B:0x1012B + 256]))
    return None


def _align_up(x: int, a: int) -> int:
    return (x + a - 1) // a * a


def scan(read_at: Callable[[int, int], bytes], disk_size: int, thorough: bool = False,
         seeds: Optional[List[int]] = None, progress: Optional[Callable[[float], None]] = None,
         stop: Optional[Callable[[], bool]] = None, found_cb: Optional[Callable[[Found], None]] = None) -> List[Found]:
    """Быстро: цепочка от начала диска и от концов известных разделов (окно 128 МБ после каждой точки).
    Тщательно: весь диск с шагом 1 МБ (и сектор 63 для старых дисков), пропуская найденные разделы."""
    res: List[Found] = []
    tried = set()

    def look(o: int) -> Optional[Found]:
        if o in tried or o < 0 or o + 4096 > disk_size:
            return None
        tried.add(o)
        try:
            b = read_at(o, READ)
        except OSError:
            return None
        f = probe(b)
        if not f or f.size < MIN_SIZE or o + f.size > disk_size:
            return None
        f.start = o
        return f

    def add(f: Found):
        res.append(f)
        if found_cb:
            found_cb(f)

    if thorough:
        pos = 0
        for special in (0, 63 * 512):
            f = look(special)
            if f:
                add(f)
        pos = MIB
        while pos < disk_size:
            if stop and stop():
                break
            f = look(pos)
            if f:
                add(f)
                nxt = f.end
                g = look(nxt) if nxt % MIB else None
                if g:
                    add(g)
                    nxt = g.end
                pos = max(_align_up(nxt, MIB), pos + MIB)
            else:
                pos += MIB
            if progress and (pos // MIB) % 64 == 0:
                progress(min(1.0, pos / disk_size))
        if progress:
            progress(1.0)
        return res

    queue = [0, 63 * 512, MIB] + [s for s in (seeds or [])]
    seen_seed = set()
    done = 0
    while queue:
        if stop and stop():
            break
        s = queue.pop(0)
        if s in seen_seed:
            continue
        seen_seed.add(s)
        for k in range(0, 129):
            o = s + k * MIB if k else s
            f = look(o)
            if f:
                add(f)
                queue.append(f.end)
                queue.append(_align_up(f.end, MIB))
                break
        done += 1
        if progress:
            progress(min(0.99, done / (done + len(queue) + 1)))
    if progress:
        progress(1.0)
    return res


# ---------- сравнение с текущей таблицей ----------
def classify(found: List[Found], table: List[tuple]) -> List[tuple]:
    """table: [(start_bytes, size_bytes)]. -> [(Found, 'present'|'lost'|'conflict')]"""
    out = []
    for f in found:
        st = "lost"
        for s, z in table:
            if s == f.start:
                st = "present"
                break
            if f.start < s + z and s < f.end:
                st = "conflict"
        out.append((f, st))
    return out


# ---------- запуск от root как скрипт ----------
def main(argv: List[str]) -> int:
    dev = argv[1]
    thorough = len(argv) > 2 and argv[2] == "full"
    seeds = [int(x) for x in argv[3].split(",") if x.isdigit()] if len(argv) > 3 else []
    fh = open(dev, "rb", buffering=0)
    try:
        size = fh.seek(0, os.SEEK_END)

        def read_at(o, n):
            fh.seek(o)
            return fh.read(min(n, max(0, size - o)))
        print(f"SIZE {size}", flush=True)
        last = [-1]

        def prog(p):
            v = int(p * 100)
            if v != last[0]:
                last[0] = v
                print(f"PROGRESS {v}", flush=True)

        def fcb(f):
            print("FOUND " + json.dumps(asdict(f)), flush=True)
        res = scan(read_at, size, thorough, seeds, prog, None, fcb)
        print(f"DONE {len(res)}", flush=True)
        return 0
    finally:
        fh.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
