import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import backup as B  # noqa: E402


def _mk(tmp_path):
    src = tmp_path / "Docs"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("alpha")
    (src / "sub" / "b.bin").write_bytes(b"b" * 5000)
    (src / ".cache").mkdir()
    (src / ".cache" / "junk").write_text("x")
    os.symlink("a.txt", src / "link")
    return src


def test_first_backup_and_incremental_with_hardlinks(tmp_path):
    src = _mk(tmp_path)
    dest = tmp_path / "bk"
    s1 = B.run_backup([str(src)], str(dest), "docs", now=1_700_000_000)
    assert s1.files == 2 and s1.errors == [] and s1.new_bytes == 5005
    snap1 = s1.path
    assert (os.path.join(snap1, "Docs", "a.txt")) and not os.path.exists(os.path.join(snap1, "Docs", ".cache"))
    assert os.readlink(os.path.join(snap1, "Docs", "link")) == "a.txt"
    # меняем один файл, второй не трогаем
    time.sleep(0.01)
    (src / "a.txt").write_text("alpha-2")
    s2 = B.run_backup([str(src)], str(dest), "docs", now=1_700_000_100)
    assert s2.new_bytes == 7 and s2.linked == 1
    b1, b2 = os.path.join(snap1, "Docs", "sub", "b.bin"), os.path.join(s2.path, "Docs", "sub", "b.bin")
    assert os.stat(b1).st_ino == os.stat(b2).st_ino                    # неизменённый файл - жёсткая ссылка
    assert open(os.path.join(snap1, "Docs", "a.txt")).read() == "alpha"   # старая версия осталась прежней
    assert open(os.path.join(s2.path, "Docs", "a.txt")).read() == "alpha-2"
    snaps = B.list_snapshots(str(dest / "docs"))
    assert [x.name for x in snaps] == [os.path.basename(s2.path), os.path.basename(snap1)]
    assert snaps[0].meta["files"] == 2


def test_prune_keeps_last_and_delete_safety(tmp_path):
    src = _mk(tmp_path)
    dest = str(tmp_path / "bk")
    for i in range(4):
        B.run_backup([str(src)], dest, "d", keep=2, now=1_700_000_000 + i * 10)
    names = [s.name for s in B.list_snapshots(os.path.join(dest, "d"))]
    assert len(names) == 2
    assert B.prune(os.path.join(dest, "d"), 0) == [names[1]]              # keep<1 трактуется как 1: последняя версия цела
    assert len(B.list_snapshots(os.path.join(dest, "d"))) == 1
    with pytest.raises(ValueError):
        B.delete_snapshot(str(tmp_path))


def test_verify_detects_corruption(tmp_path):
    src = _mk(tmp_path)
    s = B.run_backup([str(src)], str(tmp_path / "bk"), "d", now=1_700_000_000)
    n, problems = B.verify(s.path)
    assert n == 2 and problems == []
    p = os.path.join(s.path, "Docs", "sub", "b.bin")
    os.chmod(p, 0o644)
    with open(p, "r+b") as fh:
        fh.write(b"X")                                                    # тот же размер, другое содержимое
    n, problems = B.verify(s.path)
    assert len(problems) == 1 and "повреждено" in problems[0]
    assert B.verify(s.path, deep=False)[1] == []                          # быстрая проверка размеры не отличает
    os.unlink(p)
    assert "b.bin" in B.verify(s.path, deep=False)[1][0]


def test_restore_never_overwrites_and_subpath(tmp_path):
    src = _mk(tmp_path)
    s = B.run_backup([str(src)], str(tmp_path / "bk"), "d", now=1_700_000_000)
    out = tmp_path / "out"
    st = B.restore(s.path, str(out), "Docs")
    assert st.files == 2 and (out / "a.txt").read_text() == "alpha" and os.path.islink(out / "link")
    (out / "a.txt").write_text("changed by user")
    B.restore(s.path, str(out), "Docs", stamp="S")
    assert (out / "a.txt").read_text() == "changed by user"               # существующий файл не тронут
    assert (out / "a (из копии S).txt").read_text() == "alpha"
    assert not (out / B.MANIFEST).exists()
    one = tmp_path / "one"
    B.restore(s.path, str(one), "Docs/sub/b.bin")
    assert (one / "b.bin").stat().st_size == 5000
    with pytest.raises(ValueError):
        B.restore(s.path, str(one), "../x")
    with pytest.raises(ValueError):
        B.restore(s.path, str(one), "Docs/нет")


def test_errors_cancel_and_guards(tmp_path):
    src = _mk(tmp_path)
    secret = src / "locked.txt"
    secret.write_text("x")
    os.chmod(secret, 0)
    dest = str(tmp_path / "bk")
    s = B.run_backup([str(src)], dest, "d", now=1_700_000_000)
    if os.getuid() != 0:                                                  # под root нечитаемых файлов не бывает
        assert len(s.errors) == 1 and "locked.txt" in s.errors[0]
    calls = []
    with pytest.raises(B.Cancelled):
        B.run_backup([str(src)], dest, "d", cancel=lambda: calls.append(1) or len(calls) > 3, now=1_700_000_500)
    assert all(not n.startswith(".partial") for n in os.listdir(os.path.join(dest, "d")))   # мусора не осталось
    assert len(B.list_snapshots(os.path.join(dest, "d"))) == 1
    with pytest.raises(ValueError):
        B.run_backup([str(src)], str(src / "inside"), "d")                # внутрь копируемой папки нельзя
    with pytest.raises(ValueError):
        B.run_backup([str(tmp_path / "нет")], dest, "d")
    with pytest.raises(ValueError):
        B.run_backup([], dest, "d")


def test_two_sources_same_name_and_tree(tmp_path):
    a, b = tmp_path / "x" / "Photos", tmp_path / "y" / "Photos"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "1.jpg").write_text("1")
    (b / "2.jpg").write_text("2")
    s = B.run_backup([str(a), str(b)], str(tmp_path / "bk"), "ph", now=1_700_000_000)
    assert sorted(n for n, _d, _s in B.tree(s.path)) == ["Photos", "Photos_2"]
    assert B.tree(s.path, "Photos_2") == [("2.jpg", False, 1)]
