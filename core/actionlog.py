# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Журнал действий программы: одна строка JSON на событие (~/.local/state/linux-system-suite/actions.jsonl)."""
from __future__ import annotations

import json
import os
import time
from typing import Dict, List
from . import appid

PATH = os.path.join(appid.state_dir(), "actions.jsonl")
KEEP = 1000
LIMIT = 2000
STATUSES = ("ok", "fail", "cancel", "info")


def add(kind: str, title: str, status: str = "info", detail: str = "", path: str = PATH, now: float = 0.0) -> bool:
    """Дописывает событие. kind: job / backup / schedule / ..., status: ok / fail / cancel / info."""
    rec = {"t": int(now or time.time()), "kind": kind, "title": title[:300], "status": status if status in STATUSES else "info",
           "detail": detail[:600]}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        _rotate(path)
        return True
    except OSError:
        return False


def _rotate(path: str) -> None:
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
        if len(lines) > LIMIT:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.writelines(lines[-KEEP:])
            os.replace(tmp, path)
    except OSError:
        pass


def read(limit: int = 300, only_problems: bool = False, path: str = PATH) -> List[Dict]:
    """Последние события, новые первыми. Битые строки пропускаются."""
    out: List[Dict] = []
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        return out
    for ln in reversed(lines):
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(r, dict) or "t" not in r:
            continue
        if only_problems and r.get("status") not in ("fail", "cancel"):
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def clear(path: str = PATH) -> bool:
    try:
        os.remove(path)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False
