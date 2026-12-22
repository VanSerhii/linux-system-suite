# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Небольшие настройки окна (размер, отступ снизу под док) в ~/.config/linux-system-suite/settings.json."""
from __future__ import annotations

import json
import os
from typing import Dict, Tuple
from . import appid

PATH = os.path.join(appid.config_dir(), "settings.json")
DEFAULT_SIZE = (1180, 780)


def load(path: str = PATH) -> Dict[str, object]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: Dict[str, object], path: str = PATH) -> bool:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def clamp_pad(v) -> int:
    try:
        return max(0, min(200, int(v)))
    except (TypeError, ValueError):
        return 0


def normal_size(cfg: Dict[str, object], screen: Tuple[int, int] = (0, 0)) -> Tuple[int, int]:
    """Обычный (не развёрнутый) размер окна: сохранённый или по умолчанию, но не больше экрана с запасом под панель и док."""
    try:
        w, h = int(cfg.get("w", DEFAULT_SIZE[0])), int(cfg.get("h", DEFAULT_SIZE[1]))
    except (TypeError, ValueError):
        w, h = DEFAULT_SIZE
    w, h = max(900, w), max(600, h)
    if screen[0] > 0 and screen[1] > 0:
        w, h = min(w, max(900, screen[0] - 100)), min(h, max(600, screen[1] - 240))
    return w, h


def saved_choice(cfg: Dict[str, object], key: str, allowed) -> str:
    """Сохранённое значение (язык, вкладка) или '', если его нет или оно больше не существует."""
    v = cfg.get(key)
    return v if isinstance(v, str) and v in set(allowed) else ""
