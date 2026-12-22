import time
from datetime import date

from core import about_stats as S


def test_daily_counts_and_range():
    now = time.mktime((2026, 12, 19, 12, 0, 0, 0, 0, -1))
    rec = [{"t": now, "status": "ok"}, {"t": now - 60, "status": "fail"}, {"t": now - 86400, "status": "cancel"},
           {"t": now - 40 * 86400, "status": "ok"}, {"bad": 1}]
    d = S.daily(rec, 14, now)
    assert len(d) == 14 and d[-1]["date"] == date(2026, 12, 19) and d[0]["date"] == date(2026, 12, 6)
    assert (d[-1]["ok"], d[-1]["fail"], d[-2]["other"]) == (1, 1, 1)
    assert sum(x["ok"] + x["fail"] + x["other"] for x in d) == 3         # старая и битая записи не считаются


def test_summary():
    s = S.summary([{"t": 1.7e9, "kind": "schedule", "status": "fail"}, {"t": 1.8e9, "kind": "job", "status": "ok"}])
    assert (s["total"], s["fail"], s["scheduled"]) == (2, 1, 1) and s["since"].year == 2023
    assert S.summary([])["since"] is None
