import os
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import imgmount as im  # noqa: E402


def test_check_image(tmp_path):
    f = tmp_path / "a.img"
    f.write_bytes(b"x")
    assert im.check_image(str(f)) is None
    assert im.check_image(str(tmp_path / "нет.img")) == "missing"
    assert im.check_image(str(tmp_path / "a.txt")) == "ext"
    assert im.check_image("a.img") == "bad" and im.check_image("/x/../a.img") == "bad" and im.check_image("") == "bad"
    with pytest.raises(ValueError):
        im.mount_script("/etc/passwd")


def test_parse_mount_and_unmount_script():
    txt = ("Mapped file /x/a.img on /dev/loop7.\nMounted /dev/loop7p1 at /run/media/u/DATA.\n"
           "Error mounting /dev/loop7p2: wrong fs type\nLOOP /dev/loop7\n")
    loop, ms, fails = im.parse_mount(txt)
    assert loop == "/dev/loop7" and ms == [im.Mounted("/dev/loop7p1", "/run/media/u/DATA")]
    assert fails == [("/dev/loop7p2", "wrong fs type")]
    s = im.unmount_script(loop, ms)
    assert "unmount -b /dev/loop7p1" in s and "loop-delete -b /dev/loop7" in s
    with pytest.raises(ValueError):
        im.unmount_script("/dev/sda", [])
    with pytest.raises(ValueError):
        im.unmount_script("/dev/loop1", [im.Mounted("/dev/sda1", "/x")])


def test_mount_flow_with_fake_tools(tmp_path):
    """Скрипт вызывает udisksctl только с -r (loop) и -o ro (монтирование); подделываем инструменты в PATH."""
    img = tmp_path / "a.img"
    img.write_bytes(b"x")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls.txt"
    (bindir / "udisksctl").write_text(f"""#!/bin/bash
echo "$@" >> {calls}
case "$1" in
 loop-setup) echo "Mapped file $4 on /dev/loop9." ;;
 mount) echo "Mounted $3 at /run/media/u/X$3." ;;
esac
""")
    (bindir / "lsblk").write_text("#!/bin/bash\necho '/dev/loop9 loop'\necho '/dev/loop9p1 part'\n")
    (bindir / "udevadm").write_text("#!/bin/bash\nexit 0\n")
    for f in bindir.iterdir():
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", "-c", im.mount_script(str(img))], capture_output=True, text=True, env=env,
                         timeout=30).stdout
    loop, ms, fails = im.parse_mount(out)
    assert loop == "/dev/loop9" and [m.device for m in ms] == ["/dev/loop9p1"] and not fails
    log = calls.read_text()
    assert "loop-setup -r -f" in log and "mount -b /dev/loop9p1 -o ro" in log


def test_copy_script_and_progress(tmp_path):
    src = tmp_path / "src"
    (src / "d").mkdir(parents=True)
    (src / "d" / "f.txt").write_text("привет")
    (src / "a.bin").write_bytes(b"x" * 100000)
    dest = tmp_path / "out"
    dest.mkdir()
    sc = im.copy_script(str(src), str(dest), "DATA: диск/1")
    out = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, timeout=30).stdout
    assert "RC=0" in out
    target = dest / "DATA_ диск_1"
    assert (target / "d" / "f.txt").read_text() == "привет" and (target / "a.bin").stat().st_size == 100000
    assert (src / "a.bin").exists()                                  # источник цел
    assert im.parse_progress("  1,234,567  45%  10MB/s") == 45 and im.parse_progress("no") is None
    with pytest.raises(ValueError):
        im.copy_script("rel", str(dest), "x")


def test_fallback_script_and_root_mounts(tmp_path):
    with pytest.raises(ValueError):
        im.fallback_script(["/dev/sda1"], "u")
    with pytest.raises(ValueError):
        im.fallback_script(["/dev/loop1p1"], "bad user")
    sc = im.fallback_script(["/dev/loop1p1", "/dev/loop1p2"], "serhii")
    assert "ro,noload" in sc and sc.count("D=/dev/loop1p") == 2 and "umount" not in sc
    assert "-o ro" in sc or "O=ro" in sc                              # только чтение
    loop, ms, fails = im.parse_mount("MOUNTED /dev/loop1p1 /run/media/u/suite_loop1p1\nFAIL /dev/loop1p2 нет fs\nLOOP /dev/loop1\n")
    assert ms == [im.Mounted("/dev/loop1p1", "/run/media/u/suite_loop1p1", True)] and fails == [("/dev/loop1p2", "нет fs")]
    assert "unmount -b /dev/loop1p1" not in im.unmount_script(loop, ms)   # root-подключения не трогаем через udisks
    assert subprocess.run(["bash", "-n", "-c", sc]).returncode == 0     # синтаксис bash корректен


def test_fallback_flow_with_fake_tools(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls.txt"
    (bindir / "blkid").write_text("#!/bin/bash\ncase \"$5\" in /dev/loop1p1) echo ext4;; /dev/loop1p2) echo ntfs;; esac\n")
    (bindir / "mount").write_text(f"#!/bin/bash\necho \"$@\" >> {calls}\necho \"$@\" | grep -q loop1p2 && {{ echo 'bad superblock' >&2; exit 32; }}\nexit 0\n")
    (bindir / "id").write_text("#!/bin/bash\necho 1000\n")
    (bindir / "mkdir").write_text("#!/bin/bash\nexit 0\n")
    (bindir / "rmdir").write_text("#!/bin/bash\nexit 0\n")
    for f in bindir.iterdir():
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", "-c", im.fallback_script(["/dev/loop1p1", "/dev/loop1p2", "/dev/loop1p3"], "serhii")],
                         capture_output=True, text=True, env=env, timeout=30).stdout
    loop, ms, fails = im.parse_mount(out)
    assert [m.device for m in ms] == ["/dev/loop1p1"] and ms[0].root
    assert [f[0] for f in fails] == ["/dev/loop1p2", "/dev/loop1p3"]
    log = calls.read_text()
    assert "-o ro,noload,nosuid,nodev /dev/loop1p1" in log and "-t ntfs3" in log


def test_already_mounted_is_success():
    txt = ("Error mounting /dev/loop2p2: GDBus.Error:org.freedesktop.UDisks2.Error.AlreadyMounted: "
           "Device /dev/loop2p2 is already mounted at `/run/media/serhii/TEST21'.\nLOOP /dev/loop2\n")
    loop, ms, fails = im.parse_mount(txt)
    assert ms == [im.Mounted("/dev/loop2p2", "/run/media/serhii/TEST21")] and fails == []


def _fake_bin(tmp_path, still_attached):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "calls.txt"
    state = tmp_path / "mounted"
    state.write_text("1")
    (bindir / "lsblk").write_text("#!/bin/bash\necho /dev/loop4\necho /dev/loop4p1\n")
    (bindir / "findmnt").write_text(f"#!/bin/bash\n[ -f {state} ] && [ \"$4\" = /dev/loop4p1 ] && echo /run/media/u/DATA\nexit 0\n")
    (bindir / "umount").write_text(f"#!/bin/bash\necho \"umount $@\" >> {calls}\nrm -f {state}\n")
    (bindir / "rmdir").write_text("#!/bin/bash\nexit 0\n")
    (bindir / "sleep").write_text("#!/bin/bash\nexit 0\n")
    (bindir / "udisksctl").write_text(f"#!/bin/bash\necho \"udisksctl $@\" >> {calls}\n"
                                      "echo 'Error deleting loop device /dev/loop4: No such device or address'\nexit 1\n")
    (bindir / "losetup").write_text("#!/bin/bash\n" + ("echo /dev/loop4\n" if still_attached else "") + "exit 0\n")
    for f in bindir.iterdir():
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}, calls


def test_teardown_counts_vanished_loop_as_success(tmp_path):
    env, calls = _fake_bin(tmp_path, still_attached=False)
    out = subprocess.run(["bash", "-c", im.teardown_script("/dev/loop4")], capture_output=True, text=True, env=env,
                         timeout=30).stdout
    assert out.strip().splitlines()[-1] == "RC=0"          # «No such device» от loop-delete не считается ошибкой
    assert "umount /run/media/u/DATA" in calls.read_text()


def test_teardown_reports_failure_if_loop_still_attached(tmp_path):
    env, _calls = _fake_bin(tmp_path, still_attached=True)
    out = subprocess.run(["bash", "-c", im.teardown_script("/dev/loop4")], capture_output=True, text=True, env=env,
                         timeout=30).stdout
    assert out.strip().splitlines()[-1] == "RC=1"
    with pytest.raises(ValueError):
        im.teardown_script("/dev/loop4p1")
    with pytest.raises(ValueError):
        im.teardown_script("/dev/sda")
    env2, _ = _fake_bin(tmp_path / "x", still_attached=False) if (tmp_path / "x").mkdir() is None else (None, None)
    out2 = subprocess.run(["bash", "-c", im.unmount_script("/dev/loop4", [im.Mounted("/dev/loop4p1", "/x")])],
                          capture_output=True, text=True, env=env2, timeout=30).stdout
    assert out2.strip().splitlines()[-1] == "RC=0"
