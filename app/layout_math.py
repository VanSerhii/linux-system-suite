# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Расчёт ширины блоков пропорционально весу, без GTK (проверяется тестами)."""
from __future__ import annotations


def split_widths(total: int, weights: list, min_w: int, gap: int) -> list:
    """Ширины блоков: пропорционально весам, но не меньше min_w.

    Сумма ширин + промежутки всегда равна total, ширина блока никогда не больше места.
    Если места не хватает даже на минимумы - все блоки сжимаются поровну.
    """
    n = len(weights)
    if n == 0:
        return []
    avail = max(0, total - gap * (n - 1))
    if avail <= min_w * n:
        base, extra = divmod(avail, n)
        return [base + (1 if i < extra else 0) for i in range(n)]
    w = [max(1, x) for x in weights]
    fixed = set()
    while True:
        rest = avail - min_w * len(fixed)
        free_w = sum(w[i] for i in range(n) if i not in fixed)
        if free_w <= 0:
            break
        grew = False
        for i in range(n):
            if i not in fixed and rest * w[i] / free_w < min_w:
                fixed.add(i)
                grew = True
        if not grew:
            break
    rest = avail - min_w * len(fixed)
    free_w = sum(w[i] for i in range(n) if i not in fixed)
    out = [min_w if i in fixed else int(rest * w[i] / free_w) for i in range(n)]
    out[-1] += avail - sum(out)      # остаток от округления
    return out
