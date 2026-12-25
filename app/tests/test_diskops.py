import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core.disk_logic import PlanError, parse_min_size, probe_min_script, MIB, GIB
from core.disk_model import Disk, Part
from app import diskops


def mk(num, start_mib, size_mib, fs="ext4", mounts=None):
    return Part(path=f"/dev/sdx{num}", name=f"sdx{num}", num=num, start_b=start_mib * MIB,
                size_b=size_mib * MIB, fstype=fs, mounts=mounts or [])


def disk(parts, pt="gpt"):
    return Disk(path="/dev/sdx", name="sdx", model="T", size_b=10 * GIB, pttype=pt, parts=parts)


def test_parse_min_ext_and_ntfs():
    out = ["resize2fs 1.47.2", "Estimated minimum size of the filesystem: 18253", "Block size:               4096"]
    assert parse_min_size("ext4", out) == 18253 * 4096
    assert parse_min_size("ntfs", ["You might resize at 28590080 bytes or 29 MB (freeing 1045 MB)."]) == 28590080
    with pytest.raises(PlanError):
        parse_min_size("ext4", ["ошибка"])
    with pytest.raises(PlanError):
        parse_min_size("ntfs", ["volume is mounted"])


def test_probe_script_quotes_and_rejects():
    assert "resize2fs -P '/dev/a b'" in probe_min_script("ext4", "/dev/a b")
    with pytest.raises(PlanError):
        probe_min_script("exfat", "/dev/x")


def test_system_partition_refused():
    d = disk([mk(1, 1, 500, mounts=["/"]), mk(2, 501, 500)])
    with pytest.raises(PlanError):
        diskops.check_shrink(d, d.parts[0])
    with pytest.raises(PlanError):
        diskops.check_merge(d, d.parts[0])
    a, b = mk(1, 1, 500), mk(2, 501, 500, mounts=["/home"])
    with pytest.raises(PlanError):
        diskops.check_merge(disk([a, b]), a)               # поглощаемый раздел системный


def test_unsupported_table_and_fs():
    p = mk(1, 1, 500)
    with pytest.raises(PlanError):
        diskops.check_shrink(disk([p], pt=""), p)
    with pytest.raises(PlanError):
        diskops.check_shrink(disk([mk(1, 1, 500, fs="vfat")], pt="gpt"), mk(1, 1, 500, fs="vfat"))


def test_shrink_bounds_and_plan():
    p = mk(1, 1, 1536)
    d = disk([p])
    lines = ["Estimated minimum size of the filesystem: 18253", "Block size: 4096"]
    lo, hi = diskops.shrink_bounds(p, lines)
    assert 0.1 < lo < 0.3 and abs(hi - (1536 - 1) / 1024) < 1e-9
    plan = diskops.build_shrink(d, p, 1.0, lo)
    assert plan.new_mb == 1024 and "resize2fs /dev/sdx1 1024M" in plan.command
    with pytest.raises(PlanError):
        diskops.build_shrink(d, p, 0.01, lo)       # меньше минимума


def test_shrink_bounds_no_room():
    p = mk(1, 1, 100)
    with pytest.raises(PlanError):
        diskops.shrink_bounds(p, ["Estimated minimum size of the filesystem: 25600", "Block size: 4096"])


def test_merge_picks_next_and_builds():
    a, b, c = mk(1, 1, 500), mk(2, 501, 500), mk(3, 1001, 500)
    d = disk([c, a, b])                                   # порядок в списке не важен
    sec, plan = diskops.build_merge(d, a)
    assert sec.num == 2 and "rm 2" in plan.command and "resizepart 1" in plan.command
    with pytest.raises(PlanError):
        diskops.check_merge(d, c)                          # после последнего ничего нет


def test_merge_absorbs_free_gap():
    a, c = mk(1, 1, 500), mk(3, 2001, 500)                # между ними 1500 МиБ свободного места
    sec, plan = diskops.build_merge(disk([a, c]), a)
    assert sec.num == 3 and diskops.merge_gap(a, c) == 1500 * MIB
    assert f"resizepart 1 {c.end_b}B" in plan.command


def test_merge_takes_nearest_even_with_gaps():
    a, b, c = mk(1, 1, 100), mk(2, 500, 100), mk(3, 900, 100)
    sec, _ = diskops.build_merge(disk([a, b, c]), a)
    assert sec.num == 2                                    # не перепрыгиваем через раздел 2


def test_merge_refuses_mbr_logical():
    a, b = mk(5, 1, 100), mk(6, 101, 100)
    with pytest.raises(PlanError):
        diskops.check_merge(disk([a, b], pt="dos"), a)


def test_missing_tools():
    assert diskops.missing_tools("shrink", "ntfs", have=lambda t: t != "ntfsresize") == ["ntfsresize"]
    assert diskops.missing_tools("shrink", "ext4", have=lambda t: True) == []


def test_ntfs_mounted_needs_unmount():
    assert diskops.needs_unmount_for_probe(mk(1, 1, 500, fs="ntfs", mounts=["/run/media/u/X"]))
    assert not diskops.needs_unmount_for_probe(mk(1, 1, 500, fs="ntfs"))
    assert not diskops.needs_unmount_for_probe(mk(1, 1, 500, fs="ext4", mounts=["/mnt/x"]))
    assert diskops.unmount_script(mk(1, 1, 500)) == "sync && umount /dev/sdx1"


def test_format_choices_follow_installed_tools():
    assert diskops.format_choices(have=lambda t: t in ("mkfs.ext4", "mkfs.vfat")) == ["ext4", "vfat"]


def test_destructive_refuses_system_partitions():
    sysp = mk(1, 1, 500, mounts=["/boot/efi"], fs="vfat")
    d = disk([sysp])
    for fn in (lambda: diskops.build_format(d, sysp, "ext4", "x"), lambda: diskops.build_wipe(d, sysp),
               lambda: diskops.build_delete(d, sysp, "/b", "20261213_230000", "1:1")):
        with pytest.raises(PlanError):
            fn()


def test_destructive_builds_for_normal_partition():
    p = mk(2, 501, 500)
    d = disk([mk(1, 1, 500), p])
    assert "mkfs.ext4" in diskops.build_format(d, p, "ext4", "Data")
    assert "wipefs" in diskops.build_wipe(d, p)
    c = diskops.build_delete(d, p, "/home/u/b", "20261213_230000", "1000:1000")
    assert "rm 2" in c and "/dev/sdx" in c


def test_delete_refuses_mbr_logical():
    p = mk(5, 1, 100)
    with pytest.raises(PlanError):
        diskops.build_delete(disk([p], pt="dos"), p, "/b", "20261213_230000", "1:1")


def test_hide_options():
    g = disk([mk(1, 1, 100)])
    assert diskops.hide_options(g, g.parts[0]) == ["hide", "show"]
    hidden = mk(1, 1, 100); hidden.partflags = "0x4000000000000000"
    assert diskops.hide_options(disk([hidden]), hidden) == ["hide", "show"]
    m_ntfs = mk(1, 1, 100, fs="ntfs")
    assert diskops.hide_options(disk([m_ntfs], pt="dos"), m_ntfs) == ["hide", "show"]
    m_ext = mk(1, 1, 100)
    with pytest.raises(PlanError):
        diskops.hide_options(disk([m_ext], pt="dos"), m_ext)
    assert "clear:62" in diskops.build_hide(g, g.parts[0], hide=False)
    assert "sgdisk -A 1:set:62" in diskops.build_hide(g, g.parts[0], hide=True)


def test_label_builder_trims():
    assert diskops.build_label(mk(1, 1, 100), "  Data ") == "e2label /dev/sdx1 Data"


def test_free_segments_and_next_number():
    dd = disk([mk(1, 1, 500), mk(3, 2000, 500)])
    segs = diskops.free_segments([dd])
    assert [s.start_b for _d, s in segs][:1] == [501 * MIB] and diskops.next_number(dd) == 2
    full = disk([mk(i, i * 10, 10) for i in range(1, 5)], pt="dos")
    assert diskops.free_segments([full]) == []                # 4 основных - больше нельзя
    with pytest.raises(PlanError):
        diskops.next_number(full)
    ro = disk([mk(1, 1, 500)]); ro.readonly = True
    assert diskops.free_segments([ro]) == []


def test_build_create_full_and_partial():
    dd = disk([mk(1, 1, 500)])
    seg = diskops.free_segments([dd])[0][1]
    full = diskops.build_create(dd, seg, 999, "none", "", "/bk", "20261213_230000", "1:1")
    assert "mkpart primary 525336576B" in full
    part_ = diskops.build_create(dd, seg, 1.0, "ext4", "N", "/bk", "20261213_230000", "1:1")
    assert "mkpart N ext4 525336576B 1599078399B" in part_ and "/dev/sdx2" in part_
    from core.disk_model import Segment
    with pytest.raises(PlanError):
        diskops.build_create(dd, Segment("free", 1, 5, None), 1.0, "none", "", "/bk", "20261213_230000", "1:1")


def test_convert_checks(monkeypatch):
    monkeypatch.setattr(diskops, "_which", lambda t: True)
    g = disk([mk(1, 1, 500)])
    assert diskops.convert_target(g) == "MBR" and diskops.convert_target(disk([], pt="dos")) == "GPT"
    assert "gdisk" in diskops.build_convert(g, "/bk", "20261213_230000")
    busy = disk([mk(1, 1, 500, mounts=["/mnt/x"])])
    with pytest.raises(PlanError):
        diskops.check_convert(busy)
    many = disk([mk(i, i * 10, 10) for i in range(1, 6)])
    with pytest.raises(PlanError):
        diskops.check_convert(many)
    big = disk([mk(1, 1, 500)]); big.size_b = 3 * 1024 ** 4
    with pytest.raises(PlanError):
        diskops.check_convert(big)
    assert "sgdisk -g" in diskops.build_convert(disk([mk(1, 1, 500)], pt="dos"), "/bk", "20261213_230000")


def test_scan_and_trim(monkeypatch):
    monkeypatch.setattr(diskops, "_which", lambda t: True)
    p = mk(1, 1, 100)
    assert "e2fsck -fn" in diskops.build_scan(disk([p]), p)
    m = mk(1, 1, 100, mounts=["/mnt/x"])
    with pytest.raises(PlanError):
        diskops.build_scan(disk([m]), m)
    assert diskops.build_trim(m) == "fstrim -v -- /mnt/x"
    assert diskops.trim_mounts(mk(1, 1, 100, mounts=["[SWAP]"])) == []
    with pytest.raises(PlanError):
        diskops.check_scan(disk([mk(1, 1, 100, fs="btrfs")]), mk(1, 1, 100, fs="btrfs"))


def test_clone_targets_and_build():
    src = mk(1, 1, 500)
    dsk = disk([src, mk(2, 501, 500), mk(3, 1001, 100), mk(4, 1101, 600, mounts=["/home"])])
    got = [p.num for _d, p in diskops.clone_targets([dsk], src)]
    assert got == [2]                       # 3 меньше источника, 4 системный
    with pytest.raises(PlanError):
        diskops.clone_targets([dsk], mk(5, 1, 10, mounts=["/"]))
    assert "tune2fs" in diskops.build_clone(src, dsk.parts[1], True)
    assert diskops.clone_missing_tools(src, dsk.parts[1], True, have=lambda t: t == "e2fsck") == ["tune2fs"]
    assert diskops.clone_missing_tools(src, dsk.parts[1], False) == []


def test_activate_checks(monkeypatch):
    monkeypatch.setattr(diskops, "_which", lambda t: True)
    m = disk([mk(1, 1, 100), mk(2, 101, 100)], pt="dos")
    assert "sfdisk --activate /dev/sdx 2" in diskops.build_activate(m, m.parts[1], "/bk", "20261213_230000", "1:1")
    with pytest.raises(PlanError, match="gpt"):
        diskops.check_activate(disk([mk(1, 1, 100)]), mk(1, 1, 100))
    with pytest.raises(PlanError, match="logic"):
        diskops.check_activate(disk([mk(5, 1, 100)], pt="dos"), mk(5, 1, 100))


def test_split_checks_and_build(monkeypatch):
    monkeypatch.setattr(diskops, "_which", lambda t: True)
    dd = disk([mk(1, 1, 1000)])
    assert diskops.check_split(dd, dd.parts[0]) == 2
    cmd = diskops.build_split(dd, dd.parts[0], 0.4, 0.05, "ext4", "Two", "/bk", "20261214_100000", "1:1")
    assert "resize2fs /dev/sdx1 409M" in cmd and "/dev/sdx2" in cmd and cmd.endswith("exit $rc")
    four = disk([mk(i, i * 100, 90) for i in range(1, 5)], pt="dos")
    with pytest.raises(PlanError):
        diskops.check_split(four, four.parts[0])
    prot = mk(1, 1, 1000, mounts=["/"])
    with pytest.raises(PlanError):
        diskops.check_split(disk([prot]), prot)
    assert diskops.split_missing_tools(dd.parts[0], "none", have=lambda t: True) == []


def test_mount_helpers():
    p = mk(1, 1, 100)
    p.label = "My Disk!"
    assert diskops.suggest_mountdir(p) == "/mnt/My_Disk_"
    assert "mount /dev/sdx1 /mnt/x" in diskops.build_mount(p, "/mnt/x", False)
    with pytest.raises(PlanError):
        diskops.build_mount(mk(1, 1, 100, fs=""), "/mnt/x", False)
    with pytest.raises(PlanError):
        diskops.build_mount(p, "/etc", False)
    m = mk(1, 1, 100, mounts=["/mnt/x"])
    assert diskops.build_unmount(m) == "sync && umount /dev/sdx1"
    with pytest.raises(PlanError, match="protected"):
        diskops.build_unmount(mk(1, 1, 100, mounts=["/"]))
    with pytest.raises(PlanError):
        diskops.build_unmount(p)
    assert diskops.parse_udisks_mount(["Mounted /dev/sdb1 at /run/media/u/My Disk."]) == "/run/media/u/My Disk"
    assert diskops.parse_udisks_mount(["Error"]) == ""


def test_room_and_grow(monkeypatch):
    dd = disk([mk(1, 1, 500), mk(2, 1001, 500)])
    assert diskops.room_after(dd, dd.parts[0]) == 500 * MIB
    assert diskops.room_before(dd, dd.parts[1]) == 500 * MIB
    assert diskops.room_after(dd, dd.parts[1]) > 0                       # хвост диска
    mn, cur, mx = diskops.resize_range(dd, dd.parts[0], 0.1)
    assert (round(mn, 2), round(cur, 3), round(mx, 3)) == (0.1, round(500 / 1024, 3), round(1000 / 1024, 3))
    plan = diskops.build_grow(dd, dd.parts[0], 0.9)
    assert "parted -s /dev/sdx resizepart 1 " in plan.command and "resize2fs /dev/sdx1" in plan.command
    assert plan.command.index("resizepart") < plan.command.index("resize2fs")
    with pytest.raises(PlanError):
        diskops.build_grow(dd, dd.parts[0], 1.2)                         # дальше свободного места
    with pytest.raises(PlanError):
        diskops.build_grow(dd, dd.parts[0], 0.3)                         # это уменьшение
    with pytest.raises(PlanError):
        diskops.build_grow(dd, mk(1, 1, 500, fs="vfat"), 0.9)
    tight = disk([mk(1, 1, 500), mk(2, 501, 500)])
    with pytest.raises(PlanError):
        diskops.build_grow(tight, tight.parts[0], 0.6)


def test_probe_min_gib():
    p = mk(1, 1, 500)
    out = ["Estimated minimum size of the filesystem: 21179", "Block size:               4096"]
    assert abs(diskops.probe_min_gib(p, out) - (21179 * 4096 * 1.05 / 1024 ** 3 + 0.1)) < 1e-6


def test_snapshots_and_restore_builders(tmp_path):
    (tmp_path / "sdx_20261214_105356_queue.sfdisk").write_text("x")
    (tmp_path / "sdx_20261214_105358_create.sfdisk").write_text("x")
    (tmp_path / "junk.txt").write_text("x")
    snaps = diskops.list_snapshots(str(tmp_path))
    assert [s for s, _ in snaps] == ["20261214_105358", "20261214_105356"]
    assert diskops.snapshot_describe(snaps[1][1]) == "sdx (queue)"
    assert diskops.pretty_stamp("20261214_105356") == "14.12.2026 10:53:56"
    assert diskops.list_snapshots(str(tmp_path / "нет")) == []
    dd = disk([mk(1, 1, 100)])
    cmd = diskops.build_restore(["sdx_20261214_105356_queue.sfdisk"], [dd], "/bk", "1:1")
    assert "sfdisk --force /dev/sdx" in cmd
    with pytest.raises(PlanError, match="nodisk:sdy"):
        diskops.build_restore(["sdy_20261214_105356.sfdisk"], [dd], "/bk")
    busy = disk([mk(1, 1, 100, mounts=["/mnt/x"])])
    with pytest.raises(PlanError, match="busy:sdx"):
        diskops.build_restore(["sdx_20261214_105356.sfdisk"], [busy], "/bk")
    snap = diskops.build_manual_snapshot([dd, disk([], pt="")], "/bk", "20261214_105356", "1:1")
    assert "sfdisk -d /dev/sdx" in snap and snap.count("sfdisk -d") == 1 and snap.endswith("exit $rc")
    with pytest.raises(PlanError, match="nodisks"):
        diskops.build_manual_snapshot([disk([], pt="")], "/bk", "20261214_105356")


def test_snapshot_preview_and_delete_set(tmp_path):
    dump = ("label: gpt\nlabel-id: X\n\n/dev/sdx1 : start=2048, size=%d, type=Y\n"
            "/dev/sdx2 : start=%d, size=%d, type=Y\n")
    sec = MIB // 512
    (tmp_path / "sdx_20261214_105356_queue.sfdisk").write_text(dump % (500 * sec, 502 * sec, 300 * sec))
    now = disk([mk(1, 1, 500)])
    (_dev, nw, af, same), = diskops.snapshot_preview(str(tmp_path), ["sdx_20261214_105356_queue.sfdisk"], [now])
    assert nw[0] == "gpt" and nw[1] == [("sdx1", 500 * MIB)]
    assert af[1] == [("sdx1", 500 * MIB), ("sdx2", 300 * MIB)] and same is False
    now2 = disk([mk(1, 1, 500), mk(2, 502, 300)])
    (_d, _n, _a, same2), = diskops.snapshot_preview(str(tmp_path), ["sdx_20261214_105356_queue.sfdisk"], [now2])
    assert same2 is True                                                    # старт 2048 сектора = 1 МиБ
    (_d, nw3, _a, same3), = diskops.snapshot_preview(str(tmp_path), ["sdx_20261214_105356_queue.sfdisk"], [])
    assert nw3 is None and same3 is False
    (tmp_path / "keep.txt").write_text("x")
    n = diskops.delete_snapshot_set(str(tmp_path), ["sdx_20261214_105356_queue.sfdisk", "keep.txt", "../x.sfdisk"])
    assert n == 1 and (tmp_path / "keep.txt").exists()


@pytest.mark.parametrize("fs", ["apfs", "hfsplus"])
def test_macos_partitions_cannot_be_resized_merged_cloned(fs):
    a, b = mk(1, 1, 500, fs=fs), mk(2, 501, 500, fs="ext4")
    d = disk([a, b])
    for call in (lambda: diskops.check_shrink(d, a), lambda: diskops.check_merge(d, a),
                 lambda: diskops.build_grow(d, a, 1.0), lambda: diskops.clone_targets([d], a)):
        with pytest.raises(PlanError) as e:
            call()
        assert "macOS" in str(e.value)


def test_fallback_icons_cover_legacy_names():
    """Все старые имена значков, на которые опирается программа, есть среди запасных (в новых темах их нет)."""
    import os
    import re
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    have = set(os.listdir(os.path.join(root, "icons", "hicolor", "scalable", "apps")))
    used = set()
    for f in os.listdir(root):
        if f.endswith(".py"):
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                used |= set(re.findall(r'"((?:emblem-[a-z]+|speedometer|utilities-system-monitor)-symbolic)"', fh.read()))
    with open(os.path.join(os.path.dirname(root), "core", "wizard.py"), encoding="utf-8") as fh:
        used |= set(re.findall(r'"((?:emblem-[a-z]+|speedometer)-symbolic)"', fh.read()))
    assert used and all(n + ".svg" in have for n in used), sorted(n for n in used if n + ".svg" not in have)
