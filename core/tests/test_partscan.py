import json
import os
import struct
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import partrestore as PR  # noqa: E402
from core import partscan as PS  # noqa: E402

MIB = 1 << 20


def ntfs_boot(sectors, bps=512):
    b = bytearray(4096)
    b[3:11] = b"NTFS    "
    struct.pack_into("<H", b, 11, bps)
    b[13] = 8
    struct.pack_into("<Q", b, 0x28, sectors - 1)
    b[510:512] = b"\x55\xaa"
    return bytes(b)


def fat32_boot(sectors, label=b"DATA"):
    b = bytearray(4096)
    b[3:11] = b"MSDOS5.0"
    struct.pack_into("<H", b, 11, 512)
    b[13] = 8
    struct.pack_into("<H", b, 14, 32)
    b[16] = 2
    struct.pack_into("<I", b, 0x20, sectors)
    b[0x47:0x47 + len(label)] = label
    b[0x52:0x5A] = b"FAT32   "
    b[510:512] = b"\x55\xaa"
    return bytes(b)


def exfat_boot(sectors):
    b = bytearray(4096)
    b[3:11] = b"EXFAT   "
    struct.pack_into("<Q", b, 0x48, sectors)
    b[0x6C] = 9
    b[510:512] = b"\x55\xaa"
    return bytes(b)


def make_disk(path, size, parts):
    with open(path, "wb") as fh:
        fh.truncate(size)
        for off, blob in parts:
            fh.seek(off)
            fh.write(blob)


@pytest.fixture
def disk(tmp_path):
    p = str(tmp_path / "d.img")
    ext_img = tmp_path / "e.img"
    subprocess.run(["truncate", "-s", "32M", str(ext_img)], check=True)
    r = subprocess.run(["mkfs.ext4", "-q", "-F", "-L", "LINUXDATA", str(ext_img)], capture_output=True)
    if r.returncode:
        pytest.skip("нет mkfs.ext4")
    ext = open(ext_img, "rb").read(PS.READ)
    make_disk(p, 600 * MIB, [
        (1 * MIB, ntfs_boot(100 * MIB // 512)),
        (101 * MIB, fat32_boot(50 * MIB // 512)),
        (151 * MIB, ext),
        (450 * MIB, exfat_boot(60 * MIB // 512)),     # после «дыры» 183..450 МБ
    ])
    return p


def reader(path):
    fh = open(path, "rb")
    size = os.path.getsize(path)

    def rd(o, n):
        fh.seek(o)
        return fh.read(n)
    return rd, size


def test_probe_each_fs():
    f = PS.probe(ntfs_boot(1000))
    assert f.fs == "ntfs" and f.size == 1000 * 512
    f = PS.probe(fat32_boot(2048, b"MYDISK"))
    assert f.fs == "vfat" and f.label == "MYDISK" and f.size == 2048 * 512
    assert PS.probe(exfat_boot(4096)).size == 4096 * 512
    assert PS.probe(bytes(70000)) is None
    assert PS.probe(os.urandom(70000)) is None or True      # случайные данные не должны падать


def test_fast_scan_follows_chain_and_thorough_finds_all(disk):
    rd, size = reader(disk)
    fast = PS.scan(rd, size)
    assert [(f.start // MIB, f.fs) for f in fast] == [(1, "ntfs"), (101, "vfat"), (151, "ext4")]   # exFAT за дырой
    full = PS.scan(rd, size, thorough=True)
    assert [(f.start // MIB, f.fs) for f in full] == [(1, "ntfs"), (101, "vfat"), (151, "ext4"), (450, "exfat")]
    assert full[2].label == "LINUXDATA" and full[2].size == 32 * MIB
    seeded = PS.scan(rd, size, seeds=[450 * MIB])
    assert any(f.fs == "exfat" for f in seeded)


def test_stop_and_progress(disk):
    rd, size = reader(disk)
    seen = []
    PS.scan(rd, size, thorough=True, progress=seen.append)
    assert seen and seen[-1] == 1.0
    assert PS.scan(rd, size, thorough=True, stop=lambda: True) == []


def test_classify():
    f = [PS.Found(MIB, 100 * MIB, "ntfs"), PS.Found(200 * MIB, 50 * MIB, "ext4"), PS.Found(300 * MIB, 10 * MIB, "vfat")]
    table = [(MIB, 100 * MIB), (220 * MIB, 10 * MIB)]
    assert [s for _f, s in PS.classify(f, table)] == ["present", "conflict", "lost"]


def test_cli_matches_library(disk):
    out = subprocess.run([sys.executable, "-I", "-c", open(PS.__file__).read(), disk, "full", ""],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert out[0].startswith("SIZE ") and out[-1] == "DONE 4"
    found = [json.loads(ln[6:]) for ln in out if ln.startswith("FOUND ")]
    assert [x["fs"] for x in found] == ["ntfs", "vfat", "ext4", "exfat"]


def test_restore_plan_and_safety():
    size = 1000 * MIB
    f = [PS.Found(MIB, 100 * MIB, "ntfs", "Win"), PS.Found(101 * MIB, 50 * MIB, "vfat")]
    s = PR.restore_script("/dev/sdc", size, 512, f, [], None, True)
    assert "label: gpt" in s and s.count("sfdisk --append") == 2 and "--wipe-partitions never" in s
    assert "start=2048, size=204800, type=" + PR.GPT_BASIC in s and "ptable-sdc" in s
    assert PR.GPT_EFI in s and "mkfs" not in s and "dd " not in s
    with pytest.raises(PR.PlanError):
        PR.restore_script("/dev/sdc", size, 512, f, [(50 * MIB, 100 * MIB)], "gpt", False)       # пересечение
    with pytest.raises(PR.PlanError):
        PR.restore_script("/dev/sdc1", size, 512, f, [], "gpt", False)                           # не диск
    with pytest.raises(PR.PlanError):
        PR.restore_script("/dev/sdc", 50 * MIB, 512, f, [], "gpt", False)                        # за границей
    with pytest.raises(PR.PlanError):
        PR.restore_script("/dev/sdc", size, 512, [], [], "gpt", False)
    mbr = PR.restore_script("/dev/sdc", size, 512, f[:1], [], "dos", False)
    assert "type=7" in mbr and "label:" not in mbr


def test_mbr_primary_limit():
    f = [PS.Found((10 + i * 20) * MIB, 10 * MIB, "ext4") for i in range(2)]
    table = [((300 + i * 20) * MIB, 10 * MIB) for i in range(3)]
    with pytest.raises(PR.PlanError):
        PR.check("/dev/sdc", 1000 * MIB, 512, f, table, "dos")


def test_preview_script_readonly():
    s = PR.preview_script("/dev/sdc", PS.Found(MIB, 100 * MIB, "ntfs"))
    assert "-o ro,loop,offset=1048576,sizelimit=104857600" in s and "umount" in s
    assert "noload" in PR.preview_script("/dev/sdc", PS.Found(MIB, 1 * MIB, "ext4"))
    with pytest.raises(PR.PlanError):
        PR.preview_script("/dev/sdc", PS.Found(MIB, MIB, "apfs"))
    assert PR.parse_preview(["ITEM a", "ITEM b c", "USAGE 100 40", "junk"]) == {"items": ["a", "b c"], "usage": (100, 40)}


def test_table_and_scan_command():
    lsblk = json.dumps({"blockdevices": [{"path": "/dev/sdc", "pttype": "gpt", "children": [
        {"path": "/dev/sdc1", "type": "part", "start": 2048, "size": 1048576}]}]})
    assert PR.table_from_lsblk(lsblk, "/dev/sdc") == ("gpt", [(2048 * 512, 1048576)])
    cmd = PR.scan_command("/dev/sdc", False, [1, 2])
    assert cmd.startswith("/") or cmd.startswith("python3")
    assert " -I -c " in cmd and cmd.rstrip().endswith("'1,2'") or "1,2" in cmd
    with pytest.raises(PR.PlanError):
        PR.scan_command("/dev/sdc; id", False, [])
