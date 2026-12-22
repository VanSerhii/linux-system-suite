import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import actionlog as A  # noqa: E402


def test_add_read_filter_clear(tmp_path):
    p = str(tmp_path / "s" / "a.jsonl")
    assert A.read(path=p) == []
    A.add("job", "Очистка", "ok", "готово", p, now=100)
    A.add("job", "Удаление ядра", "fail", "ошибка", p, now=200)
    A.add("backup", "Копия", "cancel", "", p, now=300)
    r = A.read(path=p)
    assert [x["title"] for x in r] == ["Копия", "Удаление ядра", "Очистка"]          # новые первыми
    assert [x["status"] for x in A.read(only_problems=True, path=p)] == ["cancel", "fail"]
    assert len(A.read(limit=2, path=p)) == 2
    assert A.add("x", "y", "странный", path=p) and A.read(path=p)[0]["status"] == "info"
    assert A.clear(p) and A.read(path=p) == [] and A.clear(p)


def test_corrupt_lines_skipped_and_rotation(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_text('мусор\n{"t": 1, "title": "ok", "status": "ok"}\n[1]\n', encoding="utf-8")
    assert [r["title"] for r in A.read(path=str(p))] == ["ok"]
    for i in range(A.LIMIT + 5):
        A.add("job", f"e{i}", "ok", path=str(p))
    n = len(p.read_text(encoding="utf-8").splitlines())
    assert n <= A.KEEP + 10
    assert A.read(limit=1, path=str(p))[0]["title"] == f"e{A.LIMIT + 4}"
