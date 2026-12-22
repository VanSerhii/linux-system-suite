import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import health_logic as H  # noqa: E402


def test_disk_levels():
    assert H.disk_item(100, 50).status == "ok"
    assert H.disk_item(100, 10).status == "warn" and H.disk_item(100, 10).args["pct"] == "90"
    assert H.disk_item(100, 3).status == "bad" and H.disk_item(100, 3).target == "tab_disk"
    assert H.disk_item(0, 0).status == "ok"


def test_sizes_and_journal():
    assert H.parse_size("1.5G") == int(1.5 * 1024 ** 3) and H.parse_size("512M") == 512 * 1024 ** 2
    assert H.parse_size("мусор") == 0
    assert H.parse_journal("Archived and active journals take up 1.2G in the file system.") == int(1.2 * 1024 ** 3)
    assert H.parse_journal("") == 0


def test_dir_size(tmp_path):
    (tmp_path / "a").write_bytes(b"x" * 1000)
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "b").write_bytes(b"y" * 500)
    assert H.dir_size(str(tmp_path)) == 1500
    assert H.dir_size(str(tmp_path / "нет")) == 0


def test_items_and_overall():
    g = 1024 ** 3
    assert H.junk_item(0, 0, 0, 0).status == "ok"
    assert H.junk_item(2 * g, 0, 0, 0).status == "info"
    assert H.junk_item(3 * g, 3 * g, 0, 0).status == "warn"
    assert H.kernels_item(1, 5).status == "ok" and H.kernels_item(3, 10).status == "warn"
    mi = H.parse_meminfo("MemTotal: 1000 kB\nMemAvailable: 50 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
    assert H.mem_item(mi).status == "bad"
    mi = H.parse_meminfo("MemTotal: 1000 kB\nMemAvailable: 600 kB\nSwapTotal: 100 kB\nSwapFree: 90 kB\n")
    assert H.mem_item(mi).status == "ok"
    assert H.auto_item(20).status == "warn" and H.auto_item(3).status == "ok"
    items = [H.disk_item(100, 50), H.junk_item(2 * g, 0, 0, 0), H.reboot_item(True)]
    assert H.overall(items) == "warn" and H.problems(items) == 1
    assert H.overall([H.disk_item(100, 50)]) == "ok"


def test_score_and_grade():
    assert H.score([]) == 100 and H.grade(100) == "great"
    items = [H.Item("disk", "warn"), H.Item("mem", "bad"), H.Item("smart", "info")]
    assert H.score(items) == 100 - 12 - 30
    assert H.score([H.Item("x", "bad")] * 5) == 0
    assert [H.grade(s) for s in (95, 75, 55, 10)] == ["great", "good", "fair", "bad"]


def test_level_and_cpu():
    assert [H.level(x) for x in (10, 75, 95)] == ["ok", "warn", "bad"]
    a = H.parse_cpu_stat("cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 1 1 1 1\n")
    assert a == (800, 1000)
    b = H.parse_cpu_stat("cpu  200 0 200 1000 0 0 0 0 0 0\n")
    assert round(H.cpu_percent(a, b)) == 50
    assert H.cpu_percent(a, a) == 0.0 and H.parse_cpu_stat("мусор") == (0, 0)


def test_uptime_mem_mounts():
    assert H.parse_uptime("93784.12 1000.0") == 93784 and H.parse_uptime("") == 0
    assert H.uptime_parts(93784) == (1, 2, 3)
    assert round(H.mem_used_pct({"MemTotal": 1000, "MemAvailable": 250})) == 75
    txt = ("/dev/sda2 / ext4 rw 0 0\n/dev/loop3 /snap/x squashfs ro 0 0\n/dev/sda1 /boot/efi vfat rw 0 0\n"
           "tmpfs /run tmpfs rw 0 0\n/dev/sdb1 /media/u/My\\040Disk ntfs rw 0 0\n/dev/sda2 /var/x ext4 rw 0 0\n")
    assert H.parse_mounts(txt) == [("/dev/sda2", "/", "ext4"), ("/dev/sdb1", "/media/u/My Disk", "ntfs")]
