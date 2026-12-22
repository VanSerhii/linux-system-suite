# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сводка для раздела «О программе»: что программа делала на этом компьютере (по локальному журналу действий, без GTK)."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Dict, List


def _day(ts: float) -> date:
    return datetime.fromtimestamp(ts).date()


def daily(records: List[Dict], days: int = 14, now: float = 0.0) -> List[Dict]:
    """По дню за последние `days` дней (старые первыми): сколько действий прошло успешно, с ошибкой и прочих."""
    today = _day(now or time.time())
    out = [{"date": today - timedelta(days=days - 1 - i), "ok": 0, "fail": 0, "other": 0} for i in range(days)]
    idx = {d["date"]: d for d in out}
    for r in records:
        try:
            d = idx.get(_day(float(r["t"])))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if d is None:
            continue
        st = r.get("status")
        d["ok" if st == "ok" else "fail" if st == "fail" else "other"] += 1
    return out


def summary(records: List[Dict]) -> Dict:
    ts = []
    for r in records:
        try:
            ts.append(float(r["t"]))
        except (KeyError, TypeError, ValueError):
            pass
    return {"total": len(ts),
            "fail": sum(1 for r in records if r.get("status") == "fail"),
            "scheduled": sum(1 for r in records if r.get("kind") == "schedule"),
            "since": _day(min(ts)) if ts else None}
