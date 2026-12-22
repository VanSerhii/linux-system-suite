#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Рисует схематичные картинки для справки (app/help/img/*.png) из SVG через rsvg-convert.

В картинках нет слов: только макеты интерфейса и цифры-метки, поэтому они одинаковы для всех языков;
пояснения к цифрам лежат в тексте справки. Запуск: python3 tools/make_help_images.py
"""
import os
import subprocess
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "help", "img")
BG, P1, P2, BR = "#0b1020", "#131b33", "#1a2442", "#2b3760"
TX, DIM, MUT = "#e2e8f0", "#94a3b8", "#475569"
AC, GR, AM, RD, PU, TL = "#38bdf8", "#34d399", "#fbbf24", "#f87171", "#a78bfa", "#2dd4bf"


class S:
    def __init__(self, w, h):
        self.w, self.h, self.p = w, h, []

    def add(self, s):
        self.p.append(s)
        return self

    def rect(self, x, y, w, h, fill=P1, r=8, stroke=None, sw=1.2, op=None):
        st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        o = f' opacity="{op}"' if op is not None else ""
        return self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"{st}{o}/>')

    def bar(self, x, y, w, h=7, fill=MUT, op=0.9):
        return self.rect(x, y, w, h, fill, r=h / 2, op=op)

    def circle(self, x, y, r, fill=AC, stroke=None, op=None):
        st = f' stroke="{stroke}" stroke-width="1.5"' if stroke else ""
        o = f' opacity="{op}"' if op is not None else ""
        return self.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"{st}{o}/>')

    def line(self, x1, y1, x2, y2, c=BR, w=1.5, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        return self.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="{w}"{d} stroke-linecap="round"/>')

    def path(self, d, fill="none", stroke=AC, w=2):
        return self.add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>')

    def text(self, x, y, s, size=13, fill=TX, weight=700, anchor="start"):
        return self.add(f'<text x="{x}" y="{y}" font-family="Inter, DejaVu Sans, sans-serif" font-size="{size}" '
                        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>')

    def badge(self, x, y, n):
        self.circle(x, y, 13, AM, stroke="#0b1020")
        return self.text(x, y + 5, str(n), 14, "#1a1205", 800, "middle")

    def check(self, x, y, on=True):
        self.rect(x, y, 16, 16, AC if on else "none", r=4, stroke=AC if on else MUT, sw=1.6)
        if on:
            self.path(f"M{x+3.5} {y+8.5} L{x+7} {y+12} L{x+12.5} {y+4.5}", stroke="#04202e", w=2.2)
        return self

    def toggle(self, x, y, on=True):
        self.rect(x, y, 34, 18, GR if on else MUT, r=9)
        self.circle(x + (25 if on else 9), y + 9, 7, "#ffffff")
        return self

    def btn(self, x, y, w, h=26, fill=AC, label_w=None):
        self.rect(x, y, w, h, fill, r=8)
        lw = label_w or w * 0.5
        self.bar(x + (w - lw) / 2, y + h / 2 - 3.5, lw, 7, "#04202e" if fill in (AC, GR, AM) else TX, 0.85)
        return self

    def icon(self, x, y, c=AC, s=18):
        return self.rect(x, y, s, s, c, r=5, op=0.85)

    def render(self):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}">'
                f'<rect width="{self.w}" height="{self.h}" rx="14" fill="{BG}"/>' + "".join(self.p) + "</svg>")


def window(s, active=0, content_x=190):
    """Каркас окна: заголовок, боковая панель и строка статуса. Возвращает область контента."""
    W, H = s.w, s.h
    s.rect(0, 0, W, 34, "#10172b", r=14)
    s.rect(0, 20, W, 14, "#10172b", r=0)
    for i, c in enumerate((RD, AM, GR)):
        s.circle(18 + i * 18, 17, 5, c, op=0.8)
    s.rect(0, 34, 176, H - 34 - 22, "#0d1323", r=0)
    s.line(176, 34, 176, H - 22, BR, 1)
    y = 48
    for i in range(11):
        if i in (0, 3, 8):
            s.rect(10, y, 4, 12, AC, r=2, op=0.9)
            s.bar(20, y + 2, 70, 7, "#7dd3fc", 0.7)
            y += 20
            continue
        sel = (i == active)
        if sel:
            s.rect(8, y - 3, 160, 22, "#1e3a5f", r=8, stroke=AC, sw=1)
        s.icon(16, y, AC if sel else MUT, 14)
        s.bar(38, y + 3, 60 + (i * 13) % 50, 7, TX if sel else DIM, 0.8)
        y += 24
    s.rect(0, H - 22, W, 22, "#0a0f1d", r=0)
    s.bar(14, H - 14, 120, 6, DIM, 0.6)
    return content_x


def hero(s, x, y, w, icon=AC):
    s.rect(x, y, w, 52, P2, r=12, stroke=BR)
    s.rect(x + 12, y + 10, 32, 32, icon, r=9, op=0.85)
    s.bar(x + 56, y + 14, 150, 9, TX, 0.9)
    s.bar(x + 56, y + 31, min(300, w - 80), 6, DIM, 0.6)


def save(name, s):
    os.makedirs(OUT, exist_ok=True)
    svg = os.path.join(OUT, name + ".svg")
    png = os.path.join(OUT, name + ".png")
    open(svg, "w").write(s.render())
    subprocess.run(["rsvg-convert", "-w", str(s.w * 2), svg, "-o", png], check=True)
    os.remove(svg)


IMAGES = {}


def image(fn):
    IMAGES[fn.__name__] = fn
    return fn


# ---------------------------------------------------------------- обзор окна
@image
def overview():
    s = S(640, 380)
    window(s, active=1)
    # шапка: кнопки справа
    for i, x in enumerate((416, 444, 472)):
        s.rect(x, 8, 22, 18, P2, r=6, stroke=BR)
    s.rect(500, 8, 70, 18, P2, r=6, stroke=BR)
    s.bar(508, 14, 50, 6, DIM, 0.8)
    # содержимое
    hero(s, 192, 46, 432)
    for i in range(2):
        for j in range(3):
            x, y = 192 + j * 146, 112 + i * 100
            s.rect(x, y, 138, 88, P1, r=12, stroke=BR)
            s.icon(x + 12, y + 12, [AC, GR, AM, PU, TL, RD][i * 3 + j], 24)
            s.bar(x + 12, y + 48, 90, 8, TX, 0.8)
            s.bar(x + 12, y + 64, 110, 6, DIM, 0.55)
    s.bar(192, 322, 200, 7, DIM, 0.5)
    # метки
    s.badge(160, 52, 1)            # боковая панель
    s.badge(402, 40, 2)            # кнопки шапки
    s.badge(536, 40, 3)            # язык
    s.badge(620, 116, 4)           # область содержимого
    s.badge(150, 366, 5)           # строка статуса
    return s


# ---------------------------------------------------------------- здоровье
@image
def health():
    s = S(640, 340)
    window(s, active=1)
    hero(s, 192, 44, 432, GR)
    s.rect(192, 106, 142, 70, P1, r=12, stroke=BR)
    s.circle(222, 141, 18, "none", stroke=GR)
    s.text(222, 147, "A", 16, GR, 800, "middle")
    s.bar(250, 125, 70, 8, TX, 0.85)
    s.bar(250, 143, 60, 6, DIM, 0.6)
    s.bar(250, 158, 48, 6, DIM, 0.5)
    # плитки
    for j, (c, w) in enumerate(((AC, 52), (PU, 70), (AM, 38))):
        x = 346 + j * 94
        s.rect(x, 106, 86, 70, P1, r=12, stroke=BR)
        s.bar(x + 10, 118, 40, 6, DIM, 0.7)
        s.rect(x + 10, 134, 66, 10, P2, r=5)
        s.rect(x + 10, 134, w, 10, c, r=5)
        s.bar(x + 10, 154, 52, 6, TX, 0.7)
    # график
    s.rect(192, 186, 432, 70, P1, r=12, stroke=BR)
    s.path("M204 240 L236 228 L268 236 L300 214 L332 222 L364 205 L396 226 L428 210 L460 232 L492 212 L524 218 L556 204 L610 214", stroke=AC)
    s.path("M204 246 L240 244 L280 240 L320 243 L360 238 L400 240 L440 236 L480 238 L520 235 L560 238 L610 236", stroke=PU)
    # проверки
    for k in range(3):
        y = 264 + k * 22
        s.circle(204, y + 8, 6, [GR, AM, GR][k])
        s.bar(220, y + 5, 150 + k * 20, 7, TX, 0.75)
        s.rect(540, y, 70, 17, P2, r=8, stroke=[GR, AM, GR][k], sw=1)
        s.bar(550, y + 6, 50, 5, [GR, AM, GR][k], 0.8)
    s.badge(334, 92, 1)           # итог
    s.badge(574, 92, 2)           # плитки
    s.badge(610, 196, 3)          # живой график
    s.badge(618, 282, 4)          # проверки
    return s


# ---------------------------------------------------------------- мастер
@image
def wizard():
    s = S(640, 330)
    window(s, active=2)
    hero(s, 192, 44, 432, AM)
    s.rect(192, 106, 432, 24, P2, r=12, stroke=BR)
    s.bar(210, 114, 80, 7, DIM, 0.6)
    cols = [AC, GR, AM, RD, PU, TL]
    for i in range(3):
        for j in range(2):
            x, y = 192 + j * 220, 140 + i * 56
            s.rect(x, y, 212, 48, P1, r=10, stroke=BR)
            s.icon(x + 10, y + 12, cols[i * 2 + j], 24)
            s.bar(x + 46, y + 13, 110, 8, TX, 0.85)
            s.bar(x + 46, y + 28, 140, 6, DIM, 0.5)
    s.badge(612, 118, 1)
    s.badge(404, 164, 2)
    return s


# ---------------------------------------------------------------- место: папки
@image
def space_folders():
    s = S(640, 330)
    window(s, active=4)
    hero(s, 192, 44, 432, AC)
    s.rect(192, 106, 200, 24, P2, r=12, stroke=BR)       # выбор диска
    s.bar(204, 114, 90, 7, TX, 0.8)
    s.btn(404, 106, 80, 24)
    rows = [(380, AM), (280, AC), (210, AC), (130, GR), (70, GR), (36, GR)]
    for i, (w, c) in enumerate(rows):
        y = 142 + i * 28
        s.rect(192, y, 432, 24, P1, r=8, stroke=BR)
        s.icon(200, y + 3, c, 18)
        s.bar(226, y + 8, 80 + (i * 17) % 50, 7, TX, 0.8)
        s.rect(400, y + 8, 150, 8, P2, r=4)
        s.rect(400, y + 8, w * 150 / 380, 8, c, r=4)
        s.bar(560, y + 8, 50, 7, DIM, 0.7)
    s.badge(300, 118, 1)           # выбор диска
    s.badge(374, 154, 2)           # тяжёлые папки сверху
    return s


# ---------------------------------------------------------------- список с отметками (большие файлы / дубликаты)
@image
def file_lists():
    s = S(640, 330)
    window(s, active=4)
    hero(s, 192, 44, 432, PU)
    for i in range(5):
        y = 108 + i * 32
        s.rect(192, y, 432, 26, P1, r=8, stroke=BR)
        s.check(202, y + 5, on=i in (1, 2))
        s.icon(228, y + 4, [AC, PU, AM, GR, TL][i], 18)
        s.bar(254, y + 10, 120 + (i * 21) % 80, 7, TX, 0.8)
        s.bar(560, y + 10, 52, 7, DIM, 0.7)
    s.rect(192, 276, 432, 40, P2, r=10, stroke=BR)
    s.bar(204, 292, 120, 7, TX, 0.8)
    s.btn(420, 284, 90, 24, MUT)
    s.btn(520, 284, 94, 24, AC)
    s.badge(206, 100, 1)
    s.badge(300, 266, 2)
    s.badge(566, 272, 3)
    return s


# ---------------------------------------------------------------- Диск Менеджер: карта
@image
def disk_map():
    s = S(640, 360)
    window(s, active=5)
    hero(s, 192, 44, 432, AC)
    # диск 1: разделы
    s.rect(192, 108, 432, 64, P1, r=12, stroke=BR)
    parts = [(60, AM, "EFI"), (24, MUT, ""), (190, AC, "NTFS"), (100, GR, "ext4")]
    x = 200
    for w, c, t in parts:
        s.rect(x, 116, w, 48, c, r=6, op=0.88)
        if t:
            s.text(x + w / 2, 145, t, 12, "#04202e", 800, "middle")
        x += w + 4
    s.rect(x, 116, 624 - 8 - x, 48, "none", r=6, stroke=MUT, sw=1.4)
    # выбранный: рамка
    s.rect(290, 112, 194, 56, "none", r=8, stroke=TX, sw=2)
    # сведения + кнопки операций
    s.rect(192, 182, 432, 40, P1, r=10, stroke=BR)
    s.bar(204, 196, 160, 7, TX, 0.8)
    s.bar(204, 208, 220, 6, DIM, 0.55)
    for i in range(8):
        x = 192 + i * 54
        s.rect(x, 232, 50, 30, P2, r=8, stroke=BR)
        s.icon(x + 16, 238, [AC, GR, AM, PU, TL, AC, RD, GR][i], 18)
    for i in range(4):
        x = 192 + i * 54
        s.rect(x, 270, 50, 30, P2, r=8, stroke=BR)
        s.icon(x + 16, 276, [PU, AC, AM, GR][i], 18)
    # подвал: применить
    s.rect(192, 312, 432, 28, "#10172b", r=10, stroke=BR)
    s.bar(204, 322, 130, 7, DIM, 0.7)
    s.btn(540, 316, 76, 20, AC)
    s.badge(206, 100, 1)       # карта
    s.badge(580, 202, 2)       # сведения
    s.badge(480, 288, 3)       # операции
    s.badge(524, 326, 4)       # применить
    return s


# ---------------------------------------------------------------- очередь операций
@image
def op_queue():
    s = S(640, 330)
    s.rect(14, 14, 612, 70, P1, r=12, stroke=BR)
    x = 28
    for w, c in ((90, AM), (250, AC), (170, GR)):
        s.rect(x, 44, w, 28, c, r=6, op=0.85)
        x += w + 6
    s.rect(x, 44, 612 - x + 6, 28, "none", r=6, stroke=MUT)
    s.rect(14, 96, 612, 70, P1, r=12, stroke=BR)
    x = 28
    for w, c in ((90, AM), (150, AC), (70, TL), (170, GR)):
        s.rect(x, 126, w, 28, c, r=6, op=0.85)
        x += w + 6
    s.rect(x, 126, 612 - x + 6, 28, "none", r=6, stroke=MUT)
    s.rect(14, 180, 612, 134, P2, r=12, stroke=BR)
    for i in range(3):
        y = 192 + i * 30
        s.circle(36, y + 12, 11, AC if i == 0 else MUT, op=0.9)
        s.text(36, y + 17, str(i + 1), 12, "#04202e", 800, "middle")
        s.bar(58, y + 9, 140 + i * 40, 7, TX, 0.8)
        s.rect(540, y + 1, 70, 22, "none", r=8, stroke=MUT)
    s.btn(436, 282, 90, 24, MUT)
    s.btn(534, 282, 80, 24, AC)
    s.badge(600, 54, 1)
    s.badge(600, 186, 2)
    s.badge(528, 272, 3)
    return s


# ---------------------------------------------------------------- резервные копии
@image
def backup():
    s = S(640, 340)
    window(s, active=6)
    hero(s, 192, 44, 432, TL)
    s.rect(192, 106, 432, 70, P1, r=12, stroke=BR)
    s.icon(204, 118, TL, 26)
    s.bar(240, 120, 140, 8, TX, 0.85)
    s.bar(240, 136, 220, 6, DIM, 0.55)
    s.bar(240, 150, 120, 6, DIM, 0.45)
    s.btn(430, 138, 56, 24, AC)
    s.btn(492, 138, 56, 24, MUT)
    s.btn(554, 138, 60, 24, MUT)
    # версии: таймлайн
    s.rect(192, 186, 432, 120, P1, r=12, stroke=BR)
    s.line(222, 200, 222, 296, BR, 2)
    for i in range(4):
        y = 204 + i * 28
        s.circle(222, y + 6, 6, GR if i == 0 else AC)
        s.bar(240, y + 2, 90 + i * 12, 7, TX, 0.8)
        s.bar(240, y + 14, 150, 5, DIM, 0.5)
        s.btn(540, y - 2, 70, 22, MUT)
    s.badge(206, 100, 1)
    s.badge(398, 130, 2)
    s.badge(206, 196, 3)
    s.badge(618, 214, 4)
    return s


# ---------------------------------------------------------------- восстановление: что выбрать
@image
def recovery_flow():
    s = S(640, 360)
    s.rect(220, 14, 200, 44, P2, r=12, stroke=AC)
    s.bar(250, 32, 140, 8, TX, 0.9)
    cols = [(AC, "A"), (AM, "B"), (RD, "C"), (PU, "D")]
    xs = [30, 190, 350, 510]
    for i, (c, t) in enumerate(cols):
        x = xs[i]
        s.path(f"M320 58 C320 88 {x+50} 78 {x+50} 104", stroke=c, w=2)
        s.rect(x, 104, 100, 54, P1, r=12, stroke=c)
        s.icon(x + 10, 114, c, 22)
        s.bar(x + 12, 142, 74, 6, DIM, 0.7)
        s.path(f"M{x+50} 158 L{x+50} 190", stroke=c, w=2)
        s.rect(x, 190, 100, 60, P2, r=12, stroke=BR)
        s.bar(x + 12, 204, 70, 7, TX, 0.8)
        s.bar(x + 12, 220, 50, 6, DIM, 0.55)
        s.bar(x + 12, 234, 62, 6, DIM, 0.45)
    # итог: результат
    s.rect(160, 284, 320, 52, P2, r=12, stroke=GR)
    s.check(180, 302, True)
    s.bar(208, 304, 160, 8, TX, 0.85)
    s.bar(208, 318, 220, 6, DIM, 0.55)
    for i, x in enumerate(xs):
        s.badge(x + 86, 110, i + 1)
    for x in xs:
        s.path(f"M{x+50} 250 C{x+50} 268 320 262 320 284", stroke=MUT, w=1.5)
    return s


# ---------------------------------------------------------------- проверка поверхности
@image
def surface_map():
    s = S(640, 340)
    s.rect(14, 14, 612, 224, P1, r=12, stroke=BR)
    import random
    rnd = random.Random(7)
    cols = [GR] * 90 + [TL] * 4 + [AM] * 5 + [RD] * 2
    for r in range(10):
        for c in range(34):
            x, y = 28 + c * 17.6, 28 + r * 20
            col = rnd.choice(cols)
            if 22 <= c <= 25 and r in (5, 6):
                col = AM if r == 5 else RD
            s.rect(x, y, 14.5, 16, col, r=3, op=0.85)
    s.rect(14, 250, 612, 76, P1, r=12, stroke=BR)
    s.path("M28 308 L70 296 L110 298 L150 292 L190 297 L230 294 L270 300 L310 296 L350 302 L380 292 L400 318 L420 310 L460 296 L500 298 L540 292 L610 296", stroke=AC, w=2.2)
    s.line(28, 268, 610, 268, BR, 1, "4 4")
    s.badge(600, 36, 1)
    s.badge(600, 258, 2)
    return s


# ---------------------------------------------------------------- очистка системы
@image
def cleaner():
    s = S(640, 340)
    window(s, active=8)
    hero(s, 192, 44, 432, AM)
    s.rect(192, 106, 432, 40, P2, r=12, stroke=BR)
    s.text(206, 132, "1.8 GB", 18, AM, 800)
    s.btn(520, 112, 96, 28, AC)
    for i in range(5):
        y = 154 + i * 34
        s.rect(192, y, 432, 28, P1, r=10, stroke=BR)
        s.icon(202, y + 5, [AC, GR, AM, PU, TL][i], 18)
        s.bar(230, y + 10, 120 + i * 14, 7, TX, 0.8)
        s.rect(480, y + 5, 52, 18, "none", r=9, stroke=[GR, GR, GR, AM, GR][i])
        s.bar(540, y + 10, 30, 7, DIM, 0.8)
        s.btn(574, y + 3, 42, 22, MUT)
    s.badge(182, 126, 1)
    s.badge(506, 168, 2)
    s.badge(618, 168, 3)
    return s


# ---------------------------------------------------------------- деинсталлятор
@image
def uninstaller():
    s = S(640, 340)
    window(s, active=9)
    hero(s, 192, 44, 432, RD)
    s.rect(192, 106, 300, 24, P2, r=12, stroke=BR)
    s.bar(206, 114, 80, 7, DIM, 0.6)
    s.rect(500, 106, 124, 24, P2, r=12, stroke=BR)
    for i in range(5):
        y = 140 + i * 32
        s.rect(192, y, 432, 26, P1, r=8, stroke=BR)
        s.check(202, y + 5, on=i in (0, 2))
        s.icon(228, y + 4, [AC, PU, AM, GR, TL][i], 18)
        s.bar(254, y + 10, 110 + (i * 23) % 70, 7, TX, 0.8)
        s.bar(560, y + 10, 52, 7, DIM, 0.7)
    s.rect(192, 304, 432, 28, P2, r=10, stroke=BR)
    s.btn(430, 307, 90, 22, MUT)
    s.btn(526, 307, 90, 22, RD)
    s.badge(180, 118, 1)
    s.badge(218, 168, 2)
    s.badge(524, 296, 3)
    return s


# ---------------------------------------------------------------- автозагрузка
@image
def autostart():
    s = S(640, 320)
    window(s, active=10)
    hero(s, 192, 44, 432, GR)
    for i in range(5):
        y = 108 + i * 36
        s.rect(192, y, 432, 30, P1, r=10, stroke=BR)
        s.icon(204, y + 6, [AC, PU, AM, GR, TL][i], 18)
        s.bar(234, y + 11, 120 + (i * 19) % 80, 7, TX, 0.8)
        s.toggle(500, y + 6, on=i not in (1, 3))
        s.rect(550, y + 4, 62, 22, "none", r=8, stroke=MUT)
    s.badge(486, 122, 1)
    s.badge(618, 122, 2)
    return s


# ---------------------------------------------------------------- ОЗУ и процессы
@image
def ram():
    s = S(640, 340)
    window(s, active=11)
    hero(s, 192, 44, 432, PU)
    s.rect(192, 106, 432, 50, P1, r=12, stroke=BR)
    s.rect(206, 118, 400, 12, P2, r=6)
    s.rect(206, 118, 250, 12, AM, r=6)
    s.bar(206, 138, 150, 6, DIM, 0.6)
    for i in range(5):
        y = 166 + i * 28
        s.rect(192, y, 432, 24, P1, r=8, stroke=BR)
        s.check(200, y + 4, on=i in (0, 1))
        s.icon(224, y + 3, [AC, PU, AM, GR, TL][i], 18)
        s.bar(250, y + 9, 110 + (i * 17) % 60, 7, TX, 0.8)
        s.rect(470, y + 8, 80, 8, P2, r=4)
        s.rect(470, y + 8, [70, 52, 36, 22, 10][i], 8, [RD, AM, AM, GR, GR][i], r=4)
        s.bar(560, y + 9, 46, 7, DIM, 0.7)
    s.badge(614, 118, 1)
    s.badge(534, 160, 3)
    s.badge(280, 160, 2)
    return s


# ---------------------------------------------------------------- журнал
@image
def history():
    s = S(640, 320)
    window(s, active=12)
    hero(s, 192, 44, 432, TL)
    for i in range(7):
        y = 108 + i * 28
        s.rect(192, y, 432, 24, P1, r=8, stroke=BR)
        c = [GR, GR, RD, GR, AM, GR, GR][i]
        s.circle(206, y + 12, 6, c)
        s.bar(222, y + 9, 140 + (i * 19) % 90, 7, TX, 0.8)
        s.bar(540, y + 9, 70, 7, DIM, 0.6)
    s.badge(188, 120, 1)
    s.badge(188, 176, 2)
    return s


# ---------------------------------------------------------------- «О программе»
@image
def about():
    s = S(640, 400)
    window(s, active=11)
    hero(s, 192, 44, 432, AC)
    s.rect(548, 58, 66, 24, AC, r=8)                         # кнопка GitHub
    s.rect(300, 54, 54, 16, "#6366f1", r=8, op=0.9)           # метка версии
    s.rect(192, 106, 432, 128, P1, r=12, stroke=BR)           # график активности
    s.bar(206, 118, 120, 8, TX, 0.85)
    for i, (a, b) in enumerate([(30, 0), (12, 0), (0, 0), (44, 10), (22, 0), (8, 0), (36, 0), (0, 0), (52, 0), (18, 12),
                                (26, 0), (0, 0), (40, 0), (60, 0)]):
        x = 210 + i * 29
        y = 222
        if b:
            s.rect(x, y - a - b, 18, b, RD, r=3)
        if a:
            s.rect(x, y - a, 18, a, GR, r=3)
        else:
            s.rect(x, y - 3, 18, 3, MUT, r=1.5, op=0.6)
    s.rect(192, 244, 432, 54, P1, r=12, stroke=BR)            # обновления
    s.bar(206, 256, 100, 8, TX, 0.85)
    s.bar(206, 274, 300, 6, DIM, 0.55)
    s.rect(520, 262, 92, 24, P2, r=8, stroke=AC)
    s.rect(192, 308, 432, 46, P1, r=12, stroke=BR)            # сброс
    s.bar(206, 320, 90, 8, TX, 0.85)
    s.bar(206, 336, 280, 6, DIM, 0.55)
    s.rect(520, 322, 92, 22, P2, r=8, stroke=RD)
    s.badge(618, 60, 1)
    s.badge(204, 150, 2)
    s.badge(614, 262, 3)
    s.badge(614, 322, 4)
    return s


# ---------------------------------------------------------------- «Сообщить об ошибке»
@image
def bugreport():
    s = S(640, 400)
    s.rect(60, 10, 520, 380, P2, r=14, stroke=BR)
    s.bar(80, 26, 140, 9, TX, 0.9)
    for i in range(3):
        s.rect(80, 48 + i * 40, 480, 34, P1, r=10, stroke=BR)
        s.circle(98, 65 + i * 40, 8, [AC, GR, RD][i], op=0.9)
        s.bar(116, 58 + i * 40, 90, 7, TX, 0.8)
        s.bar(116, 71 + i * 40, 340, 5, DIM, 0.5)
    s.rect(80, 176, 480, 22, P1, r=8, stroke=BR)              # поле «что случилось»
    s.bar(92, 184, 150, 6, DIM, 0.6)
    s.rect(80, 208, 480, 120, "#0a0f1d", r=10, stroke=BR)     # просмотр отчёта
    for i in range(8):
        s.bar(92, 220 + i * 13, 120 + (i * 53) % 260, 5, GR if i % 3 else AM, 0.6)
    for i, (w, f, st) in enumerate([(100, P2, BR), (100, P2, BR), (118, P2, AC), (130, AC, None)]):
        x = 80 + sum([110, 110, 128][:i])
        s.rect(x if i < 3 else 430, 342, w if i < 3 else 130, 28, f, r=9, stroke=st)
    s.badge(70, 218, 1)
    s.badge(70, 187, 2)
    s.badge(130, 342, 3)
    s.badge(560, 342, 4)
    return s


# ---------------------------------------------------------------- как устроен диск (для новичков)
@image
def concept_disk():
    s = S(640, 330)
    # 1. физический диск
    s.rect(30, 24, 580, 56, P1, r=14, stroke=BR)
    s.icon(46, 38, AC, 28)
    s.bar(88, 44, 160, 9, TX, 0.85)
    s.bar(88, 60, 110, 6, DIM, 0.55)
    # 2. разделы
    s.path("M320 80 L320 100", stroke=MUT, w=2)
    parts = [(70, AM), (250, AC), (150, GR), (90, PU)]
    x = 30
    for w, c in parts:
        s.rect(x, 104, w, 56, c, r=8, op=0.88)
        x += w + 6
    s.rect(x, 104, 610 - x, 56, "none", r=8, stroke=MUT, sw=1.4)
    # 3. файловые системы
    s.text(65, 138, "EFI", 13, "#1a1205", 800, "middle")
    s.text(186, 138, "NTFS", 14, "#04202e", 800, "middle")
    s.text(426, 138, "ext4", 14, "#06281d", 800, "middle")
    s.text(546, 138, "APFS", 13, "#1a1038", 800, "middle")
    # 4. папки и файлы внутри выбранного раздела
    s.path("M186 160 L186 186", stroke=MUT, w=2)
    s.rect(30, 188, 400, 124, P2, r=14, stroke=BR)
    for i in range(3):
        y = 202 + i * 34
        s.icon(46, y, AM, 22)
        s.bar(78, y + 7, 100 + i * 20, 7, TX, 0.8)
        for k in range(3):
            s.rect(250 + k * 56, y - 2, 46, 26, P1, r=6, stroke=BR)
            s.bar(258 + k * 56, y + 8, 30, 6, DIM, 0.6)
    # подписи-цифры
    s.badge(600, 52, 1)
    s.badge(622, 100, 2)
    s.badge(120, 106, 3)
    s.badge(448, 200, 4)
    return s


# ---------------------------------------------------------------- безопасность
@image
def safety():
    s = S(640, 300)
    items = [(AC, "check"), (GR, "trash"), (AM, "copy"), (PU, "lock")]
    for i, (c, kind) in enumerate(items):
        x = 18 + i * 154
        s.rect(x, 20, 142, 190, P1, r=14, stroke=BR)
        s.circle(x + 71, 72, 30, c, op=0.2)
        s.circle(x + 71, 72, 30, "none", stroke=c)
        if kind == "check":
            s.path(f"M{x+56} 74 L{x+67} 85 L{x+88} 60", stroke=c, w=4)
        elif kind == "trash":
            s.rect(x + 57, 62, 28, 28, "none", r=4, stroke=c, sw=3)
            s.line(x + 52, 60, x + 90, 60, c, 3)
            s.line(x + 64, 55, x + 78, 55, c, 3)
        elif kind == "copy":
            s.rect(x + 54, 56, 24, 28, "none", r=4, stroke=c, sw=3)
            s.rect(x + 64, 66, 24, 28, P1, r=4, stroke=c, sw=3)
        else:
            s.rect(x + 56, 72, 30, 22, "none", r=5, stroke=c, sw=3)
            s.path(f"M{x+62} 72 L{x+62} 64 C{x+62} 52 {x+80} 52 {x+80} 64 L{x+80} 72", stroke=c, w=3)
        s.bar(x + 18, 124, 106, 8, TX, 0.85)
        s.bar(x + 18, 144, 96, 6, DIM, 0.55)
        s.bar(x + 18, 158, 80, 6, DIM, 0.5)
        s.bar(x + 18, 172, 90, 6, DIM, 0.45)
        s.badge(x + 20, 38, i + 1)
    s.rect(18, 226, 604, 56, P2, r=14, stroke=BR)
    s.icon(34, 242, GR, 24)
    s.bar(70, 244, 220, 8, TX, 0.85)
    s.bar(70, 260, 360, 6, DIM, 0.55)
    return s


if __name__ == "__main__":
    only = set(sys.argv[1:])
    for name, fn in IMAGES.items():
        if only and name not in only:
            continue
        save(name, fn())
        print("ok", name)
