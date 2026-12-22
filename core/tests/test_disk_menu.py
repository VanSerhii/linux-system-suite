"""Меню раздела: только то, что реально сработает (флешки без таблицы, только чтение, нет программ)."""
from app import diskops
from core.disk_model import Disk, Part

MIB = 1024 ** 2
ALL = lambda _t: True      # noqa: E731
NONE = lambda _t: False    # noqa: E731


def stick_whole(fs="vfat", mounts=()):
    p = Part("/dev/sdb", "sdb", 0, 0, 8 * 1024 ** 3, fstype=fs, label="S", mounts=list(mounts), whole=True)
    return Disk("/dev/sdb", "sdb", "Flash", 8 * 1024 ** 3, pttype="", removable=True, usb=True, parts=[p]), p


def stick_gpt():
    p = Part("/dev/sdc1", "sdc1", 1, MIB, 4 * 1024 ** 3, fstype="exfat", label="S")
    return Disk("/dev/sdc", "sdc", "Flash", 8 * 1024 ** 3, pttype="gpt", removable=True, usb=True, parts=[p]), p


def test_whole_disk_stick_offers_only_working_actions():
    d, p = stick_whole()
    ops = diskops.available_ops(d, p, [d], have=ALL)
    assert {"op_format", "op_wipe", "op_label", "op_mount", "op_browse", "op_check"} <= ops
    for bad in ("op_resize", "op_split", "op_merge", "op_move", "op_delete", "op_hide", "op_active", "op_convert", "op_clone", "op_trim"):
        assert bad not in ops


def test_partitioned_stick_has_no_trim_and_has_delete():
    d, p = stick_gpt()
    ops = diskops.available_ops(d, p, [d], have=ALL)
    assert "op_delete" in ops and "op_trim" not in ops
    assert not ({"op_convert", "op_usbwipe", "bk_img_clone"} & ops)       # операции над диском целиком - не в меню раздела


def test_missing_tools_hide_items():
    d, p = stick_whole()
    ops = diskops.available_ops(d, p, [d], have=NONE)
    assert "op_format" not in ops and "op_label" not in ops and "op_check" not in ops


def test_readonly_stick_cannot_be_changed():
    d, p = stick_whole()
    d.readonly = True
    ops = diskops.available_ops(d, p, [d], have=ALL)
    assert not ({"op_format", "op_wipe", "op_label"} & ops) and "op_mount" in ops


def test_unformatted_partition_cannot_be_mounted_or_checked():
    d, p = stick_gpt()
    p.fstype = ""
    ops = diskops.available_ops(d, p, [d], have=ALL)
    assert not ({"op_mount", "op_browse", "op_check", "op_label"} & ops)


def test_disk_convert_only_with_table():
    d, _ = stick_whole()
    assert not diskops.disk_can_convert(d, have=ALL)
    d2, _ = stick_gpt()
    assert diskops.disk_can_convert(d2, have=ALL)


def test_bootable_stick_detected():
    from core.bootusb import boot_reason
    big = Part("/dev/sdb1", "sdb1", 1, MIB, 55 * 1024 ** 3, fstype="exfat", label="PRISMBOOT")
    efi = Part("/dev/sdb2", "sdb2", 2, 56 * 1024 ** 3, 1300 * MIB, fstype="vfat", label="PRISMEFI")
    d = Disk("/dev/sdb", "sdb", "Flash", 57 * 1024 ** 3, pttype="dos", removable=True, usb=True, parts=[big, efi])
    assert boot_reason(d)
    v = Disk("/dev/sdb", "sdb", "F", 8 * 1024 ** 3, pttype="gpt", usb=True, removable=True,
             parts=[big, Part("/dev/sdb2", "sdb2", 2, 9 * 1024 ** 3, 32 * MIB, fstype="vfat", label="VTOYEFI")])
    assert boot_reason(v) == "ventoy"
    plain = Disk("/dev/sdc", "sdc", "F", 8 * 1024 ** 3, pttype="dos", usb=True, removable=True,
                 parts=[Part("/dev/sdc1", "sdc1", 1, MIB, 8 * 1024 ** 3 - 2 * MIB, fstype="exfat", label="DATA")])
    assert boot_reason(plain) == ""
    internal = Disk("/dev/sda", "sda", "SSD", 224 * 1024 ** 3, pttype="gpt", parts=[big, efi])
    assert boot_reason(internal) == ""


def test_manual_snapshot_skips_removable_and_tolerates_failures():
    from core.disk_logic import plan_snapshot
    d, _ = stick_gpt()
    internal = Disk("/dev/sda", "sda", "SSD", 224 * 1024 ** 3, pttype="gpt")
    cmd = diskops.build_manual_snapshot([internal, d], "/bk", "20261222_170000")
    assert "/dev/sda" in cmd and "/dev/sdc" not in cmd and "rm -f" in cmd
    assert "rm -f" not in plan_snapshot(["sda"], "/bk", "20261222_170000")
    try:
        diskops.build_manual_snapshot([d], "/bk", "20261222_170000")
        assert False
    except Exception as e:      # noqa: BLE001
        assert str(e) == "nodisks"


def test_external_hdd_is_not_taken_for_bootable_stick():
    from core.bootusb import boot_reason
    data = Part("/dev/sdb1", "sdb1", 1, MIB, 900 * 1024 ** 3, fstype="ntfs", label="BOOT_BACKUP", partflags="0x80")
    esp = Part("/dev/sdb2", "sdb2", 2, 901 * 1024 ** 3, 200 * MIB, fstype="vfat", parttype="EFI System")
    hdd = Disk("/dev/sdb", "sdb", "My Passport", 931 * 1024 ** 3, pttype="gpt", usb=True, removable=False,
               rotational=True, parts=[data, esp])
    assert boot_reason(hdd) == ""
    big_ssd = Disk("/dev/sdb", "sdb", "X", 931 * 1024 ** 3, pttype="gpt", usb=True, parts=[data, esp])
    assert boot_reason(big_ssd) == ""
    assert "op_delete" in diskops.available_ops(hdd, data, [hdd], have=ALL)
    ventoy = Disk("/dev/sdb", "sdb", "H", 931 * 1024 ** 3, pttype="gpt", usb=True, rotational=True,
                  parts=[data, Part("/dev/sdb2", "sdb2", 2, 902 * 1024 ** 3, 32 * MIB, fstype="vfat", label="VTOYEFI")])
    assert boot_reason(ventoy) == "ventoy"


def test_usb_factory_reset_plan_and_availability(tmp_path):
    import subprocess
    from core.disk_logic import plan_factory_reset
    d, p = stick_gpt()
    assert diskops.usbwipe_ok(d, have=ALL)
    sysp = Part("/dev/sda3", "sda3", 3, MIB, 40 * 1024 ** 3, fstype="ext4", mounts=["/"])
    internal = Disk("/dev/sda", "sda", "SSD", 224 * 1024 ** 3, pttype="gpt", parts=[sysp])
    assert not diskops.usbwipe_ok(internal, have=ALL)          # на диске работающая система
    other = Disk("/dev/sdd", "sdd", "HDD", 500 * 1024 ** 3, pttype="gpt", parts=[p])
    assert diskops.usbwipe_ok(other, have=ALL)                 # обычный диск без системных разделов можно очистить целиком
    ro = Disk("/dev/sdc", "sdc", "F", 8 * 1024 ** 3, pttype="gpt", usb=True, readonly=True, parts=[p])
    assert not diskops.usbwipe_ok(ro, have=ALL)
    cmd = plan_factory_reset("/dev/sdc", ["/dev/sdc1"], 8 * 1024 ** 3, "exfat", "NEW", "/tmp/bk", "20261222_172000", "1000:1000")
    assert "mklabel gpt" in plan_factory_reset("/dev/sdc", [], 8 * 1024 ** 3, "exfat", "N", "/tmp/bk", "20261222_172000", "", "gpt")
    assert "mklabel msdos" in cmd and "/dev/sdc1" in cmd and "mkfs.exfat" in cmd and "usbwipe.sfdisk" in cmd
    assert subprocess.run(["bash", "-n", "-c", cmd]).returncode == 0
    import pytest
    from core.disk_logic import PlanError
    with pytest.raises(PlanError):
        plan_factory_reset("/dev/sdc", [], 1024, "exfat", "N", "/tmp/bk", "20261222_172000")


def test_two_partition_usb_with_small_second_is_bootlike():
    from core.bootusb import boot_reason
    big = Part("/dev/sdb1", "sdb1", 1, MIB, 55 * 1024 ** 3, fstype="exfat", label="PRISMBOOT")
    small = Part("/dev/sdb2", "sdb2", 2, 56 * 1024 ** 3, 1300 * MIB, fstype="ext4", label="X")
    d = Disk("/dev/sdb", "sdb", "F", 57 * 1024 ** 3, pttype="dos", usb=True, parts=[big, small])
    assert boot_reason(d)


def test_fat32_is_named_and_formatted_as_fat32():
    from core.disk_logic import plan_format
    assert diskops.fs_title("vfat") == "FAT32 (vfat)" and diskops.fs_title("exfat") == "exfat"
    assert "mkfs.vfat -F 32" in plan_format("/dev/sdb1", "vfat", "X")


def test_disk_kind_and_flash_reporting_rotational():
    from core.bootusb import boot_reason, disk_kind
    big = Part("/dev/sdb1", "sdb1", 1, MIB, 55 * 1024 ** 3, fstype="exfat", label="PRISMBOOT")
    small = Part("/dev/sdb2", "sdb2", 2, 56 * 1024 ** 3, 1300 * MIB, fstype="vfat")
    # флешки нередко сообщают rotational=1: съёмность важнее
    stick = Disk("/dev/sdb", "sdb", "SanDisk", 57 * 1024 ** 3, pttype="dos", usb=True, removable=True, rotational=True,
                 parts=[big, small])
    assert boot_reason(stick) and disk_kind(stick) == "boot"
    hdd = Disk("/dev/sdb", "sdb", "Passport", 57 * 1024 ** 3, pttype="dos", usb=True, rotational=True, parts=[big, small])
    assert disk_kind(hdd) == "external"
    plain = Disk("/dev/sdc", "sdc", "F", 8 * 1024 ** 3, pttype="dos", usb=True, removable=True, parts=[big])
    assert disk_kind(plain) == "stick"
    assert disk_kind(Disk("/dev/sda", "sda", "SSD", 1, pttype="gpt")) == "internal"


def test_esp_can_be_deleted_but_root_cannot():
    from core.disk_logic import PlanError
    import pytest
    esp = Part("/dev/sda1", "sda1", 1, MIB, 100 * MIB, fstype="vfat", parttype="EFI System", mounts=["/boot/efi"])
    root = Part("/dev/sda3", "sda3", 3, 200 * MIB, 40 * 1024 ** 3, fstype="ext4", mounts=["/"])
    d = Disk("/dev/sda", "sda", "SSD", 224 * 1024 ** 3, pttype="gpt", parts=[esp, root])
    assert esp.is_esp and not root.is_esp
    assert "op_delete" in diskops.available_ops(d, esp, [d], have=ALL)
    assert "op_format" not in diskops.available_ops(d, esp, [d], have=ALL)      # форматировать/стирать ESP по-прежнему нельзя
    assert "op_delete" not in diskops.available_ops(d, root, [d], have=ALL)
    assert "sfdisk -d" in diskops.build_delete(d, esp, "/bk", "20261222_180000", "1:1")
    with pytest.raises(PlanError):
        diskops.build_delete(d, root, "/bk", "20261222_180000", "1:1")


def test_fat_probe_parsing():
    from core.disk_logic import parse_min_size, probe_min_script
    assert parse_min_size("vfat", ["FAT: fat32", "Min size: 123456789", "Max size: 9"]) == 123456789
    assert parse_min_size("exfat", ["REFORMAT"]) == 0
    assert probe_min_script("exfat", "/dev/x", True) == "echo REFORMAT"


def test_mounted_fat_needs_unmount_before_fatresize_probe():
    d, p = stick_gpt()
    p.fstype, p.mounts = "vfat", ["/run/media/u/USB"]
    assert diskops.needs_unmount_for_probe(p) and diskops.needs_unmount_for_probe(p, d) in (True, False)
    p.mounts = []
    assert not diskops.needs_unmount_for_probe(p, d)
    p.fstype, p.mounts = "ntfs", ["/mnt/x"]
    assert diskops.needs_unmount_for_probe(p, d)


def test_flash_fat_resize_modes():
    d1, p1 = stick_gpt()
    p1.fstype = "exfat"
    assert diskops.resize_mode(d1, p1, have=ALL) == "reformat"          # без программы изменения: пересоздание с копией файлов
    p1.fstype = "vfat"
    assert diskops.resize_mode(d1, p1, have=ALL) == "inplace"           # есть fatresize (сжатие)
    assert diskops.resize_mode(d1, p1, have=lambda t: t != "fatresize") == "reformat"
    hd = Disk("/dev/sdd", "sdd", "HDD", 500 * 1024 ** 3, pttype="gpt", parts=[p1])
    assert diskops.resize_mode(hd, p1, have=lambda t: t != "fatresize") is None


def test_fat_grow_and_merge_rebuild_with_copy_back():
    import subprocess
    from core.disk_logic import plan_grow, plan_merge, plan_shrink, Geometry
    g = Geometry(MIB, 4 * 1024 ** 3)
    for c in (plan_grow(g, 6.0, 16 * 1024 ** 3, "vfat", "/dev/sdc1", "/dev/sdc", 1, False, "S").command,
              plan_grow(g, 6.0, 16 * 1024 ** 3, "exfat", "/dev/sdc1", "/dev/sdc", 1, True, "S").command,
              plan_shrink(g, 2.0, 0.1, "exfat", "/dev/sdc1", "/dev/sdc", 1, True, "S").command):
        assert subprocess.run(["bash", "-n", "-c", c]).returncode == 0 and "fatresize" not in c
        # копия делается ДО изменения таблицы, возврат - после создания ФС
        assert c.index("cp -rT") < c.index("resizepart") < c.index("mkfs.") < c.rindex("cp -rT")
        assert "Диск не изменён" in c and "сохранена в $tmp/data" in c
    fat = plan_shrink(g, 2.0, 0.1, "vfat", "/dev/sdc1", "/dev/sdc", 1)
    assert "fatresize -s " in fat.command and "mktemp" not in fat.command            # сжатие FAT с fatresize - на месте
    g2 = Geometry(MIB + 4 * 1024 ** 3, 2 * 1024 ** 3)
    keep = plan_merge(g, g2, "vfat", "/dev/sdc1", "/dev/sdc2", "/dev/sdc", 1, 2, keep_second=True, folder="VOLUME", sec_fs="vfat").command
    assert subprocess.run(["bash", "-n", "-c", keep]).returncode == 0
    assert "-o ro,iocharset=utf8 /dev/sdc2" in keep and "VOLUME" in keep and "parted -s /dev/sdc rm 2" in keep
    assert keep.index("src2") < keep.index("parted -s /dev/sdc rm 2") < keep.index("mkfs.vfat")
    plain = plan_merge(g, g2, "vfat", "/dev/sdc1", "/dev/sdc2", "/dev/sdc", 1, 2).command
    assert "/dev/sdc2 \"$tmp/src2\"" not in plain and "rm 2" in plain and "mkfs.vfat" in plain


def test_merge_ext_keep_second_still_works():
    import subprocess
    from core.disk_logic import plan_merge, Geometry
    g1, g2 = Geometry(MIB, 8 * 1024 ** 3), Geometry(MIB + 8 * 1024 ** 3, 6 * 1024 ** 3)
    c = plan_merge(g1, g2, "ext4", "/dev/sdb1", "/dev/sdb2", "/dev/sdb", 1, 2, keep_second=True, folder="V").command
    assert subprocess.run(["bash", "-n", "-c", c]).returncode == 0 and "resize2fs" in c
