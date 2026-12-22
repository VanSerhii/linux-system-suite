"""Очередь операций для виджета: файл состояния и раздел «Операции» в ответе виджета."""
import json
import time

from core import opsstate as O
from core import widget_status as W


def test_write_read_and_stale(tmp_path):
    p = str(tmp_path / "ops.json")
    items = [{"title": "Копия", "state": "running", "pct": 36, "left": 202, "eta": 360, "speed": 1000},
             {"title": "Образ", "state": "queued", "pct": -1}]
    assert O.write(items, 1, 2, p, now=1000.0)
    d = O.read(p, now=1005.0)
    assert d["index"] == 1 and d["total"] == 2 and d["items"][1]["state"] == "queued"
    assert O.overall_pct(d) == 36
    assert O.read(p, now=1000.0 + O.MAX_AGE + 1) is None          # окно давно молчит: операций нет
    O.write([], 0, 0, p)
    assert O.read(p) is None
    (tmp_path / "bad.json").write_text("{not json")
    assert O.read(str(tmp_path / "bad.json")) is None


def test_values_are_clamped(tmp_path):
    p = str(tmp_path / "o.json")
    O.write([{"title": "x" * 500, "state": "weird", "pct": 999, "left": -5, "eta": 3, "speed": -1}], 1, 1, p)
    i = json.loads(open(p).read())["items"][0]
    assert len(i["title"]) == 120 and i["state"] == "queued" and i["pct"] == 100 and i["speed"] == 0


def test_widget_gets_ops_section_in_every_language():
    ops = {"ts": time.time(), "index": 2, "total": 3,
           "items": [{"title": "Копия", "state": "running", "pct": 36, "left": 202, "eta": 360, "speed": 0},
                     {"title": "Образ", "state": "queued", "pct": -1, "left": -1, "eta": -1, "speed": 0}]}
    for lang in W.T:
        cfg = dict(W.default_config(), lang=lang, panel="none")
        out = W.build(cfg, ops=ops)
        sec = out["sections"]["ops"]
        assert sec["count"] and len(sec["items"]) == 2 and "36%" in sec["items"][0]["text"] and "202" in sec["items"][0]["text"]
        assert sec["items"][1]["text"] and "36%" in out["panel"]["text"]
    assert "ops" not in W.build(W.default_config(), ops=None)["sections"]


def test_widget_backup_summary_counts_cloud_only_run(tmp_path):
    from core import backup_jobs as J
    p = str(tmp_path / "jobs.json")
    j = J.new_job("Облако", [str(tmp_path)], "")
    assert W.backup_summary(p)["state"] == "none"
    J.save([j], p)
    assert W.backup_summary(p)["state"] == "never"
    j["last_run"] = {"t": int(time.time()), "errors": 0}                # так записывает окно после копии только в облако
    J.save([j], p)
    s = W.backup_summary(p)
    assert s["state"] == "ok" and s["t"] > 0
