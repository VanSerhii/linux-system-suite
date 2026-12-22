import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import analyze_logic as al  # noqa: E402
from core import friendly as fr  # noqa: E402

MB, GB = 1024 ** 2, 1024 ** 3


def test_part_kind():
    assert fr.part_kind("ntfs", 864 * MB) == "service"
    assert fr.part_kind("ntfs", 534 * GB) == "win"
    assert fr.part_kind("vfat", 512 * MB) == "efi" and fr.part_kind("vfat", 32 * GB) == "fat"
    assert fr.part_kind("ext4", 4 * GB) == "linux" and fr.part_kind("ext4", 139 * GB, system=True) == "system"
    assert fr.part_kind("apfs", 149 * GB, macos=True) == "mac" and fr.part_kind("crypto_LUKS", GB) == "other"


def test_folder_badge(tmp_path):
    home = tmp_path / "h"
    (home / ".cache").mkdir(parents=True)
    (home / ".config").mkdir()
    (home / "Docs").mkdir()
    assert fr.folder_badge(str(home / ".cache"), ".cache", True, True) == ("cache", True)
    assert fr.folder_badge(str(home / ".config"), ".config", True, True) == ("config", True)
    assert fr.folder_badge(str(home / "Docs"), "Docs", True, True) == ("", True)
    assert fr.folder_badge("/usr", "usr", True, False) == ("system", False)
    assert fr.folder_badge("/etc", "etc", True, False) == ("system", False)


def test_top_level_of_root_refused():
    assert al.delete_refusal("/etc") == "system"
    assert al.delete_refusal("/swap.img") in ("system", "missing")
