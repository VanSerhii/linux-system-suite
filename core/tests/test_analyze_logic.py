import os
import sys
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import analyze_logic as A  # noqa: E402

U = namedtuple("U", "total used free")

MOUNTS = """sysfs /sys sysfs rw 0 0
/dev/nvme0n1p2 / ext4 rw 0 0
/dev/nvme0n1p2 /var/snap/x ext4 rw 0 0
/dev/nvme0n1p1 /boot/efi vfat rw 0 0
/dev/sdb1 /run/media/u/My\\040Disk fuseblk rw 0 0
/dev/loop3 /snap/core squashfs ro 0 0
tmpfs /run tmpfs rw 0 0
/dev/sda3 /home ext4 rw 0 0
/dev/sda3 /mnt/bind ext4 rw 0 0
"""


def test_list_disks_dedupe_and_filter():
    ds = A.list_disks(MOUNTS, {"/dev/sdb1": "Toshiba"}, lambda p: U(1000, 250, 750))
    assert [d.target for d in ds] == ["/", "/home", "/run/media/u/My Disk"]
    assert ds[0].system and not ds[1].system
    assert ds[2].label == "Toshiba" and ds[0].percent == 25.0


def test_list_disks_skips_unreadable_and_empty():
    def usage(p):
        if p == "/home":
            raise OSError
        return U(0 if p == "/" else 10, 0, 0)
    assert [d.target for d in A.list_disks(MOUNTS, None, usage)] == ["/run/media/u/My Disk"]


def test_parse_labels():
    assert A.parse_labels("/dev/sdb1 My\\x20Disk\n/dev/sdb2 \n") == {"/dev/sdb1": "My Disk"}


def test_crumbs_and_parent():
    assert A.crumbs("/mnt/d/a/b", "/mnt/d") == [("/mnt/d", "/mnt/d"), ("a", "/mnt/d/a"), ("b", "/mnt/d/a/b")]
    assert A.crumbs("/mnt/d", "/mnt/d") == [("/mnt/d", "/mnt/d")]
    assert A.parent_within("/mnt/d/a/b", "/mnt/d") == "/mnt/d/a"
    assert A.parent_within("/mnt/d", "/mnt/d") is None
    assert A.parent_within("/", "/") is None


def test_tree_size_matches_between_methods(tmp_path):
    (tmp_path / "a/b").mkdir(parents=True)
    (tmp_path / "a/f1").write_bytes(b"x" * 100000)
    (tmp_path / "a/b/f2").write_bytes(b"y" * 200000)
    os.symlink(str(tmp_path / "a/f1"), str(tmp_path / "lnk"))
    s_py = A.tree_size(str(tmp_path / "a"), use_du=False)
    s_du = A.tree_size(str(tmp_path / "a"), use_du=True)
    assert s_py >= 300000 and abs(s_py - s_du) <= 16384
    assert A.tree_size(str(tmp_path / "nope")) == 0


def test_list_entries(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f").write_text("x")
    os.symlink(str(tmp_path / "d"), str(tmp_path / "l"))
    es = {e.name: e for e in A.list_entries(str(tmp_path))}
    assert es["d"].is_dir and not es["f"].is_dir and es["l"].link and not es["l"].is_dir


def test_delete_refusal(tmp_path):
    home = tmp_path / "home"
    (home / "docs").mkdir(parents=True)
    (home / "docs/f").write_text("x")
    assert A.delete_refusal(str(home / "docs/f"), str(home)) is None
    assert A.delete_refusal(str(home), str(home)) == "home"
    assert A.delete_refusal(str(tmp_path), str(home)) == "home"      # предок домашней папки
    assert A.delete_refusal("/usr/lib", str(home)) == "system"
    assert A.delete_refusal("/", str(home)) == "system"
    assert A.delete_refusal(str(home / "nope"), str(home)) == "missing"
    os.symlink(str(home / "docs"), str(home / "l"))
    assert A.delete_refusal(str(home / "l"), str(home)) == "link"


LSBLK = """{"blockdevices":[
 {"name":"sda","path":"/dev/sda","pkname":null,"type":"disk","model":"SSD 870 ","vendor":"Samsung","size":1000000000000,"tran":"sata","rota":false,"label":null},
 {"name":"sda2","path":"/dev/sda2","pkname":"sda","type":"part","model":null,"vendor":null,"size":500,"tran":null,"rota":false,"label":"Windows 11"},
 {"name":"sdb","path":"/dev/sdb","pkname":null,"type":"disk","model":"HM160HI","vendor":"SAMSUNG","size":160000000000,"tran":"usb","rota":true,"label":null},
 {"name":"sdb1","path":"/dev/sdb1","pkname":"sdb","type":"part","model":null,"vendor":null,"size":1,"tran":null,"rota":true,"label":"42E8AFE2E8AFD309"}]}"""


def test_parse_lsblk_and_noise_labels():
    info = A.parse_lsblk(LSBLK)
    assert info["/dev/sda2"]["model"] == "Samsung SSD 870" and info["/dev/sda2"]["media"] == "SSD"
    assert info["/dev/sdb1"]["media"] == "USB" and info["/dev/sdb1"]["disk_size"] == 160000000000
    assert A.parse_lsblk("not json") == {}
    assert A.is_noise_label("42E8AFE2E8AFD309") and not A.is_noise_label("Windows 11") and A.is_noise_label("")
    mounts = "/dev/sda2 /run/media/u/x ntfs3 rw 0 0\n/dev/sdb1 /run/media/u/y fuseblk rw 0 0\n"
    ds = {d.dev: d for d in A.list_disks(mounts, None, lambda p: U(1000, 1, 999), info)}
    assert ds["sda2"].label == "Windows 11" and ds["sda2"].model == "Samsung SSD 870"
    assert ds["sdb1"].label == "" and ds["sdb1"].media == "USB"


def test_locate():
    ds = A.list_disks("/dev/sdb1 /run/media/u/x ntfs3 rw 0 0\n/dev/sda2 / ext4 rw 0 0\n", None,
                      lambda p: U(1000, 1, 999), A.parse_lsblk(LSBLK))
    r = A.locate("/run/media/u/x/Torrent/a", ds, "/home/u")
    assert r["kind"] == "disk" and r["disk"].dev == "sdb1" and r["rest"] == "Torrent/a"
    assert A.locate("/run/media/u/x", ds, "/home/u")["rest"] == ""
    assert A.locate("/home/u/Docs", ds, "/home/u") == {"kind": "home", "disk": None, "rest": "Docs"}
    assert A.locate("/tmp/zzz", ds, "/home/u")["kind"] == "other"


def test_macos_and_readonly_disks():
    mounts = ("/dev/sdc2 /run/media/u/Mac fuse.apfs-fuse ro,nosuid 0 0\n"
              "apfs-fuse /run/media/u/Mac2 fuse.apfs-fuse ro 0 0\n"
              "/dev/sdd1 /run/media/u/H hfsplus rw 0 0\n")
    ds = {d.target: d for d in A.list_disks(mounts, None, lambda p: U(1000, 1, 999))}
    assert ds["/run/media/u/Mac"].macos and ds["/run/media/u/Mac"].readonly
    assert "/run/media/u/Mac2" in ds                        # источник не /dev/..., но это диск macOS
    assert ds["/run/media/u/H"].macos and not ds["/run/media/u/H"].readonly


def test_readonly_fs_refusal(tmp_path, monkeypatch):
    from core import fsinfo
    f = tmp_path / "home" / "f"
    f.parent.mkdir()
    f.write_text("x")
    assert A.delete_refusal(str(f), str(tmp_path / "home2")) is None
    monkeypatch.setattr(A, "is_readonly_fs", lambda p: True)
    assert A.delete_refusal(str(f), str(tmp_path / "home2")) == "rofs"
    assert fsinfo.is_readonly_fs(str(tmp_path / "no/such/file")) is False


def test_apfs_tree_size_uses_apparent_size(tmp_path, monkeypatch):
    d = tmp_path / "apfs-sdb2" / "vol0" / "root" / "x"
    d.mkdir(parents=True)
    seen = []

    class R:
        stdout = "1234\t/x\n"

    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **kw: (seen.append(cmd), R())[1])
    assert A.tree_size(str(d)) == 1234
    assert "--apparent-size" in seen[0]


def test_parse_unmounted():
    import json
    rows = [
        {"name": "sda3", "path": "/dev/sda3", "pkname": "sda", "type": "part", "size": 454 * 10**9, "fstype": "ntfs", "label": "Data", "mountpoints": [None]},
        {"name": "sda2", "path": "/dev/sda2", "pkname": "sda", "type": "part", "size": 299 * 10**9, "fstype": "ext4", "label": None, "mountpoints": ["/"]},
        {"name": "sda1", "path": "/dev/sda1", "pkname": "sda", "type": "part", "size": 200 * 2**20, "fstype": "vfat", "label": None, "mountpoints": [None]},
        {"name": "sda5", "path": "/dev/sda5", "pkname": "sda", "type": "part", "size": 4 * 2**30, "fstype": "swap", "label": None, "mountpoints": [None]},
        {"name": "sda", "path": "/dev/sda", "type": "disk", "size": 10**12, "model": "SSD", "tran": "sata", "rota": False},
        {"name": "loop0", "path": "/dev/loop0", "type": "loop", "size": 10**9, "fstype": "squashfs", "mountpoints": [None]},
        {"name": "sdc1", "path": "/dev/sdc1", "pkname": "sdc", "type": "part", "size": 249 * 10**9, "fstype": "apfs", "mountpoints": [None]},
    ]
    r = A.parse_unmounted(json.dumps({"blockdevices": rows}))
    assert [u.dev for u in r] == ["sda3", "sdc1"]
    assert r[0].label == "Data" and r[1].macos and not r[0].macos
    assert A.parse_unmounted("мусор") == []


def test_group_by_disk_three_physical_disks():
    import json
    rows = [
        {"name": "sda", "path": "/dev/sda", "type": "disk", "size": 10**12, "model": "SSDPR", "tran": "sata", "rota": False},
        {"name": "sda2", "path": "/dev/sda2", "pkname": "sda", "type": "part", "size": 299 * 10**9, "fstype": "ext4", "mountpoints": ["/"]},
        {"name": "sda3", "path": "/dev/sda3", "pkname": "sda", "type": "part", "size": 454 * 10**9, "fstype": "ntfs", "label": "Data", "mountpoints": [None]},
        {"name": "sdb", "path": "/dev/sdb", "type": "disk", "size": 485 * 2**20, "model": "Card Reader", "tran": "usb", "rota": True},
        {"name": "sdb1", "path": "/dev/sdb1", "pkname": "sdb", "type": "part", "size": 485 * 2**20, "fstype": "vfat", "mountpoints": ["/media/x"]},
        {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "size": 500 * 10**9, "model": "Samsung", "rota": False},
        {"name": "nvme0n1p3", "path": "/dev/nvme0n1p3", "pkname": "nvme0n1", "type": "part", "size": 215 * 10**9, "fstype": "ntfs", "mountpoints": [None]},
        {"name": "loop0", "path": "/dev/loop0", "type": "loop", "size": 3 * 10**9},
        {"name": "loop0p2", "path": "/dev/loop0p2", "pkname": "loop0", "type": "part", "size": 10**9, "fstype": "ext4", "mountpoints": [None]},
    ]
    text = json.dumps({"blockdevices": rows})
    mounts = "/dev/sda2 / ext4 rw 0 0\n/dev/sdb1 /media/x vfat rw 0 0\n"
    usage = lambda p: __import__("collections").namedtuple("U", "total used free")(100, 40, 60)  # noqa: E731
    disks = A.list_disks(mounts, None, usage=usage, info=A.parse_lsblk(text))
    unm = A.parse_unmounted(text)
    g = A.group_by_disk(disks, unm)
    assert [x.path for x in g] == ["/dev/sda", "/dev/nvme0n1", "/dev/sdb"]      # система первой; loop скрыт
    assert [i.dev for i in g[0].items] == ["sda2", "sda3"] and g[0].items[0].mounted and not g[0].items[1].mounted
    assert g[0].title == "SSDPR" and g[2].media == "USB"
    assert "/dev/loop0" in [x.path for x in A.group_by_disk(disks, unm, show_loop=True)]
