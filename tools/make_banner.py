#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Картинки для страницы репозитория (docs/images): баннер, обложка, снимки в рамке, схема безопасности.

    python3 tools/make_banner.py     (нужны Pillow, rsvg-convert, шрифт Inter)
"""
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


def showcase(src, out, width=1500):
    """Снимок окна на фирменном фоне: скруглённые углы и тень. Сохраняется как JPEG (компактнее градиентного PNG)."""
    s = 2
    shot = Image.open(src).convert("RGB")
    shot = shot.crop((3, 3, shot.size[0] - 3, shot.size[1] - 3))              # тёмная рамка окна по краю
    pad = int(width * 0.04)
    sw = width - 2 * pad
    shot = shot.resize((sw * s, int(shot.size[1] * sw / shot.size[0]) * s), Image.LANCZOS)
    W, H = width * s, shot.size[1] + 2 * pad * s
    im = gradient(W, H).convert("RGBA")
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((pad * s, pad * s + 24, pad * s + shot.size[0], pad * s + shot.size[1] + 24), 30, fill=(0, 0, 0, 190))
    im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(36)))
    im.alpha_composite(rounded(shot, 30), (pad * s, pad * s))
    im.convert("RGB").resize((W // s, H // s), Image.LANCZOS).save(out, quality=90, optimize=True)
    print("OK", out)


def flow(out, steps, caption):
    """Схема из трёх шагов: «выбрали - увидели - подтвердили»."""
    s = 2
    w, h = 1600, 360
    W, H = w * s, h * s
    im = gradient(W, H).convert("RGBA")
    cw, gap = int(W * 0.27), int(W * 0.045)
    x0 = (W - (3 * cw + 2 * gap)) // 2
    top, bh = int(H * 0.12), int(H * 0.54)
    cards = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cards)
    for i in range(3):
        x = x0 + i * (cw + gap)
        cd.rounded_rectangle((x, top, x + cw, top + bh), 36, fill=(255, 255, 255, 20), outline=(110, 140, 205, 255), width=3)
    im.alpha_composite(cards)
    d = ImageDraw.Draw(im)
    for i, (head, text) in enumerate(steps):
        x = x0 + i * (cw + gap)
        r = int(H * 0.075)
        d.ellipse((x + 44, top + 44, x + 44 + 2 * r, top + 44 + 2 * r), fill=(37, 99, 235))
        nf = font("Inter-Bold.otf", int(r * 1.15))
        d.text((x + 44 + r, top + 44 + r), str(i + 1), font=nf, fill=(255, 255, 255), anchor="mm")
        d.text((x + 44 + 2 * r + 30, top + 44 + r), head, font=font("Inter-Bold.otf", int(H * 0.068)), fill=(255, 255, 255), anchor="lm")
        yy = top + 44 + 2 * r + 44
        for ln in text:
            d.text((x + 44, yy), ln, font=font("Inter-Regular.otf", int(H * 0.05)), fill=(176, 190, 222))
            yy += int(H * 0.072)
        if i < 2:
            ax = x + cw + gap // 2
            ay = top + bh // 2
            d.polygon([(ax - 22, ay - 34), (ax + 26, ay), (ax - 22, ay + 34)], fill=(120, 150, 215))
    d.text((W // 2, int(H * 0.88)), caption, font=font("Inter-Regular.otf", int(H * 0.05)), fill=(150, 165, 200), anchor="mm")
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
    names = ("health", "disk-manager", "backup", "cleanup", "what-happened", "uninstaller")
    for n in names:
        showcase(os.path.join(ROOT, "docs", "screenshots", n + ".png"), os.path.join(img, "shot-" + n + ".jpg"))
        e = os.path.join(ROOT, "docs", "screenshots", "en", n + ".png")
        if os.path.exists(e):
            showcase(e, os.path.join(img, "shot-" + n + "-en.jpg"))
    flow(os.path.join(img, "flow.png"),
         [("Выбираете", ["действие и параметры", "в понятном окне"]),
          ("Видите итог", ["что именно изменится", "и сколько данных затронет"]),
          ("Подтверждаете", ["ничего не происходит,", "пока не нажали «Применить»"])],
         "Перед изменением разделов программа сохраняет копию таблицы разделов — её можно откатить")
    flow(os.path.join(img, "flow-en.png"),
         [("You choose", ["an action and options", "in a clear dialog"]),
          ("You see the result", ["exactly what will change", "and how much data is affected"]),
          ("You confirm", ["nothing happens until", "you press Apply"])],
         "Before changing partitions, the program saves a copy of the partition table, so you can roll it back")
    sys.exit(0)
