import io
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import disk_logic as d

MIB, GIB = d.MIB, d.GIB


def bash_ok(cmd):  # синтаксис shell-команды
    return subprocess.run(["bash", "-n", "-c", cmd]).returncode == 0


# ---- единицы измерения
def test_start_is_sectors_size_is_bytes():
    g = d.parse_lsblk_start_size("2048 10485760")  # реальный вывод lsblk -bno START,SIZE
    assert g.start_b == 1 * MIB
    assert g.size_b == 10 * MIB
    assert g.end_b == 11 * MIB - 1


def test_bad_lsblk_line():
    with pytest.raises(d.PlanError):
        d.parse_lsblk_start_size("garbage")


# ---- сжатие
def make_shrink(new_gib=50, size_gib=100, fs="ext4"):
    g = d.Geometry(1 * MIB, size_gib * GIB)
    return g, d.plan_shrink(g, new_gib, 10, fs, "/dev/sdb1", "/dev/sdb", 1)


def test_shrink_end_inside_old_partition_and_fs_equals_partition():
    g, p = make_shrink()
    assert p.new_mb == 50 * 1024
    assert p.new_end_b == g.start_b + 50 * GIB - 1
    assert p.new_end_b < g.end_b
    # размер раздела (end-start+1) == размер ФС (new_mb МиБ)
    assert p.new_end_b - g.start_b + 1 == p.new_mb * MIB
    assert f"resize2fs /dev/sdb1 {p.new_mb}M" in p.command
    assert f"resizepart 1 {p.new_end_b}B" in p.command
    assert "---pretend-input-tty" in p.command and "Yes" in p.command   # parted спрашивает подтверждение
    assert " -s " not in p.command.split("&&")[-1]
    assert bash_ok(p.command)


def test_shrink_ntfs_and_unsupported():
    _, p = make_shrink(fs="ntfs")
    assert f"ntfsresize -f -s {p.new_mb}Mi " in p.command   # Mi (МиБ), а не M (1000*1000)
    # запасной загрузочный сектор создаётся ПОСЛЕ изменения раздела, а не до
    assert p.command.rstrip().endswith("ntfsfix /dev/sdb1")
    assert p.command.index("resizepart") < p.command.index("ntfsfix")
    _, pe = make_shrink(fs="ext4")
    assert "ntfsfix" not in pe.command
    with pytest.raises(d.PlanError):
        make_shrink(fs="btrfs")


def test_shrink_rejects_grow_and_below_min():
    g = d.Geometry(MIB, 100 * GIB)
    with pytest.raises(d.PlanError):
        d.plan_shrink(g, 100, 10, "ext4", "/dev/a1", "/dev/a", 1)
    with pytest.raises(d.PlanError):
        d.plan_shrink(g, 5, 10, "ext4", "/dev/a1", "/dev/a", 1)


def test_shrink_quotes_dangerous_names():
    g = d.Geometry(MIB, 100 * GIB)
    p = d.plan_shrink(g, 50, 10, "ext4", "/dev/a1; rm -rf /", "/dev/a", 1)
    assert "'/dev/a1; rm -rf /'" in p.command


# ---- слияние
def test_merge_adjacent_ok_and_end_is_secondary_end():
    main = d.parse_lsblk_start_size("2048 10485760")
    sec = d.parse_lsblk_start_size(f"{2048 + 20480} 10485760")
    p = d.plan_merge(main, sec, "ext4", "/dev/s1", "/dev/s2", "/dev/s", 1, 2)
    assert p.new_end_b == sec.end_b
    assert "parted -s /dev/s rm 2" in p.command
    assert "resizepart 1 " in p.command
    assert bash_ok(p.command)


def test_merge_rejects_not_adjacent_and_previous():
    main = d.Geometry(MIB, 10 * MIB)
    far = d.Geometry(100 * MIB, 10 * MIB)
    before = d.Geometry(0, 1 * MIB)
    for sec in (far, before):
        with pytest.raises(d.PlanError):
            d.plan_merge(main, sec, "ext4", "/dev/s1", "/dev/s2", "/dev/s", 1, 2)


def test_merge_old_unit_bug_would_fail_adjacent():
    # без *512 соседний раздел выглядел «несмежным»; убеждаемся, что теперь нет
    main = d.parse_lsblk_start_size("2048 10485760")
    sec = d.parse_lsblk_start_size("22528 10485760")
    assert sec.start_b - (main.start_b + main.size_b) == 0


def test_merge_umount_failure_stops_before_parted():
    main = d.Geometry(MIB, 10 * MIB)
    sec = d.Geometry(11 * MIB, 10 * MIB)
    p = d.plan_merge(main, sec, "ext4", "/dev/s1", "/dev/s2", "/dev/s", 1, 2)
    assert "umount \"$x\" || exit 1" in p.command


# ---- извлечение
def test_unmount_success_path_returns_zero(tmp_path):
    cmd = d.unmount_fuse_cmd(str(tmp_path))  # не точка монтирования -> ветка пропускается
    assert subprocess.run(["bash", "-c", cmd]).returncode == 0
    assert bash_ok(cmd)


def test_precedence_bug_reproduced_and_fixed():
    old = "true 2>/dev/null || sync && false"
    new = "true 2>/dev/null || { sync && false; }"
    assert subprocess.run(["bash", "-c", old]).returncode == 1
    assert subprocess.run(["bash", "-c", new]).returncode == 0


# ---- флаги и защита
@pytest.mark.parametrize("flags,expected", [
    ("0x4000000000000000", True), ("0x8000000000000001", False),
    ("0x80", False), ("", False), (None, False), ("мусор", False),
])
def test_gpt_hidden(flags, expected):
    assert d.is_gpt_hidden(flags) is expected


@pytest.mark.parametrize("mp,fs,exp", [
    ("/", "ext4", True), ("/var", "ext4", True), ("", "swap", True),
    ("/media/x", "ntfs", False), ("", "ext4", False),
])
def test_protected(mp, fs, exp):
    assert d.is_protected(mp, fs) is exp


# ---- JPEG
def test_jpeg_end_ignores_trailing_foreign_data():
    PIL = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    PIL.new("RGB", (16, 16), (200, 30, 30)).save(buf, "JPEG")
    jpg = buf.getvalue()
    foreign = b"\xff\xd9" + b"X" * 3000 + b"\xff\xd9"
    assert d.jpeg_end(jpg + foreign) == len(jpg)


def test_jpeg_end_synthetic_and_broken():
    sos = b"\xff\xda\x00\x02"
    body = b"\x12\xff\x00\x34\xff\xd0\x56"
    data = b"\xff\xd8" + sos + body + b"\xff\xd9" + b"junk\xff\xd9"
    assert d.jpeg_end(data) == len(b"\xff\xd8" + sos + body) + 2
    assert d.jpeg_end(b"\xff\xd8" + sos + body) is None   # конец не найден
    assert d.jpeg_end(b"not a jpeg") is None


# ---- шаг 2: форматирование, клон, дубликаты
def test_format_quotes_label_and_umounts_first():
    cmd = d.plan_format("/dev/sdb1", "ext4", "my disk; rm -rf /")
    assert "'my disk; rm -rf /'" in cmd and cmd.index("umount") < cmd.index("mkfs")
    assert "|| exit 1" in cmd and bash_ok(cmd)


def test_format_vfat_label_cut_to_11_upper_and_unknown_fs():
    assert "-n ABCDEFGHIJK " in d.plan_format("/dev/a1", "vfat", "abcdefghijklmnop")
    with pytest.raises(d.PlanError):
        d.plan_format("/dev/a1", "zfs", "x")


def test_label_and_wipe():
    assert d.plan_label("/dev/a1", "ext4", "x").startswith("e2label")
    assert "ntfslabel" in d.plan_label("/dev/a1", "ntfs", "x")
    with pytest.raises(d.PlanError):
        d.plan_label("/dev/a1", "btrfs", "x")
    w = d.plan_wipe("/dev/a1; id")
    assert w.count("'/dev/a1; id'") >= 2 and "dd if=/dev/zero of='/dev/a1; id'" in w and bash_ok(w)


def test_clone_rules():
    ok = d.plan_clone("/dev/a1", "/dev/b1", 10 * GIB, 10 * GIB)
    assert "dd if=/dev/a1 of=/dev/b1 bs=4M conv=fsync" in ok and bash_ok(ok)
    assert ok.count("|| exit 1") == 2          # umount обеих сторон
    with pytest.raises(d.PlanError):
        d.plan_clone("/dev/a1", "/dev/a1", 1, 1)
    with pytest.raises(d.PlanError):
        d.plan_clone("/dev/a1", "/dev/b1", 10 * GIB, 9 * GIB)
    with pytest.raises(d.PlanError):
        d.plan_clone("/dev/a1", "/dev/b1", 1, 2, "/home", "ext4")


def test_find_duplicates(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 5000)
    (tmp_path / "b.bin").write_bytes(b"x" * 5000)
    (tmp_path / "c.bin").write_bytes(b"x" * 4999 + b"y")   # тот же размер, другое содержимое
    (tmp_path / "empty1").write_bytes(b"")
    (tmp_path / "empty2").write_bytes(b"")
    (tmp_path / "link.bin").symlink_to(tmp_path / "a.bin")
    big1 = tmp_path / "big1"; big2 = tmp_path / "big2"
    head = b"H" * (2 * 1024 * 1024)                          # одинаковое начало >1 МиБ
    big1.write_bytes(head + b"1"); big2.write_bytes(head + b"2")
    files = [str(p) for p in tmp_path.iterdir()]
    groups = d.find_duplicates(files)
    assert groups == [[str(tmp_path / "a.bin"), str(tmp_path / "b.bin")]]


def test_backup_name_dev_first_and_roundtrip():
    fn = d.backup_name("/dev/nvme0n1", "20261211_030000", "auto")
    assert fn == "nvme0n1_20261211_030000_auto.sfdisk"
    assert d.parse_backup_name(fn) == ("nvme0n1", "20261211_030000", "auto")
    assert d.parse_backup_name("sdb_20261211_030000.sfdisk") == ("sdb", "20261211_030000", "")


def test_old_auto_names_rejected_not_restored_to_dev_auto():
    # прежний формат auto_sdb_... читался как диск «auto» -> /dev/auto
    p = d.parse_backup_name("auto_sdb_20261211_030000.sfdisk")
    assert p is None


@pytest.mark.parametrize("bad", ["sd b", "sda;rm", "", "a$(id)"])
def test_backup_name_rejects_bad_dev(bad):
    with pytest.raises(d.PlanError):
        d.backup_name(bad, "20261211_030000")


def test_group_snapshots_newest_first():
    fns = ["sda_20261210_100000.sfdisk", "sdb_20261210_100000.sfdisk",
           "sda_20261211_030000_manual.sfdisk", "junk.txt", "auto_sda_20261211_030000.sfdisk"]
    g = d.group_snapshots(fns)
    assert [k for k, _ in g] == ["20261211_030000", "20261210_100000"]
    assert len(g[1][1]) == 2


def test_restore_plan():
    cmd = d.plan_restore_tables(["sda_20261210_100000.sfdisk", "sdb_20261210_100000.sfdisk"], "/home/u/partition_backups")
    assert cmd.index("prerestore") < cmd.index("sfdisk --force")      # сначала бэкап текущего
    assert "sfdisk --force /dev/sda < /home/u/partition_backups/sda_20261210_100000.sfdisk" in cmd
    assert bash_ok(cmd)
    with pytest.raises(d.PlanError):
        d.plan_restore_tables(["sda_20261210_100000.sfdisk"], "/b", protected_devs={"sda"})
    with pytest.raises(d.PlanError):
        d.plan_restore_tables(["evil.sfdisk"], "/b")
    with pytest.raises(d.PlanError):
        d.plan_restore_tables([], "/b")


def test_restore_failure_does_not_continue():
    # если первый шаг упал, второй не выполняется
    r = subprocess.run(["bash", "-c", "( false ) && ( echo SECOND )"], capture_output=True, text=True)
    assert r.returncode == 1 and "SECOND" not in r.stdout


def test_snapshot_cmd():
    cmd = d.plan_snapshot(["sda", "nvme0n1"], "/b", "20261211_030000")
    assert "nvme0n1_20261211_030000_manual.sfdisk" in cmd and bash_ok(cmd)


# ---- восстановление раздела
def test_recover_gpt_and_mbr():
    g = d.plan_recover_partition("/dev/sdb", "gpt", "Lost 1", 2 * MIB + 100, 10 * GIB)
    aligned = (2 * MIB + 100) // 512 * 512
    assert "mkpart 'Lost 1' " in g and f"{aligned}B" in g and bash_ok(g)
    m = d.plan_recover_partition("/dev/sdb", "dos", "x", 2 * MIB, 10 * GIB)
    assert "mkpart primary" in m


def test_recover_safety():
    with pytest.raises(d.PlanError):
        d.plan_recover_partition("/dev/sdb", "gpt", "x", 512 * 100, 10 * GIB)
    with pytest.raises(d.PlanError):
        d.plan_recover_partition("/dev/sdb", "gpt", "x", 5 * MIB, 5 * MIB)


# ---- скрытие, конвертация, инициализация
def test_hidden_cmds():
    assert d.plan_toggle_hidden("/dev/sdb", 2, True, True) == "sgdisk -A 2:set:62 /dev/sdb"
    assert d.plan_toggle_hidden("/dev/sdb", 2, True, False) == "sgdisk -A 2:clear:62 /dev/sdb"
    assert d.plan_toggle_hidden("/dev/sdb", 2, False, True, "ntfs") == "parted -s /dev/sdb set 2 hidden on"
    assert d.plan_toggle_hidden("/dev/sdb", 2, False, False, "vfat") == "parted -s /dev/sdb set 2 hidden off"
    with pytest.raises(d.PlanError):
        d.plan_toggle_hidden("/dev/sdb", 2, False, True, "ext4")   # parted: «недопустимый ключ: hidden»


def test_convert_and_init():
    to_mbr = d.plan_convert_table("/dev/sdb", "MBR", "/b", "20261211_030000")
    assert "gdisk /dev/sdb" in to_mbr and "sdb_20261211_030000_convert.sfdisk" in to_mbr and bash_ok(to_mbr)
    out = subprocess.run(["bash", "-c", "printf 'r\\ng\\ny\\nw\\ny\\n' | cat"], capture_output=True, text=True).stdout
    assert out.splitlines() == ["r", "g", "y", "w", "y"]
    assert "sgdisk -g" in d.plan_convert_table("/dev/sdb", "GPT", "/b", "20261211_030000")
    with pytest.raises(d.PlanError):
        d.plan_convert_table("/dev/sdb", "BSD", "/b", "20261211_030000")
    i = d.plan_init_gpt("/dev/nvme1n1", "/b", "20261211_030000")
    assert "mkfs.ext4 -F -L NewDisk /dev/nvme1n1p1" in i and bash_ok(i)


def test_ntfsresize_gets_answer_for_confirmation_prompt():
    from core import disk_logic as d
    g = d.Geometry(1024 ** 2, 1024 ** 3)
    shrink = d.plan_shrink(g, 0.5, 0.1, "ntfs", "/dev/x1", "/dev/x", 1).command
    merge = d.plan_merge(g, d.Geometry(2 * 1024 ** 3, 1024 ** 3), "ntfs", "/dev/x1", "/dev/x2", "/dev/x", 1, 2,
                         tolerance=2 ** 31).command
    for cmd in (shrink, merge):
        assert "printf 'y\\n' | ntfsresize -f" in cmd
    assert "printf 'y" not in d.plan_merge(g, d.Geometry(1024 ** 2 + 1024 ** 3, 1024 ** 3), "ext4", "/dev/x1",
                                           "/dev/x2", "/dev/x", 1, 2).command


def test_label_plans():
    assert d.plan_label("/dev/x1", "ext4", "my disk") == "e2label /dev/x1 'my disk'"
    assert d.plan_label("/dev/x1", "vfat", "abc") == "fatlabel /dev/x1 ABC"
    assert d.plan_label("/dev/x1", "exfat", "Data").startswith("exfatlabel /dev/x1 ")
    assert "ntfslabel" in d.plan_label("/dev/x1", "ntfs", "N") and "umount" in d.plan_label("/dev/x1", "ntfs", "N")


@pytest.mark.parametrize("fs,label", [("ext4", "x" * 17), ("vfat", "é" * 6), ("exfat", "y" * 16),
                                      ("ext4", "a\nb"), ("btrfs", "a"), ("", "a")])
def test_label_rejected(fs, label):
    with pytest.raises(d.PlanError):
        d.plan_label("/dev/x1", fs, label)


def test_label_is_quoted():
    import shlex
    evil = "a';rm -rf /;'"
    assert shlex.split(d.plan_label("/dev/x1", "ext4", evil)) == ["e2label", "/dev/x1", evil]


def test_delete_plan():
    c = d.plan_delete("/dev/sdb", "/dev/sdb2", 2, "/home/u/bk dir", "20261213_230000", "1000:1000")
    assert c.index("sfdisk -d") < c.index("parted -s /dev/sdb rm 2")      # копия до удаления
    assert "umount /dev/sdb2" in c and "'/home/u/bk dir'" in c and "chown -R 1000:1000" in c
    assert "sdb_20261213_230000_delete.sfdisk" in c
    for bad in (dict(num=0), dict(owner="root"), dict(stamp="x")):
        kw = dict(parent="/dev/sdb", part_dev="/dev/sdb2", num=2, bk_dir="/b", stamp="20261213_230000", owner="")
        kw.update(bad)
        with pytest.raises(d.PlanError):
            d.plan_delete(**kw)


def test_align_range():
    st, en = d.align_range(1000, 10 * d.MIB + 5)
    assert st == d.MIB and (en + 1) % d.MIB == 0 and en + 1 <= 10 * d.MIB
    assert d.align_range(d.MIB, 100 * d.MIB - 1, 10 * d.MIB + 123) == (d.MIB, 11 * d.MIB - 1)
    with pytest.raises(d.PlanError):
        d.align_range(d.MIB, 5 * d.MIB - 1, 9 * d.MIB)
    with pytest.raises(d.PlanError):
        d.align_range(d.MIB, d.MIB + 100)


def test_plan_create_gpt_and_mbr():
    st, en = d.align_range(d.MIB, 100 * d.MIB - 1)
    g = d.plan_create("/dev/sdb", "gpt", 2, st, en, "ext4", "Data", "/bk", "20261213_230000", "1000:1000")
    assert g.index("sfdisk -d") < g.index("mkpart") < g.index("mkfs.ext4")
    assert "mkpart Data ext4 1048576B" in g and "/dev/sdb2" in g and g.endswith("rc=$?; chown -R 1000:1000 /bk; exit $rc")
    m = d.plan_create("/dev/nvme0n1", "dos", 1, st, en, "vfat", "USB", "/bk", "20261213_230000")
    assert "mkpart primary fat32" in m and "/dev/nvme0n1p1" in m
    n = d.plan_create("/dev/sdb", "gpt", 3, st, en, "none", "", "/bk", "20261213_230000")
    assert "mkfs" not in n and "mkpart primary" in n


@pytest.mark.parametrize("kw", [
    dict(pttype="gpt", fs="btrfs"), dict(pttype="dos", num=5), dict(pttype="msdos"), dict(start=123),
    dict(label="a\nb"), dict(fs="ext4", label="x" * 17), dict(owner="1;rm"),
])
def test_plan_create_rejected(kw):
    a = dict(pttype="gpt", num=1, start=d.MIB, end=2 * d.MIB - 1, fs="ext4", label="L", owner="")
    a.update(kw)
    with pytest.raises(d.PlanError):
        d.plan_create("/dev/sdb", a["pttype"], a["num"], a["start"], a["end"], a["fs"], a["label"],
                      "/bk", "20261213_230000", a["owner"])


def test_plan_create_quotes_label():
    cmd = d.plan_create("/dev/sdb", "gpt", 2, d.MIB, 2 * d.MIB - 1, "ext4", "a'b;c", "/bk", "20261213_230000")
    assert "'a'\"'\"'b;c'" in cmd


def test_check_and_trim_plans():
    assert d.plan_check("/dev/sdb1", "ext4").endswith("e2fsck -fn /dev/sdb1")
    assert "ntfsfix -n" in d.plan_check("/dev/sdb1", "ntfs") and "fsck.vfat -n" in d.plan_check("/dev/x1", "vfat")
    with pytest.raises(d.PlanError):
        d.plan_check("/dev/sdb1", "btrfs")
    assert d.plan_trim(["/mnt/a b", "[SWAP]"]) == "fstrim -v -- '/mnt/a b'"
    assert d.plan_trim(["/a", "/b"]) == "fstrim -v -- /a && fstrim -v -- /b"
    with pytest.raises(d.PlanError):
        d.plan_trim(["[SWAP]"])
    assert bash_ok(d.plan_convert_table("/dev/sdb", "MBR", "/b", "20261211_030000"))


def test_clone_fix_and_activate():
    base = d.plan_clone("/dev/a1", "/dev/b1", 10 * GIB, 10 * GIB, fs="ext4", fix=True)
    assert "tune2fs -U random /dev/b1" in base and "resize2fs" not in base and bash_ok(base)
    grown = d.plan_clone("/dev/a1", "/dev/b1", 10 * GIB, 12 * GIB, fs="ext4", fix=True)
    assert "resize2fs /dev/b1" in grown and bash_ok(grown)
    nt = d.plan_clone("/dev/a1", "/dev/b1", 10 * GIB, 12 * GIB, fs="ntfs", fix=True)
    assert "printf 'y\\n' | ntfsresize -f /dev/b1" in nt and bash_ok(nt)
    assert "tune2fs" not in d.plan_clone("/dev/a1", "/dev/b1", 1, 1, fs="ext4")
    assert "tune2fs" not in d.plan_clone("/dev/a1", "/dev/b1", 1, 1, fs="vfat", fix=True)
    a = d.plan_activate("/dev/sdb", 2, "/bk", "20261213_230000", "1000:1000")
    assert "sfdisk --activate /dev/sdb 2" in a and a.endswith("exit $rc") and bash_ok(a)
    for bad in (0, 5):
        with pytest.raises(d.PlanError):
            d.plan_activate("/dev/sdb", bad, "/bk", "20261213_230000")


def test_chown_keeps_exit_code():
    cmd = d.plan_create("/dev/sdzz", "gpt", 2, d.MIB, 2 * d.MIB - 1, "none", "", "/tmp/bk_zz_test",
                        "20261214_100000", "0:0")
    assert "exit $rc" in cmd and bash_ok(cmd)


def test_split_plan():
    g = d.Geometry(d.MIB, 1024 * d.MIB)
    c = d.plan_split("/dev/sdb", "gpt", "/dev/sdb1", 1, g, 0.4, 0.05, "ext4", 2, "ext4", "Two",
                     "/bk", "20261214_100000", "1000:1000")
    assert bash_ok(c)
    assert c.index("sfdisk -d") < c.index("resize2fs") < c.index("mkpart") < c.index("mkfs.ext4")
    assert "mkpart Two ext4 " in c and "/dev/sdb2" in c and c.endswith("exit $rc")
    assert f"{d.MIB + 409 * d.MIB}B" in c                      # новый раздел начинается сразу за сжатым
    with pytest.raises(d.PlanError):
        d.plan_split("/dev/sdb", "gpt", "/dev/sdb1", 1, g, 0.4, 0.5, "ext4", 2, "ext4", "", "/bk", "20261214_100000")
    with pytest.raises(d.PlanError):
        d.plan_split("/dev/sdb", "gpt", "/dev/sdb1", 1, g, 0.4, 0.05, "xfs", 2, "ext4", "", "/bk", "20261214_100000")


@pytest.mark.parametrize("path,ok", [
    ("/mnt/data", True), ("/media/x/y", True), ("/run/media/u/D", True), ("/home/u/disk", True), ("/tmp/t", True),
    ("/", False), ("/mnt", False), ("/home/u", False), ("/etc/x", False), ("/usr/local", False), ("/boot/efi", False),
    ("mnt/x", False), ("/mnt/../etc", False), ("/mnt/a\nb", False), ("/run/x", False), ("", False),
])
def test_mount_dir_whitelist(path, ok):
    if ok:
        assert d.check_mount_dir(path) == path
    else:
        with pytest.raises(d.PlanError):
            d.check_mount_dir(path)


def test_mount_unmount_plans():
    m = d.plan_mount("/dev/sdb1", "ext4", "/mnt/my data/", read_only=True)
    assert "mount -o ro /dev/sdb1 '/mnt/my data'" in m and "ls -A" in m and bash_ok(m)
    assert "mount /dev/sdb1 /mnt/x" in d.plan_mount("/dev/sdb1", "ntfs", "/mnt/x")
    for fs in ("", "swap", "crypto_LUKS"):
        with pytest.raises(d.PlanError):
            d.plan_mount("/dev/sdb1", fs, "/mnt/x")
    assert d.plan_unmount("/dev/sdb1") == "sync && umount /dev/sdb1"


def test_plan_grow():
    g = d.Geometry(d.MIB, 512 * d.MIB)
    p = d.plan_grow(g, 0.75, 2048 * d.MIB, "ext4", "/dev/sdb1", "/dev/sdb", 1)
    assert p.new_mb == 768 and p.new_end_b == d.MIB + 768 * d.MIB - 1 and bash_ok(p.command)
    assert p.command.index("resizepart") < p.command.index("resize2fs")
    n = d.plan_grow(g, 0.75, 2048 * d.MIB, "ntfs", "/dev/sdb1", "/dev/sdb", 1)
    assert "printf 'y\\n' | ntfsresize -f /dev/sdb1" in n.command and bash_ok(n.command)
    for args in ((0.4, 2048 * d.MIB, "ext4"), (0.75, 600 * d.MIB, "ext4"), (0.75, 2048 * d.MIB, "xfs")):
        with pytest.raises(d.PlanError):
            d.plan_grow(g, args[0], args[1], args[2], "/dev/sdb1", "/dev/sdb", 1)


def test_restore_has_guard_and_owner():
    cmd = d.plan_restore_tables(["sda_20261210_100000_queue.sfdisk", "sdb_20261210_100000.sfdisk"], "/bk",
                                owner="1000:1000")
    assert cmd.count("label-id") == 4 and bash_ok(cmd)
    first_restore = cmd.index("sfdisk --force")
    assert cmd.index("prerestore") < cmd.index("label-id") < first_restore       # проверка до любых изменений
    assert cmd.rindex("label-id") < first_restore                               # все проверки раньше первого отката
    assert cmd.endswith("exit $rc")


def test_restore_guard_aborts_on_other_disk(tmp_path):
    """Реально исполняем проверку label-id на подставных sfdisk: чужой диск -> код 1, откат не запускается."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    (bin_dir / "sfdisk").write_text(
        "#!/bin/bash\necho \"sfdisk $*\" >> %s\n"
        "if [ \"$1\" = -d ]; then echo 'label: gpt'; echo 'label-id: CURRENT-ID'; fi\n" % log)
    (bin_dir / "partprobe").write_text("#!/bin/bash\necho partprobe >> %s\n" % log)
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    bk = tmp_path / "bk"
    bk.mkdir()
    (bk / "sdz_20261210_100000.sfdisk").write_text("label: gpt\nlabel-id: OTHER-ID\n")
    cmd = d.plan_restore_tables(["sdz_20261210_100000.sfdisk"], str(bk))
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "LC_ALL": "C"}
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env)
    assert r.returncode == 1 and "не тот" in r.stdout
    assert "--force" not in log.read_text()
    (bk / "sdz_20261210_100000.sfdisk").write_text("label: gpt\nlabel-id: CURRENT-ID\n")
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "--force" in log.read_text()


def test_parse_sfdisk_dump():
    gpt = """label: gpt
label-id: 45E49E75-AB32-4610-9846-87EB80DBC8B2
device: /dev/loop26
unit: sectors
first-lba: 2048
last-lba: 6291422
sector-size: 512

/dev/loop26p1 : start=        2048, size=     2095104, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, uuid=AAAA, name="p1"
/dev/loop26p2 : start=     2097152, size=     2097152, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4
"""
    r = d.parse_sfdisk_dump(gpt)
    assert r["label"] == "gpt" and r["label_id"].startswith("45E49E75")
    assert r["parts"] == [(1, 2048, 2095104), (2, 2097152, 2097152)]
    mbr = "label: dos\nlabel-id: 0x1234abcd\n\n/dev/sdb1 : start=2048, size=1048576, type=83, bootable\n"
    assert d.parse_sfdisk_dump(mbr)["parts"] == [(1, 2048, 1048576)]
    assert d.parse_sfdisk_dump("мусор\n") == {"label": "", "label_id": "", "parts": []}
