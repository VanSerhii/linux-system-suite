# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Мониторы здоровья: кольца с процентом и состоянием (температура, системный диск, батарея, каждый физический диск).
Память и подкачка здесь не показываются: они есть на живом мониторе.
Чистая функция: на входе уже собранные данные, на выходе список готовых к показу монитор-карточек (без GTK)."""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

TEMP_WARN, TEMP_BAD = 75, 85
HUES = {"temp": (251, 146, 60), "ram": (167, 139, 250), "swap": (244, 114, 182), "disk": (45, 212, 191),
        "bat": (74, 222, 128), "drive": (56, 189, 248)}
LEVEL_RGB = {"warn": (251, 191, 36), "bad": (248, 113, 113)}
HEALTH_PCT = {"ok": 100, "warn": 60, "bad": 25, "unknown": 0}
HEALTH_MARK = {"ok": "✓", "warn": "!", "bad": "✕", "unknown": "?"}


def _lvl(pct: float, warn: float, bad: float) -> str:
    return "bad" if pct >= bad else "warn" if pct >= warn else "ok"


def color(kind: str, level: str) -> tuple:
    """Цвет кольца: свой оттенок у каждого монитора, при тревоге - жёлтый или красный."""
    return LEVEL_RGB.get(level) or (HUES[kind] if kind != "drive" or level != "ok" else (52, 211, 153))


ICON = {"temp": ("sensors-temperature-symbolic", "weather-clear-symbolic"), "disk": ("drive-harddisk-symbolic",),
        "bat": ("battery-full-symbolic", "battery-symbolic"),
        "nvme": ("drive-harddisk-solidstate-symbolic", "drive-harddisk-symbolic"),
        "ssd": ("drive-harddisk-solidstate-symbolic", "drive-harddisk-symbolic"),
        "hdd": ("drive-harddisk-symbolic",), "usb": ("drive-harddisk-usb-symbolic", "drive-harddisk-symbolic"),
        "disk_other": ("drive-harddisk-symbolic",)}
KIND_NAME = {"nvme": "NVMe", "ssd": "SSD", "hdd": "HDD", "usb": "USB"}


def _state(level: str, tr: Callable[..., str]) -> str:
    return tr("hm_s_" + level)


def build(info: Dict[str, object], mem: Dict[str, int], drives: List[dict], root_usage: Optional[tuple],
          tr: Callable[..., str], human: Callable[[int], str], health_text: Callable[[str], str]) -> List[Dict[str, object]]:
    """root_usage = (всего, свободно) для «/».
    Каждый монитор: cat (что это: «Температура», «Накопитель · SSD»), icon, title (главная строка), state (слово состояния),
    facts (пары «название - значение»), pct/text/level - для кольца."""
    out: List[Dict[str, object]] = []
    t = info.get("temp")
    if isinstance(t, (int, float)):
        lv = _lvl(t, TEMP_WARN, TEMP_BAD)
        out.append({"id": "temp", "kind": "temp", "pct": min(100.0, float(t)), "text": f"{t:.0f}°", "level": lv,
                    "cat": tr("hm_c_temp"), "icon": ICON["temp"], "title": tr("hm_t_cpu"), "state": _state(lv, tr),
                    "facts": [(tr("hm_k_limit"), f"{TEMP_WARN} °C")]})
    if root_usage and root_usage[0]:
        total, free = root_usage
        pct = 100.0 * (total - free) / total
        lv = _lvl(pct, 85, 95)
        out.append({"id": "root", "kind": "disk", "pct": pct, "text": f"{pct:.0f}%", "level": lv,
                    "cat": tr("hm_c_sys"), "icon": ICON["disk"], "title": tr("hm_free_t", free=human(free)), "state": _state(lv, tr),
                    "facts": [(tr("hm_k_total"), human(total))]})
    for b in info.get("battery") or []:
        pct = float(b.get("pct") or 0)
        low = b.get("status") != "Charging" and pct <= 20
        lv = "bad" if low and pct <= 10 else "warn" if low else "ok"
        facts = []
        if b.get("health") is not None:
            facts.append((tr("hm_k_wear"), f"{b['health']}%"))
        if b.get("cycles"):
            facts.append((tr("hm_k_cycles"), str(b["cycles"])))
        out.append({"id": "bat", "kind": "bat", "pct": pct, "text": f"{pct:.0f}%", "level": lv,
                    "cat": tr("hm_c_bat"), "icon": ICON["bat"], "title": tr("hm_bs_chg" if b.get("status") == "Charging" else "hm_bs_dis"),
                    "state": _state(lv, tr), "facts": facts})
        break
    for i, d in enumerate(drives):
        h = str(d.get("health") or "unknown")
        k = str(d.get("kind") or "disk")
        facts = []
        if d.get("temp") is not None:
            facts.append((tr("hm_k_temp"), f"{d['temp']:.0f} °C"))
        if d.get("hours"):
            facts.append((tr("hm_k_hours"), tr("hm_v_hours", h=d["hours"])))
        if d.get("size"):
            facts.append((tr("hm_k_size"), human(int(d["size"]))))
        cat = tr("hm_c_drv") + (" · " + KIND_NAME[k] if k in KIND_NAME else "")
        out.append({"id": f"drive{i}", "kind": "drive", "dkind": k, "pct": float(HEALTH_PCT.get(h, 0)), "text": HEALTH_MARK.get(h, "?"),
                    "level": h if h in ("warn", "bad") else "ok", "unknown": h == "unknown",
                    "cat": cat, "icon": ICON.get(k, ICON["disk_other"]), "title": str(d.get("name") or d["devices"][0]),
                    "state": health_text(h), "facts": facts})
    return out
