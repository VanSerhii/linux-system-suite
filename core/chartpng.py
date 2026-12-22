# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""График «значение во времени» в виде PNG - без cairo, только стандартная библиотека.
Область под линией, тонкие линии сетки (25/50/75 %), пунктир порога «внимание» и точка текущего значения."""
from __future__ import annotations

import struct
import zlib
from typing import Optional, Sequence, Tuple

RGB = Tuple[int, int, int]


def png(width: int, height: int, rgba: bytearray) -> bytes:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw += rgba[y * stride:(y + 1) * stride]

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 1)) + chunk(b"IEND", b""))


def _put(buf: bytearray, w: int, h: int, x: int, y: int, c: RGB, a: int) -> None:
    """Смешивание пикселя с тем, что уже нарисовано (простое «поверх»)."""
    if not (0 <= x < w and 0 <= y < h) or a <= 0:
        return
    i = (y * w + x) * 4
    ba = buf[i + 3]
    if ba == 0:
        buf[i:i + 4] = bytes((c[0], c[1], c[2], min(255, a)))
        return
    a = min(255, a)
    oa = a + ba * (255 - a) / 255
    for k in range(3):
        buf[i + k] = min(255, int((c[k] * a + buf[i + k] * ba * (255 - a) / 255) / oa + 0.5))
    buf[i + 3] = min(255, int(oa + 0.5))


def render(values: Sequence[float], width: int = 440, height: int = 120, color: RGB = (56, 189, 248),
           vmax: float = 100.0, grid: Sequence[float] = (25, 50, 75), warn: Optional[float] = None,
           warn_color: RGB = (251, 191, 36), span: Optional[int] = None) -> bytes:
    """span - сколько отсчётов помещается в ширину графика: пока данных меньше, они рисуются справа, слева пусто."""
    w, h = width, height
    buf = bytearray(w * h * 4)
    top, bot = 3, h - 3                                     # поля, чтобы линия не обрезалась

    def ypix(v: float) -> float:
        v = max(0.0, min(vmax, v))
        return bot - (bot - top) * v / vmax

    for g in grid:                                          # сетка
        y = int(round(ypix(g)))
        for x in range(0, w):
            _put(buf, w, h, x, y, (148, 163, 184), 38)
    for x in range(0, w):                                   # нулевая линия
        _put(buf, w, h, x, int(round(ypix(0))), (148, 163, 184), 70)
    if warn is not None:                                    # порог «внимание» пунктиром
        y = int(round(ypix(warn)))
        for x in range(0, w, 8):
            for dx in range(4):
                _put(buf, w, h, x + dx, y, warn_color, 120)
    vals = list(values)
    if len(vals) >= 2:
        n = len(vals)
        x0 = 0.0
        if span and span > n:
            x0 = (w - 1) * (1 - (n - 1) / (span - 1))
        ys = []
        for x in range(w):                                  # линейная интерполяция по пикселям
            if x < x0:
                ys.append(None)
                continue
            p = (x - x0) * (n - 1) / max(1.0, w - 1 - x0)
            i = min(n - 2, int(p))
            f = p - i
            ys.append(ypix(vals[i] * (1 - f) + vals[i + 1] * f))
        height_span = max(1, bot - top)
        for x in range(w):
            y0 = ys[x]
            if y0 is None:
                continue
            yn = ys[min(w - 1, x + 1)]
            if yn is None:
                yn = y0
            lo, hi = min(y0, yn), max(y0, yn)
            for y in range(int(lo), bot + 1):               # заливка: плотнее у линии, прозрачнее к низу
                depth = (y - lo) / height_span
                _put(buf, w, h, x, y, color, int(90 * (1 - min(1.0, depth)) + 10))
            for y in range(int(lo) - 1, int(hi) + 2):       # линия толщиной ~2 px
                d = 0.0 if lo - 0.5 <= y <= hi + 0.5 else min(abs(y - lo), abs(y - hi))
                _put(buf, w, h, x, y, color, int(255 * max(0.0, 1 - d / 1.6)))
        ly = int(round(ys[-1]))                             # точка текущего значения
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                r = (dx * dx + dy * dy) ** 0.5
                if r <= 4.2:
                    _put(buf, w, h, w - 6 + dx, ly + dy, (255, 255, 255) if r > 2.6 else color, 255 if r <= 3.6 else 140)
    return png(w, h, buf)


class Ring:
    """Кольцевой индикатор в виде PNG: тусклая дорожка и цветная дуга от 12 часов по часовой стрелке.
    Точки кольца считаются один раз, поэтому кадр анимации стоит около миллисекунды."""

    def __init__(self, size: int = 96, thick: float = 8.0):
        import math
        self.size, self.thick = size, thick
        c = size / 2.0
        r = c - thick / 2.0 - 1.0
        self.px = []                      # (индекс пикселя, покрытие кольцом 0..1, угол 0..2π от 12 часов по часовой, радиус-доля)
        for y in range(size):
            for x in range(size):
                d = math.hypot(x + 0.5 - c, y + 0.5 - c)
                cov = max(0.0, min(1.0, thick / 2.0 + 0.5 - abs(d - r)))
                if cov <= 0:
                    continue
                ang = math.atan2(x + 0.5 - c, -(y + 0.5 - c))
                if ang < 0:
                    ang += 2 * math.pi
                self.px.append((y * size + x, cov, ang))
        self.r = r

    def render(self, pct: float, color: RGB, track: int = 30) -> bytes:
        import math
        size = self.size
        buf = bytearray(size * size * 4)
        end = 2 * math.pi * max(0.0, min(100.0, pct)) / 100.0
        edge = 1.0 / max(self.r, 1.0)                      # ширина сглаживания торца дуги (в радианах)
        for idx, cov, ang in self.px:
            i = idx * 4
            a_track = track * cov
            fill = 0.0
            if end > 0:
                fill = max(0.0, min(1.0, (end - ang) / edge + 0.5)) if ang <= end + edge else 0.0
                if pct >= 99.5:
                    fill = 1.0
            if fill > 0:
                a = int(255 * cov * fill)
                # поверх дорожки: белая дорожка просвечивает слабо, берём цвет дуги
                buf[i:i + 4] = bytes((color[0], color[1], color[2], min(255, a + int(a_track * (1 - fill)))))
            else:
                buf[i:i + 4] = bytes((255, 255, 255, int(a_track)))
        return png(size, size, buf)
