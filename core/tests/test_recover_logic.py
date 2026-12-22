import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import recover_logic as R  # noqa: E402

LS = json.dumps({"blockdevices": [
    {"path": "/dev/sda", "name": "sda", "type": "disk", "size": "1000000000000", "model": "Samsung SSD", "children": [
        {"path": "/dev/sda1", "name": "sda1", "type": "part", "size": "209715200", "fstype": "vfat", "label": "EFI", "mountpoints": ["/boot/efi"]},
        {"path": "/dev/sda2", "name": "sda2", "type": "part", "size": "5000000000", "fstype": "swap", "mountpoints": ["[SWAP]"]},
        {"path": "/dev/sda3", "name": "sda3", "type": "part", "size": "900000000000", "fstype": "ntfs", "label": "Win", "mountpoints": [None]}]},
    {"path": "/dev/loop5", "name": "loop5", "type": "loop", "size": "2000000000", "fstype": "ext4", "mountpoints": [None],
     "back-file": "/var/tmp/suite_ui_test.img"},
    {"path": "/dev/loop6", "name": "loop6", "type": "loop", "size": "60000000", "fstype": "squashfs", "mountpoints": ["/snap/x"],
     "back-file": "/var/lib/snapd/snaps/x.snap"},
    {"path": "/dev/sr0", "name": "sr0", "type": "rom", "size": "1000000000"}]})


def test_parse_lsblk_filters():
    ps = R.parse_lsblk(LS)
    assert [p.path for p in ps] == ["/dev/sda1", "/dev/sda3"]
    assert ps[0].mounted and not ps[1].mounted and ps[1].disk == "/dev/sda" and ps[1].model == "Samsung SSD"
    assert "/dev/loop5" in [p.path for p in R.parse_lsblk(LS, show_loop=True)]
    assert R.parse_lsblk("garbage") == []


def test_check_output():
    src = R.parse_lsblk(LS)[1]
    same = lambda p: ("/dev/sda3", "/dev/sda")  # noqa: E731
    other_part = lambda p: ("/dev/sda1", "/dev/sda")  # noqa: E731
    other_disk = lambda p: ("/dev/sdb1", "/dev/sdb")  # noqa: E731
    assert R.check_output(src, "/home/u/out", same) == "same_part"
    assert R.check_output(src, "/home/u/out", other_part) == "same_disk"
    assert R.check_output(src, "/home/u/out", other_disk) is None
    assert R.check_output(src, "relative", other_disk) == "bad"
    assert R.check_output(src, "/etc/x", other_disk) == "system"
    assert R.check_output(src, "/home/../etc", other_disk) == "bad"


def test_photorec_script_safety():
    src = R.parse_lsblk(LS)[1]
    s = R.photorec_script(src, "/mnt/out dir", ["photo", "doc"], False, "serhii")
    assert "D='/mnt/out dir/'" in s and "photorec /log /d \"$D\" /cmd /dev/sda3 " in s
    assert "jpg" in s and "docx" in s and "freespace" in s and "mkv" not in s and "chown -R serhii:serhii" in s
    assert "options" not in s.split("/cmd")[1]
    assert "wholespace" in R.photorec_script(src, "/o", ["video"], True, "u")
    with pytest.raises(ValueError):
        R.photorec_script(src, "/o", [], False, "u")
    with pytest.raises(ValueError):
        R.photorec_script(src, "/o", ["photo"], False, "a b; rm")
    bad = R.Part("/dev/sda3; id", "x", 1, "", "", "/dev/sda", "", False, "part")
    with pytest.raises(ValueError):
        R.photorec_script(bad, "/o", ["photo"], False, "u")
    with pytest.raises(ValueError):
        R.analyse_script("/dev/sda; id")


def test_count_recovered(tmp_path):
    d = tmp_path / "recup_dir.1"
    d.mkdir()
    for n in ("a.jpg", "b.JPG", "c.mp4", "d.pdf", "e.xyz", "f"):
        (d / n).write_bytes(b"1")
    (tmp_path / "other.jpg").write_bytes(b"1")
    c = R.count_recovered(str(tmp_path))
    assert c["photo"] == 2 and c["video"] == 1 and c["doc"] == 1 and c["other"] == 2
    assert R.human_summary_keys(c)[0] == ("photo", 2)


def test_parse_disks():
    txt = json.dumps({"blockdevices": [
        {"path": "/dev/sda", "type": "disk", "size": "1000000000000", "model": "Samsung ", "pttype": "gpt", "log-sec": 512,
         "children": [{"path": "/dev/sda1", "type": "part", "mountpoints": ["/"]}, {"path": "/dev/sda2", "type": "part", "mountpoints": [None]}]},
        {"path": "/dev/sdd", "type": "disk", "size": "32000000000", "model": "USB", "pttype": None, "log-sec": "4096"},
        {"path": "/dev/loop1", "type": "loop", "size": "50000000", "back-file": "/var/tmp/suite_ui_test.img"},
        {"path": "/dev/loop2", "type": "loop", "size": "50000000", "back-file": "/var/lib/snapd/snaps/a.snap"},
        {"path": "/dev/sr0", "type": "rom", "size": "1000000000"}]})
    ds = R.parse_disks(txt)
    assert [d.path for d in ds] == ["/dev/sda", "/dev/sdd"]
    assert ds[0].parts == 2 and ds[0].mounted and ds[0].pttype == "gpt" and ds[0].model == "Samsung"
    assert ds[1].parts == 0 and not ds[1].mounted and ds[1].pttype == "" and ds[1].sector == 4096
    assert [d.path for d in R.parse_disks(txt, True)] == ["/dev/sda", "/dev/sdd", "/dev/loop1"]


def test_photorec_script_skips_unknown_ext(tmp_path):
    import subprocess, stat
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "photorec"
    fake.write_text("#!/bin/bash\nfor a in \"$@\"; do :; done\n"
                    "if [[ \"$*\" == *heic,enable* ]]; then echo 'PhotoRec syntax error: heic,enable,x'; exit 1; fi\n"
                    "echo ok; exit 0\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    src = R.parse_lsblk(LS)[1]
    out = tmp_path / "out"
    s = R.photorec_script(src, str(out), ["photo"], False, "root")
    import os
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}")
    r = subprocess.run(["bash", "-o", "pipefail", "-c", s], capture_output=True, text=True, env=env)
    assert "SKIP heic" in r.stdout and "RC=0" in r.stdout and r.returncode == 0, r.stdout + r.stderr


def test_inject_backfiles():
    import json
    t = json.dumps({"blockdevices": [{"path": "/dev/loop3", "type": "loop"}, {"path": "/dev/sda", "type": "disk"}]})
    lo = json.dumps({"loopdevices": [{"name": "/dev/loop3", "back-file": "/var/tmp/suite_ui_test.img"}]})
    r = json.loads(R.inject_backfiles(t, lo))
    assert r["blockdevices"][0]["back-file"] == "/var/tmp/suite_ui_test.img"
    assert R.inject_backfiles("bad", lo) == "bad"


def test_photorec_script_skips_suffix_ext(tmp_path):
    import subprocess, stat, os
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "photorec"
    fake.write_text("#!/bin/bash\nif [[ \"$*\" == *3gp,enable* ]]; then echo 'Syntax error in command line: gp,enable,wmv'; exit 0; fi\necho ok\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    src = R.parse_lsblk(LS)[1]
    s = R.photorec_script(src, str(tmp_path / "o"), ["video"], False, "root")
    s = s.replace("EXTS='", "EXTS='3gp ", 1)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}")
    r = subprocess.run(["bash", "-o", "pipefail", "-c", s], capture_output=True, text=True, env=env)
    assert "SKIP 3gp" in r.stdout and "RC=0" in r.stdout, r.stdout + r.stderr
