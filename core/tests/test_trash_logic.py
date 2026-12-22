import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import trash_logic as T  # noqa: E402


def mk(tmp, name, orig, content=b"hello", date="2026-12-01T10:20:30"):
    (tmp / "files").mkdir(parents=True, exist_ok=True)
    (tmp / "info").mkdir(parents=True, exist_ok=True)
    (tmp / "files" / name).write_bytes(content)
    (tmp / "info" / (name + ".trashinfo")).write_text(f"[Trash Info]\nPath={orig}\nDeletionDate={date}\n")


def test_list_parse_and_sort(tmp_path):
    mk(tmp_path, "a.txt", "/home/u/My%20Docs/a.txt", date="2026-12-01T10:00:00")
    mk(tmp_path, "b.txt", "/home/u/b.txt", b"xx", date="2026-12-05T10:00:00")
    its = T.list_items(str(tmp_path))
    assert [i.name for i in its] == ["b.txt", "a.txt"]
    assert its[1].orig == "/home/u/My Docs/a.txt" and its[0].size == 2 and its[0].deleted.day == 5
    assert [i.name for i in T.filter_items(its, "docs")] == ["a.txt"]


def test_restore_and_no_overwrite(tmp_path):
    dest = tmp_path / "home" / "d"
    mk(tmp_path / "tr", "f.txt", str(dest / "f.txt"))
    it = T.list_items(str(tmp_path / "tr"))[0]
    got = T.restore(it)
    assert got == str(dest / "f.txt") and (dest / "f.txt").read_bytes() == b"hello"
    assert not (tmp_path / "tr" / "info" / "f.txt.trashinfo").exists()
    mk(tmp_path / "tr", "f.txt", str(dest / "f.txt"), b"new")
    it = T.list_items(str(tmp_path / "tr"))[0]
    assert T.restore(it) == str(dest / "f (1).txt") and (dest / "f.txt").read_bytes() == b"hello"


def test_refuse_system_and_purge_limits(tmp_path):
    mk(tmp_path, "p", "/etc/passwd")
    it = T.list_items(str(tmp_path))[0]
    with pytest.raises(ValueError):
        T.restore(it)
    T.purge(it)
    assert not (tmp_path / "files" / "p").exists() and not (tmp_path / "info" / "p.trashinfo").exists()
    outside = tmp_path / "x"
    outside.write_text("keep")
    fake = T.Item("x", str(outside), "", "/x", None, False, 1, str(tmp_path))
    with pytest.raises(ValueError):
        T.purge(fake)
    assert outside.exists()


def test_external_trash_relative_path(tmp_path):
    top = tmp_path / "disk"
    tr = top / ".Trash-1000"
    mk(tr, "n.txt", "docs/n.txt")
    dirs = T.trash_dirs([str(top)], 1000, str(tmp_path / "none"))
    assert (str(tr), str(top)) in dirs
    it = T.list_items(str(tr), str(top))[0]
    assert it.orig == str(top / "docs" / "n.txt")
