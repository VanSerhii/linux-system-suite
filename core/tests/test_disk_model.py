import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core.disk_model import parse_lsblk, human, read_disks, matches_filter, MIB

GPT = {"blockdevices": [
  {"name": "zram0", "path": "/dev/zram0", "type": "disk", "size": 0},
  {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "size": 100 * MIB * 10, "pttype": "gpt",
   "model": "Samsung SSD ", "rm": False, "ro": False, "children": [
     {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "type": "part", "size": 200 * MIB, "start": 2048,
      "fstype": "vfat", "mountpoints": ["/boot/efi"], "partflags": None},
     {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "type": "part", "size": 300 * MIB, "start": 2048 + 200 * 2048,
      "fstype": "ext4", "mountpoints": [None], "partflags": "0x4000000000000000", "fsused": "1000"},
     {"name": "nvme0n1p9", "path": "/dev/nvme0n1p9", "type": "part", "size": 100 * MIB, "start": 800 * 2048,
      "fstype": "swap", "mountpoints": ["[SWAP]"]}]},
  {"name": "loop3", "path": "/dev/loop3", "type": "loop", "size": 5 * MIB},
  {"name": "sr0", "path": "/dev/sr0", "type": "rom", "size": 1000}]}


def test_parse_skips_non_disks_and_converts_units():
    ds = parse_lsblk(json.dumps(GPT))
    assert [d.name for d in ds] == ["nvme0n1"]
    p1, p2, p9 = ds[0].parts
    assert p1.start_b == 2048 * 512 and p1.mountpoint == "/boot/efi" and p1.num == 1
    assert p2.hidden and p2.mounts == [] and p2.used_b == 1000
    assert p9.num == 9 and p9.protected and p1.protected and not p2.protected
    assert ds[0].model == "Samsung SSD"


def test_loop_option():
    assert [d.name for d in parse_lsblk(json.dumps(GPT), include_loop=True)] == ["nvme0n1", "loop3"]


def test_segments_gaps():
    d = parse_lsblk(json.dumps(GPT))[0]
    s = [(x.kind, x.start_b // MIB, x.size_b // MIB) for x in d.segments()]
    # 1..201 efi, 201..501 ext4, свободно 501..800, 800..900 swap, хвост 900..999 (минус копия GPT)
    assert s[0] == ("part", 1, 200) and s[1] == ("part", 201, 300)
    assert s[2] == ("free", 501, 299) and s[3][0] == "part"
    assert s[4][0] == "free" and s[4][1] == 900


def test_old_mountpoint_key():
    j = {"blockdevices": [{"name": "sda", "type": "disk", "size": 100 * MIB, "pttype": "dos", "children": [
        {"name": "sda1", "type": "part", "size": 50 * MIB, "start": 2048, "mountpoint": "/"}]}]}
    d = parse_lsblk(json.dumps(j))[0]
    assert d.parts[0].mounts == ["/"] and d.parts[0].protected and d.path == "/dev/sda"


def test_empty_disk_is_one_free_segment():
    j = {"blockdevices": [{"name": "sdb", "type": "disk", "size": 100 * MIB}]}
    s = parse_lsblk(json.dumps(j))[0].segments()
    assert len(s) == 1 and s[0].kind == "free"


def test_read_disks_fallback_on_old_lsblk():
    import subprocess
    calls = []

    def run(cmd, **kw):
        calls.append(cmd[-1])
        if "FSUSED" in cmd[-1]:
            raise subprocess.CalledProcessError(1, cmd)
        return json.dumps(GPT)
    assert read_disks(run=run)[0].name == "nvme0n1" and len(calls) == 3


def test_human():
    assert human(512) == "512 Б" and human(1536 * MIB) == "1.50 ГБ" and human(200 * MIB) == "200 МБ"


def test_os_filter():
    d = parse_lsblk(json.dumps(GPT))[0]            # vfat, ext4, swap
    assert matches_filter(d, 0) and matches_filter(d, 1)
    assert not matches_filter(d, 2) and not matches_filter(d, 3)
    j = {"blockdevices": [{"name": "sdb", "type": "disk", "size": 100 * MIB, "children": [
        {"name": "sdb1", "type": "part", "size": 50 * MIB, "start": 2048, "fstype": "ntfs", "label": "Windows 11"},
        {"name": "sdb2", "type": "part", "size": 40 * MIB, "start": 200000, "fstype": "apfs"}]}]}
    d2 = parse_lsblk(json.dumps(j))[0]
    assert matches_filter(d2, 2) and matches_filter(d2, 3) and not matches_filter(d2, 1)


def test_snap_loops_hidden_but_stand_loops_shown():
    j = {"blockdevices": [
        {"name": "loop0", "type": "loop", "size": 4096, "ro": True, "fstype": "squashfs"},
        {"name": "loop1", "type": "loop", "size": 66 * MIB, "ro": False, "fstype": "squashfs"},
        {"name": "loop9", "type": "loop", "size": 2048 * MIB, "ro": False, "pttype": "gpt", "children": [
            {"name": "loop9p1", "type": "part", "size": 100 * MIB, "start": 2048, "fstype": "ext4"}]}]}
    assert [d.name for d in parse_lsblk(json.dumps(j), include_loop=True)] == ["loop9"]


def test_usb_stick_without_table_is_shown_as_whole_volume():
    import json
    from core.disk_model import parse_lsblk
    data = {"blockdevices": [
        {"name": "sdb", "path": "/dev/sdb", "type": "disk", "size": 8 * 1024 ** 3, "fstype": "vfat", "label": "STICK",
         "mountpoints": ["/media/u/STICK"], "pttype": None, "rm": True, "ro": False, "tran": "usb", "model": "Flash"},
        {"name": "sdc", "path": "/dev/sdc", "type": "disk", "size": 16 * 1024 ** 3, "pttype": "dos", "rm": True, "tran": "usb",
         "model": "Stick2", "children": [{"name": "sdc1", "path": "/dev/sdc1", "type": "part", "size": 16 * 1024 ** 3 - 1048576,
                                         "start": 2048, "fstype": "exfat"}]}]}
    d1, d2 = parse_lsblk(json.dumps(data))
    assert d1.usb and d1.removable and len(d1.parts) == 1
    p = d1.parts[0]
    assert p.whole and p.path == "/dev/sdb" and p.fstype == "vfat" and p.mounts == ["/media/u/STICK"]
    assert d2.usb and not d2.parts[0].whole


def test_sysfs_marks_usb_and_removable(tmp_path):
    from core.disk_model import Disk, _sysfs_hints
    real = tmp_path / "devices" / "pci" / "usb1" / "block" / "sdb"
    real.mkdir(parents=True)
    (real / "removable").write_text("1\n")
    sysb = tmp_path / "block"
    sysb.mkdir()
    (sysb / "sdb").symlink_to(real)
    d = Disk("/dev/sdb", "sdb", "F", 1, pttype="dos")
    _sysfs_hints([d], str(sysb))
    assert d.usb and d.removable
    d2 = Disk("/dev/sdz", "sdz", "F", 1)
    _sysfs_hints([d2], str(sysb))
    assert not d2.usb
