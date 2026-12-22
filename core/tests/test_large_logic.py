import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import large_logic as L  # noqa: E402


def mk(p, size, age_days=0):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.truncate(size)
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))


def test_classify():
    now = time.time()
    assert L.classify("a.ISO", now) == ("iso",)
    assert L.classify("disk.vdi", now) == ("vm",)
    assert L.classify("x.tar.gz", now) == ("archive",)
    assert L.classify("a.deb", now - 300 * 86400) == ("package", "old")
    assert L.classify("a.txt", now) == ()
    assert L.ext_of("x.tar.xz") == ".xz"


def test_scan_sorted_threshold_symlink(tmp_path):
    mk(str(tmp_path / "a/big.iso"), 5 * L.MB)
    mk(str(tmp_path / "b/mid.zip"), 2 * L.MB, 400)
    mk(str(tmp_path / "small.bin"), 1000)
    os.symlink(str(tmp_path / "a/big.iso"), str(tmp_path / "link.iso"))
    r = L.scan(str(tmp_path), L.MB)
    assert [f.name for f in r] == ["big.iso", "mid.zip"]
    s = L.summarize(r)
    assert s["all"] == (2, 7 * L.MB) and s["iso"][0] == 1 and s["old"][0] == 1
    assert [f.name for f in L.filter_items(r, "archive")] == ["mid.zip"]
    assert L.extensions(r) == [".iso", ".zip"]
    assert L.scan(str(tmp_path), L.MB, limit=1)[0].name == "big.iso"


def test_safe_target(tmp_path):
    p = str(tmp_path / "f.iso")
    mk(p, 10)
    assert L.is_safe_target(p) is None
    assert L.is_safe_target(str(tmp_path / "no")) == "missing"
    assert L.is_safe_target("/usr/bin/env") in ("system", "link")
    os.symlink(p, str(tmp_path / "l"))
    assert L.is_safe_target(str(tmp_path / "l")) == "link"


def test_move_same_fs_and_unique(tmp_path):
    src = str(tmp_path / "a/f.iso")
    mk(src, 100)
    dst = tmp_path / "d"
    dst.mkdir()
    mk(str(dst / "f.iso"), 5)
    new = L.move_file(src, str(dst))
    assert new.endswith("f (1).iso") and os.path.getsize(new) == 100 and not os.path.exists(src)
    assert os.path.getsize(str(dst / "f.iso")) == 5          # чужой файл не тронут


def test_move_errors(tmp_path):
    src = str(tmp_path / "f.iso")
    mk(src, 10)
    with pytest.raises(ValueError):
        L.move_file(src, str(tmp_path))                          # та же папка
    with pytest.raises(ValueError):
        L.move_file(src, str(tmp_path / "nodir"))
    with pytest.raises(ValueError):
        L.move_file("/usr/bin/env", str(tmp_path))
