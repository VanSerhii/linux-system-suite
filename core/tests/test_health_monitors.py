import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import health_monitors as M  # noqa: E402


def tr(k, **a):
    return k + (str(sorted(a.items())) if a else "")


def test_build_monitors_levels_and_order():
    info = {"temp": 88.0, "battery": [{"pct": 8, "status": "Discharging", "health": 91, "cycles": 300}]}
    mem = {"MemTotal": 100, "MemAvailable": 5, "SwapTotal": 10, "SwapFree": 10}
    drives = [{"name": "Samsung SSD", "health": "ok", "temp": 30.0, "devices": ["/dev/sda"]},
              {"name": "Old HDD", "health": "warn", "temp": None, "devices": ["/dev/sdb"]},
              {"name": "NoData", "health": "unknown", "devices": ["/dev/sdc"]}]
    mons = M.build(info, mem, drives, (100, 3), tr, str, lambda h: "H:" + h)
    ids = [m["id"] for m in mons]
    assert ids == ["temp", "root", "bat", "drive0", "drive1", "drive2"]
    by = {m["id"]: m for m in mons}
    assert by["temp"]["level"] == "bad" and "ram" not in by
    assert by["root"]["level"] == "bad" and by["bat"]["level"] == "bad"
    assert by["drive0"]["text"] == "✓" and by["drive1"]["level"] == "warn" and by["drive2"]["unknown"] is True
    assert by["drive0"]["cat"].startswith("hm_c_drv") and by["drive0"]["title"] == "Samsung SSD" and by["drive0"]["state"] == "H:ok"
    assert [f[0] for f in by["drive0"]["facts"]] == ["hm_k_temp"] and by["temp"]["cat"] == "hm_c_temp"
    assert M.color("temp", "bad") == M.LEVEL_RGB["bad"] and M.color("temp", "ok") == M.HUES["temp"]


def test_build_handles_missing_data():
    assert M.build({}, {}, [], None, tr, str, str) == []
