#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Рисует иллюстрации для карточек «Образы дисков» (оригинальные, плоский стиль) и превращает их в PNG (нужен rsvg-convert).
Запуск: python3 tools/make_illustrations.py  ->  app/img/pic_*.png (готовые PNG лежат в репозитории, при сборке пакета не нужен rsvg)."""
import os
import subprocess

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "img")
W, H = 320, 120


def defs():
    grads = {"cy": ("#38bdf8", "#6366f1"), "gr": ("#34d399", "#059669"), "vi": ("#a78bfa", "#7c3aed"), "am": ("#fbbf24", "#f97316"),
             "pk": ("#f472b6", "#db2777"), "sl": ("#64748b", "#334155")}
    s = "<defs>"
    for k, (a, b) in grads.items():
        s += f'<linearGradient id="{k}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient>'
    s += '<linearGradient id="mt" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e2e8f0"/><stop offset="0.5" stop-color="#94a3b8"/><stop offset="1" stop-color="#64748b"/></linearGradient>'
    s += '<linearGradient id="ht" x1="0" y1="0" x2="0.6" y2="1"><stop offset="0" stop-color="#f1f5f9"/><stop offset="0.55" stop-color="#cbd5e1"/><stop offset="1" stop-color="#94a3b8"/></linearGradient>'
    s += '<linearGradient id="hf" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#cbd5e1"/><stop offset="1" stop-color="#64748b"/></linearGradient>'
    s += '<radialGradient id="hh"><stop offset="0" stop-color="#f8fafc"/><stop offset="1" stop-color="#b6c2d1"/></radialGradient>'
    s += '<linearGradient id="bin" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#94a3b8"/><stop offset="0.5" stop-color="#64748b"/><stop offset="1" stop-color="#475569"/></linearGradient>'
    s += '<radialGradient id="plate"><stop offset="0" stop-color="#e2e8f0"/><stop offset="0.6" stop-color="#94a3b8"/><stop offset="1" stop-color="#cbd5e1"/></radialGradient>'
    s += '<radialGradient id="glow"><stop offset="0" stop-color="#7dd3fc" stop-opacity="0.35"/><stop offset="1" stop-color="#7dd3fc" stop-opacity="0"/></radialGradient>'
    s += '<filter id="sh" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="3" stdDeviation="3" flood-color="#000" flood-opacity="0.35"/></filter>'
    return s + "</defs>"


def disk(x, y, g="cy", s=0.95):
    """Жёсткий диск в три четверти (объёмный): крышка с дугой над пластиной, винты, цветная наклейка, борт с вентиляционными прорезями."""
    gid = {"cy": ("#7dd3fc", "#2563eb"), "gr": ("#86efac", "#16a34a"), "pk": ("#f9a8d4", "#db2777")}.get(g, ("#7dd3fc", "#2563eb"))
    top = "M14 4 H88 Q94 4 95.5 10 L101 52 Q101.6 58 95 58 H8 Q1.4 58 2 52 L6.5 10 Q8 4 14 4 Z"
    scr = "".join(f'<circle cx="{sx}" cy="{sy}" r="2.3" fill="#64748b"/><circle cx="{sx - 0.5}" cy="{sy - 0.6}" r="1.2" fill="#f1f5f9"/>'
                  f'<path d="M{sx - 1.3} {sy + 0.2} h2.6" stroke="#475569" stroke-width="0.7"/>'
                  for sx, sy in ((11, 10), (92, 10), (7.5, 52), (96.5, 52)))
    vents = "".join(f'<rect x="{64 + i * 5.2}" y="63" width="2.6" height="8.5" rx="1.1" fill="#1e293b"/>' for i in range(6))
    return (f'<g transform="translate({x} {y}) scale({s})">'
            f'<ellipse cx="52" cy="76" rx="52" ry="6" fill="#000" fill-opacity="0.35"/>'
            # борт (передняя грань) и ножки
            f'<path d="M2 52 H101 L100.5 66 Q100 74 92 74 H11 Q3 74 2.5 66 Z" fill="url(#hf)"/>'
            f'<rect x="2.5" y="55" width="98" height="1.6" fill="#fff" fill-opacity="0.55"/>'
            f'<rect x="6" y="62" width="14" height="10" rx="3" fill="#94a3b8" fill-opacity="0.55"/>{vents}'
            # крышка
            f'<path d="{top}" fill="url(#ht)" stroke="#f8fafc" stroke-opacity="0.8" stroke-width="1"/>'
            f'<path d="M16 6.5 H86" stroke="#fff" stroke-opacity="0.8" stroke-width="1.2" stroke-linecap="round"/>'
            # дуга над пластиной: тёмная канавка и светлая кромка
            f'<path d="M84 22 Q84 11 73 11 H46 A23 23 0 1 0 69 34" fill="none" stroke="#64748b" stroke-opacity="0.55" stroke-width="3" stroke-linecap="round"/>'
            f'<path d="M84 22 Q84 11 73 11 H46 A23 23 0 1 0 69 34" fill="none" stroke="#fff" stroke-opacity="0.85" stroke-width="1.2" stroke-linecap="round" transform="translate(-0.6 -0.9)"/>'
            # пластина-ступица
            f'<circle cx="46" cy="34" r="12" fill="url(#hh)" stroke="#94a3b8" stroke-width="1"/>'
            f'<circle cx="46" cy="34" r="7" fill="none" stroke="#fff" stroke-opacity="0.85" stroke-width="1"/>'
            f'<circle cx="46" cy="34" r="3.6" fill="{gid[1]}" stroke="#e2e8f0" stroke-width="1"/>'
            # наклейка цвета роли
            f'<rect x="12" y="15" width="21" height="9" rx="2" fill="url(#{g})" stroke="#0f172a" stroke-opacity="0.35"/>'
            f'<rect x="14.5" y="17.2" width="11" height="1.6" rx="0.8" fill="#fff" fill-opacity="0.9"/>'
            f'<rect x="14.5" y="20.2" width="15" height="1.6" rx="0.8" fill="#fff" fill-opacity="0.6"/>'
            f'{scr}</g>')


def file(x, y, label, g="vi", w=62, h=78):
    f = 16
    return (f'<g filter="url(#sh)"><path d="M{x} {y + 8} a8 8 0 0 1 8 -8 H{x + w - f} L{x + w} {y + f} V{y + h - 8} a8 8 0 0 1 -8 8 H{x + 8} a8 8 0 0 1 -8 -8 Z" fill="url(#{g})"/>'
            f'<path d="M{x + w - f} {y} V{y + f - 4} a4 4 0 0 0 4 4 H{x + w}" fill="#fff" fill-opacity="0.35"/>'
            f'<rect x="{x + 10}" y="{y + 30}" width="{w - 20}" height="4" rx="2" fill="#fff" fill-opacity="0.55"/>'
            f'<rect x="{x + 10}" y="{y + 40}" width="{w - 30}" height="4" rx="2" fill="#fff" fill-opacity="0.35"/>'
            f'<text x="{x + w / 2}" y="{y + h - 12}" text-anchor="middle" font-family="DejaVu Sans, sans-serif" font-weight="bold" font-size="13" fill="#fff">{label}</text></g>')


def arrow(x1, x2, y, color="#e2e8f0", dash=True):
    d = ' stroke-dasharray="2 8"' if dash else ""
    return (f'<line x1="{x1}" y1="{y}" x2="{x2 - 8}" y2="{y}" stroke="{color}" stroke-width="5" stroke-linecap="round"{d}/>'
            f'<path d="M{x2 - 14} {y - 10} L{x2} {y} L{x2 - 14} {y + 10}" fill="none" stroke="{color}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>')


def folder(x, y, g="am", w=84, h=64):
    return (f'<g filter="url(#sh)"><path d="M{x} {y + 10} a8 8 0 0 1 8 -8 H{x + 28} l8 8 H{x + w - 8} a8 8 0 0 1 8 8 V{y + h - 8} a8 8 0 0 1 -8 8 H{x + 8} a8 8 0 0 1 -8 -8 Z" fill="url(#{g})"/>'
            f'<rect x="{x + 10}" y="{y + 18}" width="{w - 20}" height="{h - 28}" rx="5" fill="#fff" fill-opacity="0.85"/>'
            f'<rect x="{x}" y="{y + 24}" width="{w}" height="{h - 24}" rx="8" fill="url(#{g})"/>'
            f'<rect x="{x + 10}" y="{y + 36}" width="{w - 20}" height="4" rx="2" fill="#fff" fill-opacity="0.5"/></g>')


def badge_check(x, y, g="gr"):
    return (f'<circle cx="{x}" cy="{y}" r="13" fill="url(#{g})" stroke="#0b1220" stroke-width="3"/>'
            f'<path d="M{x - 6} {y} l4 4.5 l8 -9" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')


def lock(x, y):
    return (f'<g transform="translate({x} {y})"><rect x="-9" y="-2" width="18" height="14" rx="3" fill="#0b1220" stroke="#fff" stroke-width="2"/>'
            f'<path d="M-5 -2 V-6 a5 5 0 0 1 10 0 V-2" fill="none" stroke="#fff" stroke-width="2.4"/></g>')


def wrap(body, w=W, h=H):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w * 2}" height="{h * 2}">{defs()}'
            f'<ellipse cx="{w / 2}" cy="{h / 2 + 4}" rx="{w * 0.47}" ry="{h * 0.45}" fill="url(#glow)"/>{body}</svg>')


def star(x, y, r, fill="#fff", op=1.0):
    return (f'<path d="M{x} {y - r} Q{x} {y} {x + r} {y} Q{x} {y} {x} {y + r} Q{x} {y} {x - r} {y} Q{x} {y} {x} {y - r}Z" fill="{fill}" fill-opacity="{op}"/>')


def broom(x, y, rot=30):
    bristles = "".join(f'<path d="M{dx} 14 L{dx * 1.45} 46" stroke="#fff" stroke-opacity="0.35" stroke-width="1"/>' for dx in (-6, -2, 2, 6))
    return (f'<g filter="url(#sh)" transform="translate({x} {y}) rotate({rot})">'
            f'<rect x="-2.6" y="-42" width="5.2" height="44" rx="2.6" fill="#cbd5e1" stroke="#64748b" stroke-width="0.8"/>'
            f'<rect x="-9" y="0" width="18" height="12" rx="3" fill="url(#sl)"/>'
            f'<path d="M-9 12 L9 12 L17 47 Q0 53 -17 47 Z" fill="url(#am)"/>{bristles}</g>')


def clean_pic():
    chips = "".join(f'<rect x="{cx}" y="{cy}" width="{cw}" height="7" rx="3.5" fill="#94a3b8" fill-opacity="{o}" transform="rotate({r} {cx} {cy})"/>'
                    for cx, cy, cw, o, r in ((14, 84, 22, 0.55, -8), (30, 94, 16, 0.4, 6), (8, 70, 12, 0.35, -14)))
    return (chips + broom(80, 54, 32)
            + star(122, 56, 10, "#a5f3fc") + star(136, 30, 5.5, "#fff", 0.9) + star(34, 34, 7, "#fde68a") + star(22, 60, 4, "#fff", 0.8))


def trash_pic():
    ribs = "".join(f'<path d="M{rx} 48 V92" stroke="#fff" stroke-opacity="0.28" stroke-width="3" stroke-linecap="round"/>' for rx in (54, 64, 74))
    return (f'<g filter="url(#sh)"><g transform="rotate(-12 70 34)"><path d="M50 14 H66 L74 22 V40 H50 Z" fill="url(#vi)"/>'
            f'<path d="M66 14 V22 H74" fill="#fff" fill-opacity="0.35"/><rect x="55" y="28" width="14" height="3" rx="1.5" fill="#fff" fill-opacity="0.6"/></g>'
            f'<path d="M36 36 H92 L87 98 Q86.5 102 82 102 H46 Q41.5 102 41 98 Z" fill="url(#bin)"/>{ribs}'
            f'<rect x="30" y="27" width="68" height="10" rx="5" fill="url(#mt)"/><rect x="53" y="20" width="22" height="9" rx="4.5" fill="url(#mt)"/></g>'
            f'<g filter="url(#sh)"><circle cx="118" cy="66" r="22" fill="url(#gr)" stroke="#0b1220" stroke-width="3"/>'
            f'<path d="M126.5 62 A10 10 0 1 0 124.5 74" fill="none" stroke="#fff" stroke-width="3.6" stroke-linecap="round"/>'
            f'<path d="M127.5 52.5 V62.5 H117.5" fill="none" stroke="#fff" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"/></g>')


def step_calendar():
    dots = "".join(f'<circle cx="{26 + i * 9}" cy="{40 + j * 9}" r="2" fill="#64748b" fill-opacity="0.55"/>' for j in range(2) for i in range(4))
    return (f'<g filter="url(#sh)"><rect x="12" y="8" width="62" height="54" rx="9" fill="#f1f5f9"/>'
            f'<path d="M12 17 a9 9 0 0 1 9 -9 H65 a9 9 0 0 1 9 9 V24 H12 Z" fill="url(#pk)"/>'
            f'<rect x="26" y="3" width="4" height="9" rx="2" fill="#475569"/><rect x="56" y="3" width="4" height="9" rx="2" fill="#475569"/>{dots}'
            f'<circle cx="62" cy="48" r="15" fill="url(#vi)" stroke="#0b1220" stroke-width="3"/>'
            f'<path d="M62 40 V48 L68 52" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></g>')


def badge(x, y, g, inner, r=15):
    return f'<g filter="url(#sh)"><circle cx="{x}" cy="{y}" r="{r}" fill="url(#{g})" stroke="#0b1220" stroke-width="3"/>{inner}</g>'


def help_pic():
    segs = "".join(f'<circle cx="80" cy="56" r="29" fill="none" stroke="#ef4444" stroke-width="15" stroke-dasharray="22.8 22.8" '
                   f'stroke-dashoffset="{-i * 45.6 - 11.4}" transform="rotate(-90 80 56)"/>' for i in range(4))
    return (f'<g filter="url(#sh)"><circle cx="80" cy="56" r="29" fill="none" stroke="#f1f5f9" stroke-width="15"/>{segs}'
            f'<circle cx="80" cy="56" r="36.5" fill="none" stroke="#0f172a" stroke-opacity="0.25"/><circle cx="80" cy="56" r="21.5" fill="none" stroke="#0f172a" stroke-opacity="0.25"/></g>'
            + badge(124, 26, "cy", '<text x="124" y="32" text-anchor="middle" font-family="DejaVu Sans, sans-serif" font-weight="bold" font-size="18" fill="#fff">?</text>', 16)
            + star(30, 30, 7, "#fde68a") + star(36, 86, 5, "#fff", 0.8))


def autostart_pic():
    rows = ""
    for i, (g, on) in enumerate((("cy", True), ("vi", True), ("am", False))):
        y = 32 + i * 21
        rows += (f'<rect x="34" y="{y}" width="16" height="16" rx="5" fill="url(#{g})"/>'
                 f'<rect x="58" y="{y + 4}" width="30" height="4" rx="2" fill="#fff" fill-opacity="0.55"/><rect x="58" y="{y + 11}" width="20" height="3" rx="1.5" fill="#fff" fill-opacity="0.25"/>'
                 f'<rect x="96" y="{y + 1}" width="26" height="14" rx="7" fill="{"#34d399" if on else "#475569"}"/>'
                 f'<circle cx="{115 if on else 103}" cy="{y + 8}" r="5.2" fill="#fff"/>')
    power = ('<path d="M145.5 14.5 A8 8 0 1 1 134.5 14.5" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round"/>'
             '<path d="M140 10 V19" stroke="#fff" stroke-width="3" stroke-linecap="round"/>')
    return (f'<g filter="url(#sh)"><rect x="24" y="20" width="108" height="80" rx="12" fill="#1e293b" stroke="#fff" stroke-opacity="0.18"/></g>{rows}'
            + badge(138, 22, "gr", power.replace("M145.5 14.5", "M144.5 16.5").replace("134.5 14.5", "131.5 16.5").replace("M140 10 V19", "M138 12 V21"), 15))


def space_pic():
    C = 2 * 3.14159 * 30
    segs, off = "", 0
    for frac, col in ((0.42, "#38bdf8"), (0.26, "#a78bfa"), (0.17, "#fbbf24"), (0.15, "#475569")):
        ln = C * frac
        segs += (f'<circle cx="56" cy="56" r="30" fill="none" stroke="{col}" stroke-width="17" stroke-dasharray="{ln - 1.6:.1f} {C - ln + 1.6:.1f}" '
                 f'stroke-dashoffset="{-off:.1f}" transform="rotate(-90 56 56)"/>')
        off += ln
    legend = "".join(f'<circle cx="108" cy="{40 + i * 20}" r="5" fill="{col}"/><rect x="118" y="{37 + i * 20}" width="{w}" height="6" rx="3" fill="#fff" fill-opacity="0.5"/>'
                     for i, (col, w) in enumerate((("#38bdf8", 30), ("#a78bfa", 22), ("#fbbf24", 16))))
    return f'<g filter="url(#sh)">{segs}</g><circle cx="56" cy="56" r="17" fill="#0f172a" fill-opacity="0.85"/>{legend}'


def dups_pic():
    return (file(26, 14, "", "vi", 62, 78) + file(60, 28, "", "cy", 62, 78)
            + badge(128, 32, "pk", '<path d="M121 29 h14 M121 36 h14" stroke="#fff" stroke-width="3.2" stroke-linecap="round"/>', 15))


def large_pic():
    return (file(40, 10, "GB", "am", 72, 90)
            + '<g filter="url(#sh)"><circle cx="116" cy="70" r="17" fill="#38bdf8" fill-opacity="0.2" stroke="#e2e8f0" stroke-width="5"/>'
              '<path d="M128 83 L142 98" stroke="#e2e8f0" stroke-width="7" stroke-linecap="round"/></g>')


def kernels_pic():
    pins = "".join(f'<path d="M{x} 20 V30 M{x} 80 V90" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>' for x in (60, 72, 88, 100)) \
        + "".join(f'<path d="M40 {y} H52 M108 {y} H120" stroke="#cbd5e1" stroke-width="4" stroke-linecap="round"/>' for y in (40, 52, 64, 74))
    return (f'<g filter="url(#sh)">{pins}<rect x="50" y="28" width="60" height="54" rx="10" fill="url(#sl)" stroke="#94a3b8" stroke-opacity="0.6"/>'
            f'<rect x="62" y="39" width="36" height="32" rx="6" fill="url(#vi)"/></g>' + star(80, 55, 9, "#fff", 0.95) + star(134, 28, 6, "#a5f3fc") + star(26, 76, 5, "#fde68a"))


def apps_pic():
    sq = "".join(f'<rect x="{x}" y="{y}" width="30" height="30" rx="9" fill="url(#{g})"/><rect x="{x + 7}" y="{y + 7}" width="16" height="16" rx="4" fill="#fff" fill-opacity="0.35"/>'
                 for x, y, g in ((34, 16, "cy"), (70, 16, "vi"), (34, 52, "gr"), (70, 52, "am")))
    return (f'<g filter="url(#sh)">{sq}</g>'
            + badge(118, 70, "pk", '<path d="M110 70 h16" stroke="#fff" stroke-width="3.6" stroke-linecap="round"/>', 16))


def history_pic():
    rows = "".join(f'<circle cx="46" cy="{y}" r="5" fill="{c}"/><rect x="58" y="{y - 5}" width="{w}" height="10" rx="5" fill="#fff" fill-opacity="{o}"/>'
                   for y, c, w, o in ((30, "#38bdf8", 52, 0.5), (55, "#34d399", 40, 0.4), (80, "#fbbf24", 48, 0.3)))
    hands = '<path d="M122 34 V45 L130 50" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
    return (f'<g filter="url(#sh)"><rect x="30" y="14" width="86" height="84" rx="12" fill="#1e293b" stroke="#fff" stroke-opacity="0.18"/></g>'
            f'<path d="M46 36 V74" stroke="#64748b" stroke-width="2"/>{rows}' + badge(122, 45, "vi", hands.replace("122 34", "122 36"), 20))


def ram_pic():
    chips = "".join(f'<rect x="{x}" y="42" width="20" height="22" rx="3" fill="#0f172a" stroke="#475569"/><rect x="{x + 4}" y="46" width="6" height="3" rx="1" fill="#64748b"/>' for x in (36, 60, 84, 108))
    gold = "".join(f'<rect x="{x}" y="74" width="4" height="10" fill="#e5c07b"/>' for x in range(30, 130, 6) if not 74 <= x <= 80)
    return (f'<g filter="url(#sh)"><rect x="22" y="32" width="116" height="52" rx="6" fill="url(#gr)"/></g>{chips}{gold}'
            + star(138, 24, 7, "#a5f3fc") + star(24, 22, 5, "#fff", 0.8))


def lifebuoy(cx, cy, r):
    rr, sw = r * 0.76, r * 0.40
    C = 2 * 3.14159 * rr
    segs = "".join(f'<circle cx="{cx}" cy="{cy}" r="{rr}" fill="none" stroke="#ef4444" stroke-width="{sw}" stroke-dasharray="{C / 8:.1f} {C / 8:.1f}" '
                   f'stroke-dashoffset="{-i * C / 4 - C / 16:.1f}" transform="rotate(-90 {cx} {cy})"/>' for i in range(4))
    return (f'<g filter="url(#sh)"><circle cx="{cx}" cy="{cy}" r="{rr}" fill="none" stroke="#f1f5f9" stroke-width="{sw}"/>{segs}'
            f'<circle cx="{cx}" cy="{cy}" r="{rr + sw / 2}" fill="none" stroke="#0f172a" stroke-opacity="0.25"/></g>')


def gear(cx, cy, r, fill="url(#sl)"):
    C = 2 * 3.14159 * (r + 3)
    return (f'<g filter="url(#sh)"><circle cx="{cx}" cy="{cy}" r="{r + 3}" fill="none" stroke="#cbd5e1" stroke-width="7" stroke-dasharray="{C / 10:.1f} {C / 10:.1f}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" stroke="#cbd5e1" stroke-width="2"/><circle cx="{cx}" cy="{cy}" r="{r * 0.4}" fill="#0f172a" fill-opacity="0.7"/></g>')


def rc_files():
    ghost = f'<g opacity="0.4">{file(26, 22, "", "vi", 62, 78)}</g><path d="M26 22 h46 l16 16 v62 h-62 z" fill="none" stroke="#e2e8f0" stroke-width="1.5" stroke-dasharray="4 4" transform="translate(0 0)"/>'
    return (ghost + arrow(104, 192, 62, "#6ee7b7") + file(214, 22, "", "vi", 62, 78) + badge_check(272, 26)
            + star(150, 26, 6, "#fde68a") + star(300, 84, 5, "#fff", 0.8))


def rc_parts():
    bars = "".join(f'<rect x="{x}" y="{y}" width="{w}" height="18" rx="9" fill="url(#{g})"/>' for x, y, w, g in ((214, 26, 70, "cy"), (214, 52, 52, "vi"), (214, 78, 62, "am")))
    ghost = '<rect x="270" y="52" width="26" height="18" rx="9" fill="none" stroke="#e2e8f0" stroke-width="2" stroke-dasharray="4 4"/>'
    return (disk(16, 22, "cy") + arrow(124, 198, 60, "#7dd3fc") + f'<g filter="url(#sh)">{bars}</g>{ghost}' + badge_check(298, 28))


def rc_fix():
    return disk(52, 22, "gr", 1.0) + gear(176, 74, 17) + gear(212, 42, 11) + star(240, 82, 6, "#a5f3fc") + star(34, 30, 6, "#fde68a")


def rc_rescue():
    crack = '<path d="M72 36 L82 48 L74 54 L88 70" fill="none" stroke="#0f172a" stroke-opacity="0.65" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>'
    return disk(44, 24, "pk", 1.0) + crack + lifebuoy(196, 64, 30) + star(250, 30, 6, "#fde68a") + star(36, 94, 5, "#fff", 0.8)


def rc_scan():
    cells = ""
    cols = {(1, 2): "#fbbf24", (3, 1): "#f87171", (4, 3): "#fbbf24"}
    for r in range(4):
        for c in range(7):
            col = cols.get((c % 7, r), "#34d399")
            cells += f'<rect x="{150 + c * 22}" y="{20 + r * 22}" width="18" height="18" rx="4" fill="{col}" fill-opacity="{0.55 if col == "#34d399" else 0.95}"/>'
    return disk(16, 22, "cy") + f'<g filter="url(#sh)">{cells}</g>'


PICS = {
    "pic_create": (wrap(disk(16, 22, "cy") + arrow(124, 198, 58, "#7dd3fc") + file(214, 21, "IMG", "vi")), W),
    "pic_restore": (wrap(file(30, 21, "IMG", "vi") + arrow(112, 194, 58, "#6ee7b7") + disk(204, 22, "gr") + badge_check(298, 24)), W),
    "pic_clone": (wrap(disk(10, 22, "cy") + arrow(116, 202, 58, "#fbcfe8") + disk(212, 22, "pk")), W),
    "pic_open": (wrap(file(30, 21, "IMG", "vi") + arrow(112, 188, 60, "#a5f3fc") + folder(206, 28, "am") + lock(286, 28)), W),
    "pic_clean": (wrap(clean_pic(), 160, 110), 160),
    "pic_trash": (wrap(trash_pic(), 160, 110), 160),
    "pic_step_files": (wrap(folder(14, 10, "am", 68, 52), 96, 72), 96),
    "pic_step_disk": (wrap(disk(7, 6, "cy", 0.8), 96, 72), 96),
    "pic_help": (wrap(help_pic(), 160, 110), 160),
    "pic_autostart": (wrap(autostart_pic(), 160, 110), 160),
    "pic_space": (wrap(space_pic(), 160, 110), 160),
    "pic_dups": (wrap(dups_pic(), 160, 110), 160),
    "pic_large": (wrap(large_pic(), 160, 110), 160),
    "pic_kernels": (wrap(kernels_pic(), 160, 110), 160),
    "pic_apps": (wrap(apps_pic(), 160, 110), 160),
    "pic_history": (wrap(history_pic(), 160, 110), 160),
    "pic_ram": (wrap(ram_pic(), 160, 110), 160),
    "pic_rc_files": (wrap(rc_files()), W),
    "pic_rc_parts": (wrap(rc_parts()), W),
    "pic_rc_fix": (wrap(rc_fix()), W),
    "pic_rc_rescue": (wrap(rc_rescue()), W),
    "pic_rc_scan": (wrap(rc_scan()), W),
    "pic_step_time": (wrap(step_calendar(), 96, 72), 96),
}


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, (svg, pw) in PICS.items():
        svg_path = os.path.join("/tmp", name + ".svg")
        with open(svg_path, "w", encoding="utf-8") as fh:
            fh.write(svg)
        subprocess.run(["rsvg-convert", "-w", str(pw * 2), svg_path, "-o", os.path.join(OUT, name + ".png")], check=True)


if __name__ == "__main__":
    main()
