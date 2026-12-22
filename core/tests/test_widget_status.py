import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import disk_health as DH  # noqa: E402
from core import widget_status as W  # noqa: E402

GROUPS = [
    {"name": "Samsung SSD 870", "kind": "ssd", "size": 10**12, "health": "ok", "why": [], "temp": 36.0, "hours": 5000,
     "devices": ["/dev/sda7"], "volumes": [{"dev": "/dev/sda7", "mount": "/", "fs": "ext4", "total": 10**11, "used": 38 * 10**9,
                                           "free": 62 * 10**9, "pct": 38, "label": "Ubuntu"}]},
    {"name": "TOSHIBA", "kind": "hdd", "size": 5 * 10**11, "health": "warn", "why": ["smart_past"], "temp": None, "hours": None,
     "devices": ["/dev/sdb1"], "volumes": [{"dev": "/dev/sdb1", "mount": "/media/d", "fs": "ntfs", "total": 5 * 10**11,
                                           "used": 45 * 10**10, "free": 5 * 10**10, "pct": 90, "label": ""}]},
]
MEM = {"MemTotal": 8 * 2**30, "MemAvailable": 6 * 2**30}


def cfg(**kw):
    c = W.default_config()
    c.update(lang="ru", **kw)
    return c


def test_build_sections_and_levels():
    r = W.build(cfg(panel="cpuram"), drives_groups=GROUPS, cpu=6, mem=MEM, uptime=3 * 3600 + 120, temp=48.0,
                bats=[{"pct": 87, "status": "Charging"}], backup={"state": "ok", "t": 1_700_000_000, "jobs": 1})
    d = r["sections"]["disks"]
    assert d[0]["health_text"] == "Здоров" and d[1]["health_text"] == "Есть замечания"
    assert d[1]["why"] == ["раньше были сбои или плохие секторы"]
    assert d[1]["volumes"][0]["level"] == "warn" and d[0]["volumes"][0]["used"] == "занято 38%"
    s = r["sections"]["system"]
    assert s["cpu"] == 6 and s["ram"] == 25 and s["temp"] == 48.0 and s["battery"] == {"pct": 87, "charging": True}
    assert s["uptime"] == "3 ч 2 мин"
    assert r["sections"]["backup"]["text"].startswith("Последняя копия: ")
    assert r["panel"] == {"text": "ЦП 6%  ОЗУ 25%", "level": "warn"}          # худшее из состояний - предупреждение


def test_disk_failure_and_full_disk_raise_panel_level():
    g = [dict(GROUPS[0], health="bad", why=["smart_failing"])]
    assert W.build(cfg(), drives_groups=g)["panel"]["level"] == "bad"
    full = [dict(GROUPS[0], volumes=[dict(GROUPS[0]["volumes"][0], pct=97)])]
    assert W.build(cfg(), drives_groups=full)["panel"]["level"] == "bad"
    assert W.build(cfg(), drives_groups=[dict(GROUPS[0], health="unknown")])["panel"]["level"] == "ok"   # «нет данных» - не тревога


def test_items_can_be_hidden_and_panel_modes():
    show = {k: False for k in W.ITEMS}
    r = W.build(cfg(show=show, panel="disk"), drives_groups=GROUPS, cpu=5, mem=MEM)
    assert "disks" not in r["sections"] and r["sections"]["system"] == {} and "backup" not in r["sections"]
    r = W.build(cfg(panel="disk"), drives_groups=GROUPS)
    assert r["panel"]["text"] == "Диск 38%"
    assert W.build(cfg(panel="none"), drives_groups=GROUPS)["panel"]["text"] == ""


def test_backup_summary(tmp_path):
    p = str(tmp_path / "jobs.json")
    assert W.backup_summary(p) == {"state": "none"}
    json.dump([{"id": "a", "name": "x", "sources": [], "dest": "", "keep": 1, "excludes": [], "schedule": {}}], open(p, "w"))
    assert W.backup_summary(p)["state"] == "never"
    json.dump([{"id": "a", "name": "x", "last_run": {"t": 100, "errors": 0}}, {"id": "b", "name": "y", "last_run": {"t": 200, "errors": 2}}],
              open(p, "w"))
    b = W.backup_summary(p)
    assert b["state"] == "warn" and b["t"] == 200 and b["jobs"] == 2


def test_config_roundtrip_and_garbage(tmp_path):
    p = str(tmp_path / "w" / "widget.json")
    assert W.load_config(p) == W.default_config()
    c = cfg(interval=45, panel="cpu", cli="/usr/lib/x/widget_status.py")
    c["show"]["temp"] = False
    assert W.save_config(c, p)
    got = W.load_config(p)
    assert got["interval"] == 45 and got["panel"] == "cpu" and got["show"]["temp"] is False and got["show"]["disks"] is True
    open(p, "w").write('{"interval": "x", "panel": "evil", "show": 5}')
    assert W.load_config(p) == dict(W.default_config())
    open(p, "w").write("не json")
    assert W.load_config(p) == W.default_config()
    json.dump({"interval": 1}, open(p, "w"))
    assert W.load_config(p)["interval"] == 10                                    # не чаще раза в 10 секунд


def test_all_languages_have_same_widget_strings():
    keys = set(W.T["ru"])
    for lang, t in W.T.items():
        assert set(t) == keys, (lang, keys ^ set(t))
    assert len(W.T) == 10
    for t in W.T.values():
        assert "{free}" in t["free"] and "{when}" in t["b_ok"] and "{pct}" in t["used"] and "{h}" in t["hours"]


def test_cli_prints_valid_json_even_without_udisks(tmp_path):
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path), XDG_CACHE_HOME=str(tmp_path))
    out = subprocess.run([sys.executable, "-I", W.__file__, "status"], capture_output=True, text=True, env=env, timeout=30)
    data = json.loads(out.stdout)
    assert data["ok"] is True and "panel" in data and "sections" in data and DH is not None
