"""Образы дисков: все проверки на временных файлах (реальные устройства не трогаются никогда)."""
import hashlib
import os
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import diskimage as di  # noqa: E402

MB = 1024 * 1024


def run(sc, env_path=None):
    env = dict(os.environ)
    if env_path:
        env["PATH"] = env_path + os.pathsep + env["PATH"]
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, env=env, timeout=120)
    lines = r.stdout.splitlines()
    rc = next((int(ln[3:]) for ln in lines if ln.startswith("RC=")), None)
    return rc, lines


def make(path, size, seed=7):
    data = (bytes(range(256)) * (size // 256 + 1))[:size]
    data = bytes((b + seed) & 255 for b in data)
    with open(path, "wb") as fh:
        fh.write(data)
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("compress", [False, True])
def test_backup_and_restore_roundtrip(tmp_path, compress):
    src = tmp_path / "src.bin"
    sha = make(src, 9 * MB + 123)
    out = tmp_path / ("a.img.gz" if compress else "a.img")
    rc, lines = run(di.script("backup", str(src), out=str(out), compress=compress, allow_file=True))
    assert rc == 0, lines
    meta = di.read_meta(str(out))
    assert meta["sha256"] == sha and meta["size"] == 9 * MB + 123 and meta["compressed"] is compress
    assert not os.path.exists(str(out) + ".part")
    dst = tmp_path / "dst.bin"
    dst.write_bytes(b"\xff" * (12 * MB))
    rc, lines = run(di.script("restore", str(out), dst=str(dst), allow_file=True))
    assert rc == 0 and "VERIFY_OK" in lines, lines
    assert hashlib.sha256(dst.read_bytes()[:9 * MB + 123]).hexdigest() == sha
    assert dst.read_bytes()[9 * MB + 123:] == b"\xff" * (12 * MB - 9 * MB - 123)      # хвост цели не тронут


def test_backup_never_overwrites_and_cleans(tmp_path):
    src = tmp_path / "s"
    make(src, MB)
    out = tmp_path / "o.img"
    out.write_bytes(b"old")
    rc, _ = run(di.script("backup", str(src), out=str(out), allow_file=True))
    assert rc == 2 and out.read_bytes() == b"old"
    assert not os.path.exists(str(out) + ".part")


def test_corrupt_image_refused_before_any_write(tmp_path):
    src = tmp_path / "s"
    make(src, 3 * MB)
    out = tmp_path / "c.img"
    assert run(di.script("backup", str(src), out=str(out), allow_file=True))[0] == 0
    raw = bytearray(out.read_bytes())
    raw[MB] ^= 0xFF
    out.write_bytes(bytes(raw))
    dst = tmp_path / "d"
    dst.write_bytes(b"\xaa" * (4 * MB))
    rc, lines = run(di.script("restore", str(out), dst=str(dst), allow_file=True))
    assert rc == 6 and dst.read_bytes() == b"\xaa" * (4 * MB), lines


def test_destination_too_small(tmp_path):
    src = tmp_path / "s"
    make(src, 3 * MB)
    out = tmp_path / "c.img"
    run(di.script("backup", str(src), out=str(out), allow_file=True))
    dst = tmp_path / "d"
    dst.write_bytes(b"\xaa" * MB)
    rc, _ = run(di.script("restore", str(out), dst=str(dst), allow_file=True))
    assert rc == 4 and dst.read_bytes() == b"\xaa" * MB
    rc, _ = run(di.script("clone", str(src), dst=str(dst), allow_file=True))
    assert rc == 4 and dst.read_bytes() == b"\xaa" * MB


def test_clone_roundtrip_and_same_device(tmp_path):
    src = tmp_path / "s"
    sha = make(src, 5 * MB)
    dst = tmp_path / "d"
    dst.write_bytes(b"\x00" * (6 * MB))
    rc, lines = run(di.script("clone", str(src), dst=str(dst), allow_file=True))
    assert rc == 0 and "VERIFY_OK" in lines
    assert hashlib.sha256(dst.read_bytes()[:5 * MB]).hexdigest() == sha
    rc, _ = run(di.script("clone", str(src), dst=str(src), allow_file=True))
    assert rc == 2


def _fake_lsblk(tmp_path, mounted):
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    f = b / "lsblk"
    f.write_text("#!/bin/sh\n" + ("echo /\n" if mounted else "true\n"))
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return str(b)


def test_mounted_target_refused(tmp_path):
    """Цель «подключена» (поддельный lsblk): запись запрещена, данные нетронуты - для restore и clone."""
    src = tmp_path / "s"
    make(src, MB)
    out = tmp_path / "o.img"
    run(di.script("backup", str(src), out=str(out), allow_file=True))
    dst = tmp_path / "d"
    dst.write_bytes(b"\xaa" * (2 * MB))
    bad = _fake_lsblk(tmp_path, True)
    for sc in (di.script("restore", str(out), dst=str(dst), allow_file=True, test_block=True),
               di.script("clone", str(src), dst=str(dst), allow_file=True, test_block=True)):
        rc, lines = run(sc, bad)
        assert rc == 3 and dst.read_bytes() == b"\xaa" * (2 * MB), lines
    good = _fake_lsblk(tmp_path, False)
    rc, _ = run(di.script("clone", str(src), dst=str(dst), allow_file=True, test_block=True), good)
    assert rc == 0


def test_regular_file_target_refused_without_test_flag(tmp_path):
    src = tmp_path / "s"
    make(src, MB)
    dst = tmp_path / "d"
    dst.write_bytes(b"\xaa" * (2 * MB))
    # без allow_file скрипт не принимает пути вне /dev
    with pytest.raises(ValueError):
        di.script("clone", str(src), dst=str(dst))
    with pytest.raises(ValueError):
        di.script("clone", "/dev/sda", dst="/dev/../etc/passwd")
    with pytest.raises(ValueError):
        di.script("backup", "/dev/sda", out="relative.img")
    with pytest.raises(ValueError):
        di.script("clone", "/dev/sda", dst="/dev/sdb", test_block=True)


def test_helpers():
    assert di.parse_line("PROGRESS 42") == ("progress", "42") and di.parse_line("RC=3") == ("rc", "3")
    assert di.parse_line("VERIFY_OK")[0] == "ok" and di.parse_line("привет")[0] == "text"
    assert [di.result_key(x) for x in (0, 3, 7, 99)] == ["ok", "busy", "verify", "fail"]
    assert di.default_name("Samsung SSD 870", 931 << 30, "2026-12-17", True) == "Samsung_SSD_870_931GB_2026-12-17.img.gz"
    assert di.plan_restore(10, 5, False) == "small" and di.plan_restore(10, 50, True) == "busy"
    assert di.plan_restore(10, 50, False) is None and di.plan_restore(0, 50, False, True) == "same"
