"""Права на найденные файлы: проверка владельца и безопасный скрипт chown."""
import os

import pytest

from core import recfiles as rf


def test_foreign_owned(tmp_path):
    d = tmp_path / "recup_dir.1"
    d.mkdir()
    (d / "f1.jpg").write_bytes(b"x")
    assert rf.foreign_owned(str(tmp_path), os.getuid()) is False
    assert rf.foreign_owned(str(tmp_path), os.getuid() + 1) is True       # «чужой» владелец
    assert rf.foreign_owned(str(tmp_path / "нет"), os.getuid()) is False


def test_chown_script_scope():
    s = rf.chown_script("/home/u/Recovered_Files", "u")
    assert "recup_dir.*" in s and "-h" in s and "find -P" in s
    for bad in ("/", "/home", "home/x", "/a/../etc", "/x\ny"):
        with pytest.raises(ValueError):
            rf.chown_script(bad, "u")
    with pytest.raises(ValueError):
        rf.chown_script("/home/u/R", "u; rm -rf /")


def test_photorec_script_chowns_on_any_exit():
    from core import recover_logic as rl
    part = rl.Part("/dev/sdb1", "sdb1", 10, "", "", "/dev/sdb1", "", False, "part")
    s = rl.photorec_script(part, "/home/u/R", ["photo"], False, "u")
    assert "trap 'chown -R u:u" in s and "TERM INT HUP" in s
