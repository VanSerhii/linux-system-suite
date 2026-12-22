import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import dups_logic as D  # noqa: E402


def w(p, data, age=0):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    t = time.time() - age
    os.utime(p, (t, t))


def test_finds_true_duplicates_only(tmp_path):
    a = b"A" * 200000
    w(str(tmp_path / "x/a1.bin"), a, 300)
    w(str(tmp_path / "y/a2.bin"), a, 100)
    w(str(tmp_path / "z/a3.bin"), a, 10)
    w(str(tmp_path / "x/b.bin"), b"B" * 200000)                 # тот же размер, другое содержимое
    w(str(tmp_path / "x/c.bin"), a[:-1] + b"Z")                 # отличается только последним байтом
    w(str(tmp_path / "x/tiny1"), b"q", 1)
    w(str(tmp_path / "x/tiny2"), b"q", 1)
    gs = D.find_duplicates(str(tmp_path), min_size=1000)
    assert len(gs) == 1 and len(gs[0].files) == 3
    assert gs[0].wasted == 2 * 200000
    assert [f.name for f in gs[0].files] == ["a1.bin", "a2.bin", "a3.bin"]          # старые первыми


def test_hardlink_symlink_hidden_ignored(tmp_path):
    d = b"D" * 5000
    w(str(tmp_path / "f1"), d)
    os.link(str(tmp_path / "f1"), str(tmp_path / "f1_hard"))
    os.symlink(str(tmp_path / "f1"), str(tmp_path / "f1_sym"))
    w(str(tmp_path / ".hidden/f2"), d)
    assert D.find_duplicates(str(tmp_path), 1000) == []
    gs = D.find_duplicates(str(tmp_path), 1000, skip_hidden=False)
    assert len(gs) == 1 and len(gs[0].files) == 2


def test_suggest_and_selection_error(tmp_path):
    a = b"A" * 3000
    for n, age in (("o", 300), ("m", 100), ("n", 10)):
        w(str(tmp_path / n), a, age)
    g = D.find_duplicates(str(tmp_path), 1000)[0]
    assert [os.path.basename(p) for p in D.suggest_delete(g, "oldest")] == ["m", "n"]
    assert [os.path.basename(p) for p in D.suggest_delete(g, "newest")] == ["o", "m"]
    allp = {f.path for f in g.files}
    assert D.selection_error([g], allp) == "all"
    assert D.selection_error([g], set(list(allp)[:2])) is None
    assert D.selection_error([g], set()) is None


def test_survivor_and_still_same(tmp_path):
    a = b"A" * 3000
    w(str(tmp_path / "p"), a, 50)
    w(str(tmp_path / "q"), a, 40)
    g = D.find_duplicates(str(tmp_path), 1000)[0]
    p, q = g.files[0].path, g.files[1].path
    assert D.surviving_copy(g, {p})
    assert not D.surviving_copy(g, {p, q})
    w(q, b"changed!" * 400)                        # файл изменился после поиска
    assert not D.still_same(g.files[1])
    assert not D.surviving_copy(g, {p})
    assert D.refusal(str(tmp_path / "nope")) == "missing"
    assert D.refusal("/etc/hostname") in ("system", None) and D.refusal("/etc/hostname") == "system"


def test_stop_returns_empty(tmp_path):
    w(str(tmp_path / "a"), b"x" * 3000)
    w(str(tmp_path / "b"), b"x" * 3000)
    assert D.find_duplicates(str(tmp_path), 1000, stop=lambda: True) == []


def test_mounted_disks_under_run_are_scanned_but_system_run_is_not():
    assert not D._skipped("/run/media/serhii/D28A1A638A1A447F")
    assert not D._skipped("/media/user/disk")
    assert D._skipped("/run/user/1000") and D._skipped("/usr/lib") and D._skipped("/proc/1")
    assert D.refusal("/run/media/x/none") == "missing"            # не «system»: на внешнем диске удалять можно


def test_type_filter(tmp_path):
    d = b"P" * 4000
    for n in ("a/x.png", "b/y.png", "a/t.txt", "b/u.txt"):
        w(str(tmp_path / n), d if n.endswith("png") else b"T" * 4000)
    gs = D.find_duplicates(str(tmp_path), 1000, exts=D.TYPES["photo"])
    assert len(gs) == 1 and gs[0].files[0].name.endswith(".png")
    assert len(D.find_duplicates(str(tmp_path), 1000)) == 2
