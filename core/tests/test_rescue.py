import os
import shutil
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import imaging as I  # noqa: E402
from core import ntfsrec as N  # noqa: E402
from core import recover_logic as RL  # noqa: E402
from core import repair as RP  # noqa: E402

SMART_OK = """SMART overall-health self-assessment test result: PASSED
ID# ATTRIBUTE_NAME          FLAG     VALUE WORST THRESH TYPE      UPDATED  WHEN_FAILED RAW_VALUE
  5 Reallocated_Sector_Ct   0x0033   100   100   010    Pre-fail  Always       -       0
197 Current_Pending_Sector  0x0032   100   100   000    Old_age   Always       -       0
194 Temperature_Celsius     0x0022   064   050   000    Old_age   Always       -       36 (Min/Max 20/45)
  9 Power_On_Hours          0x0032   099   099   000    Old_age   Always       -       1234
"""


def test_parse_smart_verdicts():
    r = I.parse_smart(SMART_OK)
    assert r["verdict"] == "ok" and r["temp"] == 36 and r["hours"] == 1234
    assert I.parse_smart(SMART_OK.replace("PASSED", "FAILED!"))["verdict"] == "bad"
    assert I.parse_smart(SMART_OK.replace("-       0\n197", "-       7\n197", 1))["verdict"] == "warn"
    assert I.parse_smart(SMART_OK.replace("Pending_Sector  0x0032   100   100   000    Old_age   Always       -       0",
                                          "Pending_Sector  0x0032   100   100   000    Old_age   Always       -       40"))["verdict"] == "bad"
    nv = "SMART overall-health self-assessment test result: PASSED\nCritical Warning: 0x00\nTemperature: 41 Celsius\nPower On Hours: 1,234\nMedia and Data Integrity Errors: 0\n"
    r = I.parse_smart(nv)
    assert r["verdict"] == "ok" and r["temp"] == 41 and r["hours"] == 1234
    assert I.parse_smart("Unable to detect device type")["verdict"] == "unknown"
    assert I.parse_smart("NO_SMARTCTL")["nosmart"] is True


def test_check_dest():
    other = lambda p: ("/dev/sdb1", "/dev/sdb")  # noqa: E731
    same = lambda p: ("/dev/sda2", "/dev/sda")  # noqa: E731
    assert I.check_dest("/dev/sda", 1000, "/tmp/x", other, free=5000) is None
    assert I.check_dest("/dev/sda", 1000, "/tmp/x", same, free=5000) == "same_disk"
    assert I.check_dest("/dev/sda", 1000, "/tmp/x", other, free=500) == "no_space"
    assert I.check_dest("/dev/sda", 1000, "/etc/x", other, free=5000) == "system"
    assert I.check_dest("/dev/sda", 1000, "rel", other, free=5000) == "bad"


def test_image_paths_and_validation():
    img, mp = I.image_paths("SAMSUNG HM160HI", "/dev/sdb", "/home/u/Disk_Images/", 0)
    assert img.endswith(".img") and mp.endswith(".map") and img[:-4] == mp[:-4] and " " not in img
    with pytest.raises(ValueError):
        I.image_script("/dev/sda; id", img, mp, 512, "u", False)
    with pytest.raises(ValueError):
        I.image_script("/dev/sda", "/dev/sdb", mp, 512, "u", False)
    with pytest.raises(ValueError):
        I.image_script("/dev/sda", img, mp, 512, "a b", False)


def _fake_bin(tmp, name, body):
    d = tmp / "bin"
    d.mkdir(exist_ok=True)
    f = d / name
    f.write_text("#!/bin/bash\n" + body)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return d


def test_image_script_progress_with_fake_ddrescue(tmp_path):
    _fake_bin(tmp_path, "blockdev", "echo 1000000\n")
    d = _fake_bin(tmp_path, "ddrescue", 'MAP="${@: -1}"; printf "# Mapfile\\n0x00000000  ?  1\\n0x00000000  0x0007A120  +\\n0x0007A120  0x00085EE0  -\\n" > "$MAP"; : > "${@: -2:1}"\n')
    img, mp = str(tmp_path / "o" / "a.img"), str(tmp_path / "o" / "a.map")
    s = I.image_script("/dev/sdz", img, mp, 512, "root", False, interval=1)
    env = dict(os.environ, PATH=f"{d}:{os.environ['PATH']}")
    r = subprocess.run(["bash", "-c", s], capture_output=True, text=True, env=env)
    assert "PROGRESS 50" in r.stdout and "RESCUED 500000" in r.stdout and "TOTAL 1000000" in r.stdout and "RC=0" in r.stdout, r.stdout + r.stderr
    # повторный запуск при существующем образе без карты - отказ, с картой - продолжение
    os.remove(mp)
    r = subprocess.run(["bash", "-c", s], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "уже существует" in r.stdout


def test_gpt_parse_and_script():
    ok = RP.parse_gpt("Warning...\nNo problems found. 2014 free sectors (1007.0 KiB) available in 2 segments")
    assert ok["state"] == "ok"
    bad = RP.parse_gpt("Caution: invalid main GPT header, but valid backup; regenerating main header\nfrom backup!\n\nIdentified 1 problems!")
    assert bad["state"] == "problem" and bad["main_bad"] is True
    bk = RP.parse_gpt("Caution: invalid backup GPT header, but valid main header; regenerating backup header\nIdentified 1 problems!")
    assert bk["backup_bad"] is True and not bk["main_bad"]
    assert RP.parse_gpt("NO_TOOL sgdisk")["state"] == "notool"
    s = RP.gpt_repair_script("/dev/sdb", True, False, "/tmp/bk")
    assert "sgdisk --backup" in s and "r\\nb\\nc\\nw\\ny\\n" in s and s.index("--backup") < s.index("gdisk /dev/sdb")
    assert "r\\nd\\ne\\nw\\ny\\n" in RP.gpt_repair_script("/dev/sdb", False, True)
    with pytest.raises(ValueError):
        RP.gpt_repair_script("/dev/sdb", False, False)
    with pytest.raises(ValueError):
        RP.gpt_check_script("/dev/sdb; id")


def test_ntfs_parse_and_script():
    good = "Mounting volume... OK\nChecking the alternate boot sector... OK\nNTFS partition /dev/sdc1 was processed successfully."
    assert RP.parse_ntfs(good)["state"] == "ok"
    bad = "NTFS signature is missing.\nFailed to mount '/dev/sdc1': Invalid argument\nThe device '/dev/sdc1' doesn't seem to have a valid NTFS."
    assert RP.parse_ntfs(bad)["state"] == "problem"
    hib = good + "\nWindows is hibernated"
    assert RP.parse_ntfs(hib)["hibernated"] is True
    s = RP.ntfs_repair_script("/dev/sdc1", "/tmp/bk")
    assert s.index("dd if=") < s.index("ntfsfix /dev/sdc1")


@pytest.mark.skipif(not shutil.which("mke2fs") or not shutil.which("e2fsck"), reason="нет e2fsprogs")
def test_ext_superblock_repair_on_real_image(tmp_path):
    img = tmp_path / "t.img"
    subprocess.run(["truncate", "-s", "300M", str(img)], check=True)
    subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-E", "lazy_itable_init=1,nodiscard", str(img)], check=True)
    st = RP.parse_ext(subprocess.run(["bash", "-c", RP.ext_check_script(str(img), allow_file=True)], capture_output=True, text=True).stdout)
    assert st["state"] == "ok"
    with open(img, "r+b") as fh:                 # стираем основной суперблок
        fh.seek(1024)
        fh.write(b"\0" * 1024)
    out = subprocess.run(["bash", "-c", RP.ext_check_script(str(img), allow_file=True)], capture_output=True, text=True).stdout
    st = RP.parse_ext(out)
    assert st["state"] == "problem" and st["sb_bad"] is True, out
    s = RP.ext_repair_script(str(img), True, str(tmp_path / "bk"), allow_file=True)
    r = subprocess.run(["bash", "-c", s], capture_output=True, text=True)
    assert "RC=0" in r.stdout and "SUPERBLOCK" in r.stdout and os.listdir(tmp_path / "bk"), r.stdout + r.stderr
    out = subprocess.run(["bash", "-c", RP.ext_check_script(str(img), allow_file=True)], capture_output=True, text=True).stdout
    assert RP.parse_ext(out)["state"] == "ok"


def test_diag_script_sections():
    s = RP.diag_script("/dev/sdb", True, [("ntfs", "/dev/sdb1"), ("ext", "/dev/sdb2")])
    assert "### gpt /dev/sdb" in s and "### ntfs /dev/sdb1" in s and "### ext /dev/sdb2" in s
    sec = RP.split_sections(["### gpt /dev/sdb", "No problems found", "### ntfs /dev/sdb1", "x"])
    assert sec[0][:2] == ("gpt", "/dev/sdb") and "No problems" in sec[0][2] and sec[1][0] == "ntfs"


def test_ntfsrec():
    lines = ["Inode    Flags  %age       Date            Size  Filename", "---",
             "23       FN..    100%  2020-05-14        463104  my photo.jpg",
             "24       DN..    100%  2020-05-14        0  somedir",
             "25       FN..     40%  2020-05-15        100  doc.docx",
             "27       FN..    100%  2020-05-16        100  my photo.jpg"]
    it = N.parse_scan(lines)
    assert [i.inode for i in it] == [23, 25, 27]
    assert [i.inode for i in N.filter_items(it)] == [23, 27]
    assert [i.inode for i in N.filter_items(it, whole_only=False, family="doc")] == [25]
    names = N.plan_names([it[0], it[2]])
    assert names[23] == "my photo.jpg" and names[27] == "my photo (1).jpg"
    assert N.safe_filename("../../etc/passwd") == "passwd" and N.safe_filename("a:b?.txt") == "a_b_.txt"
    s = N.restore_script("/dev/sdc1", [it[0]], "/home/u/Out", "serhii")
    assert "-u -i 23 -o 'my photo.jpg'" in s and "/home/u/Out/NTFS_restored" in s and "chown -R serhii:serhii" in s
    with pytest.raises(ValueError):
        N.restore_script("/dev/sdc1; id", [it[0]], "/o", "u")
    with pytest.raises(ValueError):
        N.restore_script("/dev/sdc1", [], "/o", "u")
    assert N.scan_failed(["NO_TOOL ntfsundelete"]) == "notool"
    assert N.scan_failed(["Failed to mount", "NRC=1"]) == "nontfs"
    assert N.scan_failed(["x", "NRC=0"]) == ""


def test_photorec_on_image_file(tmp_path):
    img = tmp_path / "disk.img"
    img.write_bytes(b"\0" * 10)
    src = RL.Part(str(img), "disk.img", 10, "", "", "", "", False, "image")
    s = RL.photorec_script(src, "/home/u/out", ["photo"], False, "u")
    assert "stat -Lc %s" in s and str(img) in s
    bad = RL.Part("/etc/passwd", "x", 10, "", "", "", "", False, "image")
    with pytest.raises(ValueError):
        RL.photorec_script(bad, "/home/u/out", ["photo"], False, "u")


@pytest.mark.skipif(not shutil.which("mke2fs") or not shutil.which("e2fsck"), reason="нет e2fsprogs")
def test_probe_finds_ext_with_wiped_superblock(tmp_path):
    img = tmp_path / "t.img"
    subprocess.run(["truncate", "-s", "300M", str(img)], check=True)
    subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-E", "lazy_itable_init=1,nodiscard", str(img)], check=True)
    run = lambda: subprocess.run(["bash", "-c", RP.probe_script(str(img), allow_file=True)], capture_output=True, text=True).stdout  # noqa: E731
    with open(img, "r+b") as fh:
        fh.seek(1024)
        fh.write(b"\0" * 1024)
    assert RP.parse_probe(run()) == "ext"
    blank = tmp_path / "blank.img"
    subprocess.run(["truncate", "-s", "300M", str(blank)], check=True)
    out = subprocess.run(["bash", "-c", RP.probe_script(str(blank), allow_file=True)], capture_output=True, text=True).stdout
    assert RP.parse_probe(out) == ""


def test_probe_ntfs_backup_boot_sector(tmp_path):
    img = tmp_path / "n.img"
    with open(img, "wb") as fh:
        fh.truncate(4 * 1024 * 1024)
        fh.seek(4 * 1024 * 1024 - 512)
        fh.write(b"\xeb\x52\x90NTFS    " + b"\0" * 500)
    out = subprocess.run(["bash", "-c", RP.probe_script(str(img), allow_file=True)], capture_output=True, text=True).stdout
    assert RP.parse_probe(out) == "ntfs"
    assert "### probe /dev/sdb1" in RP.diag_script("/dev/sdb", False, [("probe", "/dev/sdb1")])


@pytest.mark.skipif(not shutil.which("mke2fs") or not shutil.which("e2fsck"), reason="нет e2fsprogs")
def test_diag_runs_every_section_even_after_exit(tmp_path):
    """Раньше exit 0 в проверке GPT обрывал весь скрипт, и проверки разделов не выполнялись."""
    img = tmp_path / "t.img"
    subprocess.run(["truncate", "-s", "300M", str(img)], check=True)
    subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-E", "lazy_itable_init=1,nodiscard", str(img)], check=True)
    with open(img, "r+b") as fh:
        fh.seek(1024)
        fh.write(b"\0" * 1024)
    s = RP.diag_script("/dev/sdz", True, [("probe", str(img)), ("ext", str(img))], allow_file=True)
    out = subprocess.run(["bash", "-c", s], capture_output=True, text=True).stdout
    secs = RP.split_sections(out.splitlines())
    assert [x[0] for x in secs] == ["gpt", "probe", "ext"], out
    assert RP.parse_probe(secs[1][2]) == "ext" and RP.parse_ext(secs[2][2])["sb_bad"] is True


def test_dest_candidates_skip_same_disk_and_small():
    from core import imaging as im
    devmap = {"/media/a": ("/dev/sda4", "/dev/sda"), "/media/b": ("/dev/sdb1", "/dev/sdb"),
              "/media/c": ("/dev/sdc1", "/dev/sdc")}
    free = {"/media/a": 900, "/media/b": 500, "/media/c": 50}
    mounts = im.read_mounts("/dev/sda4 /media/a ext4 rw 0 0\n/dev/sdb1 /media/b ext4 rw 0 0\n"
                            "/dev/sdc1 /media/c ext4 rw 0 0\n/dev/loop3 /mnt/x ext4 rw 0 0\ntmpfs /mnt/t tmpfs rw 0 0\n")
    assert [m for _d, m in mounts] == ["/media/a", "/media/b", "/media/c"]
    res = im.dest_candidates("/dev/sda", 100, mounts, devmap.get, free.get)
    assert res == [("/media/b", 500)]


def test_surface_scan_runs_on_file(tmp_path):
    import subprocess
    from core import surface as sf
    img = tmp_path / "d.img"
    img.write_bytes(b"\0" * (5 * 1024 * 1024 + 512 * 3))
    sc = sf.surface_script(str(img), 1024, direct=False, allow_file=True)
    out = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, timeout=60).stdout.splitlines()
    assert out[-1] == "RC=0"
    h = [sf.parse_hist(x) for x in out if x.startswith("HIST")][-1]
    assert sum(h) == 6 and h[6] == 0 and sf.verdict(h) == "ok"
    c = [sf.parse_cells(x) for x in out if x.startswith("CELLS")][-1]
    assert len(c) == sf.CELLS and "." not in c
    assert "PROGRESS 100" in out


def test_surface_validation_and_verdict():
    import pytest
    from core import surface as sf
    with pytest.raises(ValueError):
        sf.surface_script("/etc/passwd")
    with pytest.raises(ValueError):
        sf.surface_script("/dev/sda", 7)
    assert sf.verdict([10, 0, 0, 0, 0, 0, 1]) == "bad"
    assert sf.verdict([100, 0, 0, 0, 1, 0, 0]) == "warn"
    assert sf.verdict([100, 5, 0, 0, 0, 0, 0]) == "ok"


def _run_surface(path, **kw):
    import subprocess
    from core import surface as sf
    sc = sf.surface_script(str(path), 1024, direct=False, allow_file=True, **kw)
    return subprocess.run(["bash", "-c", sc], capture_output=True, text=True, timeout=60).stdout.splitlines()


def test_surface_remap_fixes_simulated_bad_sectors(tmp_path):
    from core import surface as sf
    img = tmp_path / "d.img"
    img.write_bytes(b"\xaa" * (4 * 1024 * 1024))
    out = _run_surface(img, mode="verify", sim_faults="10,3000")
    h = [sf.parse_hist(x) for x in out if x.startswith("HIST")][-1]
    assert h[6] == 2 and sf.verdict(h) == "bad"
    out = _run_surface(img, mode="remap", sim_faults="10,3000")
    h = [sf.parse_hist(x) for x in out if x.startswith("HIST")][-1]
    assert h[6] == 0 and "FIXED 2" in out and "STILL 0" in out and out[-1] == "RC=0"
    data = img.read_bytes()
    assert data[10 * 512:11 * 512] == bytes(512)
    assert data[11 * 512:12 * 512] == b"\xaa" * 512


def test_surface_refresh_keeps_readable_data_and_erase_zeroes(tmp_path):
    img = tmp_path / "d.img"
    img.write_bytes(b"\x55" * (3 * 1024 * 1024))
    _run_surface(img, mode="refresh", sim_faults="2100")
    d = img.read_bytes()
    assert d[2100 * 512:2101 * 512] == bytes(512)
    assert d[2099 * 512:2100 * 512] == b"\x55" * 512 and d[:1024] == b"\x55" * 1024
    _run_surface(img, mode="erase", sim_faults="0")
    d = img.read_bytes()
    assert d[:1024 * 1024] == bytes(1024 * 1024) and d[1024 * 1024:1024 * 1025] == b"\x55" * 1024


def test_surface_write_modes_have_guard_and_validate():
    import pytest
    from core import surface as sf
    sc = sf.surface_script("/dev/sdz", mode="remap")
    assert "lsblk -nr -o MOUNTPOINTS" in sc and "exit 3" in sc and "SMART_BEFORE" in sc
    assert sc.index("exit 3") < sc.index("python3 -I")        # охрана срабатывает до запуска записи
    with pytest.raises(ValueError):
        sf.surface_script("/dev/sda", mode="format")
    with pytest.raises(ValueError):
        sf.surface_script("/dev/sda", sim_faults="1,2")


SMART_SAMPLE = """Model Family:     Test
Device Model:     TEAM T2535T120G
Serial Number:    AA000000000000001149
Firmware Version: Q1205B
User Capacity:    120,034,123,776 bytes [120 GB]
Sector Size:      512 bytes logical/physical
SMART overall-health self-assessment test result: PASSED
ID# ATTRIBUTE_NAME          FLAG     VALUE WORST THRESH TYPE      UPDATED  WHEN_FAILED RAW_VALUE
  1 Raw_Read_Error_Rate     0x0032   100   100   050    Old_age   Always       -       0
  5 Reallocated_Sector_Ct   0x0033   100   100   050    Pre-fail  Always       -       7
  9 Power_On_Hours          0x0032   100   100   050    Old_age   Always       -       15
197 Current_Pending_Sector  0x0032   100   100   050    Old_age   Always       -       0
231 SSD_Life_Left           0x0013   040   040   050    Pre-fail  Always       -       0
"""


def test_smart_info_and_attrs():
    from core import surface as sf
    i = sf.parse_info(SMART_SAMPLE)
    assert i["model"] == "TEAM T2535T120G" and i["serial"].startswith("AA00") and i["health"] == "PASSED"
    rows = sf.parse_attrs(SMART_SAMPLE + SMART_SAMPLE)               # повторы не дублируются
    assert [r["id"] for r in rows] == [1, 5, 9, 197, 231]
    h = {r["id"]: r["health"] for r in rows}
    assert h == {1: "ok", 5: "warn", 9: "ok", 197: "ok", 231: "bad"}
    nv = sf.parse_attrs("SMART/Health Information (NVMe Log 0x02)\nCritical Warning:                   0x00\nAvailable Spare:                    5%\nTemperature:                        36 Celsius\n")
    assert [r["health"] for r in nv] == ["ok", "bad", "ok"]


def test_surface_lba_range(tmp_path):
    img = tmp_path / "d.img"
    img.write_bytes(b"\xaa" * (4 * 1024 * 1024))
    # диапазон LBA 2048..4095 = второй мегабайт; дефект вне диапазона не затрагивается
    out = _run_surface(img, mode="remap", sim_faults="10,3000", lo_lba=2048, hi_lba=4095)
    d = img.read_bytes()
    assert d[3000 * 512:3001 * 512] == bytes(512) and d[10 * 512:11 * 512] == b"\xaa" * 512
    assert "FIXED 1" in out and out[-1] == "RC=0"
    out = _run_surface(img, mode="verify", sim_faults="10")
    assert "BAD 0" in out                                           # номер выводится как LBA
