# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Состояние очереди операций для виджета верхней панели: окно программы пишет файл, виджет его читает.

Файл маленький и обновляется не чаще раза в секунду; если окно закрыто или зависло, устаревший файл игнорируется."""
from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional
from . import appid

PATH = os.path.join(appid.cache_dir(), "ops.json")
MAX_AGE = 20            # секунд: старше - считаем, что окно уже не работает
RUNNING, QUEUED = "running", "queued"


def write(items: List[Dict], index: int = 0, total: int = 0, path: str = PATH, now: Optional[float] = None) -> bool:
    """items: [{title, state, pct, left, eta, speed}]; index/total - «операция N из M»."""
    clean = []
    for i in items[:12]:
        clean.append({"title": str(i.get("title", ""))[:120], "state": RUNNING if i.get("state") == RUNNING else QUEUED,
                      "pct": max(-1, min(100, int(i.get("pct", -1)))), "left": max(-1, int(i.get("left", -1))),
                      "eta": int(i.get("eta", -1)), "speed": max(0, int(i.get("speed", 0)))})
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"ts": now if now is not None else time.time(), "index": int(index), "total": int(total), "items": clean}, fh,
                      ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def read(path: str = PATH, now: Optional[float] = None) -> Optional[Dict]:
    """Свежие данные очереди или None, если операций нет / файл устарел."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not d.get("items"):
        return None
    if (now if now is not None else time.time()) - float(d.get("ts", 0)) > MAX_AGE:
        return None
    return d


def overall_pct(d: Optional[Dict]) -> int:
    """Общий процент для надписи у значка: у текущей операции; -1 если процент неизвестен."""
    if not d:
        return -1
    for i in d["items"]:
        if i.get("state") == RUNNING:
            return int(i.get("pct", -1))
    return -1
