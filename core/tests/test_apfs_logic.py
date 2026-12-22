import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import analyze_logic as A  # noqa: E402
from core import apfs_logic as P  # noqa: E402
from collections import namedtuple  # noqa: E402

U = namedtuple("U", "total used free")


def test_mountdir_and_validation():
    assert P.mountdir("/dev/sdb2", "serhii") == "/run/media/serhii/apfs-sdb2"
    for bad in ("sdb2", "/dev/../etc/x", "/dev/sdb2; rm -rf /"):
        with pytest.raises(ValueError):
            P.mountdir(bad, "u")
    with pytest.raises(ValueError):
        P.mountdir("/dev/sdb2", "a b")


def test_scripts_are_read_only_and_quoted():
    t = P.mountdir("/dev/sdb2", "u")
    s = P.mount_script("/dev/sdb2", t)
    assert "apfs-fuse -v $i -o uid=$(id -u u),gid=$(id -g u),allow_other /dev/sdb2 " in s and "-f all" not in s and "-o rw" not in s
    assert "exit 1" in s and "mount -o" not in s
    with pytest.raises(ValueError):
        P.mount_script("/dev/sdb2", "/etc")
    with pytest.raises(ValueError):
        P.mount_script("/dev/sdb2 ; id", t)
    assert P.unmount_script(t).startswith("sync; for m in")
    with pytest.raises(ValueError):
        P.unmount_script("/home/u")


def test_mounted_at_and_hints():
    txt = "fsapfsmount /run/media/u/apfs-sdb2 fuse.fsapfsmount ro,nosuid 0 0\n/dev/sda1 /boot ext4 rw 0 0\n"
    assert P.mounted_at(txt, "/run/media/u/apfs-sdb2")
    assert not P.mounted_at(txt, "/boot")
    assert P.mounted_at("fsapfsmount /run/media/u/apfs-sdb2/vol2 fuse.fsapfsmount ro 0 0\n", "/run/media/u/apfs-sdb2")
    assert P.hint_for_error("volume is encrypted") == "encrypted"
    assert P.hint_for_error("Не установлена программа apfs-fuse") == "missing"
    assert P.hint_for_error("random") is None


def test_apfs_fuse_with_plain_fuse_type_is_recognized():
    mounts = "apfs-fuse /run/media/u/apfs-sdb2/vol0 fuse rw,nosuid,user_id=0 0 0\n"
    ds = A.list_disks(mounts, None, lambda p: U(0, 0, 0), {})
    assert len(ds) == 1 and ds[0].macos and ds[0].readonly


def test_apfs_view_shows_in_analyzer_with_partition_info():
    info = {"/dev/sdb2": {"label": "", "model": "SAMSUNG HM160HI", "media": "HDD", "dev": "sdb2", "disk_size": 160 * 10**9}}
    mounts = "fsapfsmount /run/media/u/apfs-sdb2 fuse.fsapfsmount ro 0 0\n"
    ds = A.list_disks(mounts, None, lambda p: U(0, 0, 0), info)
    assert len(ds) == 1 and ds[0].macos and ds[0].readonly and ds[0].dev == "sdb2" and ds[0].model == "SAMSUNG HM160HI"


def test_volume_root_folder_is_shown(tmp_path):
    (tmp_path / "root").mkdir()
    mounts = f"apfs-fuse {tmp_path}/apfs-sdb2/vol0 fuse rw 0 0\n"
    (tmp_path / "apfs-sdb2" / "vol0" / "root").mkdir(parents=True)
    ds = A.list_disks(mounts, None, lambda p: U(100, 10, 90), {})
    assert ds and ds[0].target.endswith("/vol0/root")
