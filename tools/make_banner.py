#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Баннер и обложка репозитория (docs/images): python3 tools/make_banner.py  (нужны Pillow, rsvg-convert, шрифт Inter)."""
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = "/usr/share/fonts/opentype/inter/"
LOGO_SVG = os.path.join(ROOT, "packaging", "io.github.vanserhii.SystemSuite.svg")


def font(name, size):
    return ImageFont.truetype(FONTS + name, size)


def rounded(im, radius):
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.size[0] - 1, im.size[1] - 1), radius, fill=255)
    out = im.convert("RGBA")
    out.putalpha(mask)
    return out


def gradient(w, h):
    base = Image.new("RGB", (w, h))
    px = base.load()
    c1, c2 = (9, 14, 28), (24, 44, 92)
    for y in range(h):
        for x in range(w):
            t = min(1.0, (x / w) * 0.75 + (y / h) * 0.25)
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((int(w * .45), int(-h * .3), int(w * 1.05), int(h * .9)), fill=(37, 99, 235))
    glow = glow.filter(ImageFilter.GaussianBlur(h * 0.35))
    return Image.blend(base, Image.composite(glow, base, Image.new("L", (w, h), 255)), 0.28)


def render(out, w, h, title, subtitle, chips, shot, tfac=1.0, sx=0.535, sw=0.53):
    s = 2                                            # рисуем вдвое крупнее и уменьшаем: ровные края и текст
    W, H = w * s, h * s
    im = gradient(W, H).convert("RGBA")
    # снимок окна справа: часть уходит за край, с тенью
    sh = Image.open(shot).convert("RGB")
    tw = int(W * sw)
    sh = sh.resize((tw, int(sh.size[1] * tw / sh.size[0])), Image.LANCZOS)
    sh = rounded(sh, 26)
    x, y = int(W * sx), int(H * 0.17)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x, y + 30, x + sh.size[0], y + sh.size[1] + 30), 26, fill=(0, 0, 0, 170))
    im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(40)))
    im.alpha_composite(sh, (x, y))
    # логотип, название, подпись
    logo_png = "/tmp/lss-logo.png"
    subprocess.run(["rsvg-convert", "-w", str(int(H * 0.26)), "-h", str(int(H * 0.26)), LOGO_SVG, "-o", logo_png], check=True)
    logo = Image.open(logo_png).convert("RGBA")
    d = ImageDraw.Draw(im)
    lx = int(W * 0.055)
    im.alpha_composite(logo, (lx, int(H * 0.17)))
    d.text((lx, int(H * 0.50)), title, font=font("Inter-Bold.otf", int(H * 0.115 * tfac)), fill=(255, 255, 255))
    ty = int(H * 0.50) + int(H * 0.145)
    for line in subtitle:
        d.text((lx, ty), line, font=font("Inter-Regular.otf", int(H * 0.05 * tfac)), fill=(176, 190, 222))
        ty += int(H * 0.075)
    cx, cy = lx, int(H * 0.86)
    f = font("Inter-SemiBold.otf", int(H * 0.036))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for c in chips:
        tw_ = ld.textlength(c, font=f)
        pad = int(H * 0.022)
        ld.rounded_rectangle((cx, cy - pad, cx + tw_ + 2 * pad, cy + int(H * 0.036) + pad * 1.3), 40,
                             fill=(255, 255, 255, 20), outline=(110, 140, 205, 255), width=2)
        ld.text((cx + pad, cy), c, font=f, fill=(214, 224, 247, 255))
        cx += tw_ + 2 * pad + int(H * 0.02)
    im.alpha_composite(layer)
    im.convert("RGB").resize((w, h), Image.LANCZOS).save(out)
    print("OK", out)


if __name__ == "__main__":
    ru = os.path.join(ROOT, "docs", "screenshots", "health.png")
    en = os.path.join(ROOT, "docs", "screenshots", "en", "health.png")
    img = os.path.join(ROOT, "docs", "images")
    render(os.path.join(img, "banner.png"), 1600, 620, "Linux System Suite",
           ["Диски, резервные копии, восстановление", "и очистка — в одном окне"],
           ["GTK 4", "Ubuntu · Mint · Debian", "10 языков"], ru)
    render(os.path.join(img, "banner-en.png"), 1600, 620, "Linux System Suite",
           ["Disks, backups, recovery and cleanup", "in a single window"],
           ["GTK 4", "Ubuntu · Mint · Debian", "10 languages"], en if os.path.exists(en) else ru)
    render(os.path.join(img, "social-preview.png"), 1280, 640, "Linux System Suite",
           ["Disks, backups, recovery", "and cleanup for Linux"],
           ["GTK 4", "Ubuntu · Mint · Debian"], en if os.path.exists(en) else ru, tfac=0.78, sx=0.58, sw=0.5)
    sys.exit(0)
