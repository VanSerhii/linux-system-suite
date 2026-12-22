import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sys_logic as s

NVME = """Temperature:                        38 Celsius
Available Spare:                    100%
Percentage Used:                    3%
"""
SATA = """ID# ATTRIBUTE_NAME          FLAG     VALUE WORST THRESH TYPE      UPDATED  WHEN_FAILED RAW_VALUE
  5 Reallocated_Sector_Ct   0x0033   100   100   010    Pre-fail  Always       -       0
177 Wear_Leveling_Count     0x0013   097   097   000    Pre-fail  Always       -       45
190 Airflow_Temperature_Cel 0x0032   071   062   000    Old_age   Always       -       29
194 Temperature_Celsius     0x0022   064   040   000    Old_age   Always       -       36 (Min/Max 20/45)
"""


def test_smart_nvme():
    assert s.parse_smart(NVME) == (38, 97)


def test_smart_sata_uses_raw_temp_and_normalized_wear():
    assert s.parse_smart(SATA) == (36, 97)     # не 64 (VALUE) и не 29 (Airflow)


def test_smart_empty():
    assert s.parse_smart("") == (None, None)


INSTALLED = ["linux-image-6.8.0-4-generic", "linux-image-6.8.0-45-generic", "linux-image-6.8.0-50-generic",
             "linux-headers-6.8.0-45", "linux-headers-6.8.0-45-generic", "linux-image-generic",
             "linux-image-generic-hwe-22.04", "linux-firmware", "bash"]


def test_kernel_info_and_meta():
    assert s.kernel_info("linux-image-6.8.0-45-generic") == ("6.8.0-45", "generic")
    assert s.kernel_info("linux-headers-6.8.0-45") == ("6.8.0-45", "")
    assert s.kernel_info("linux-image-generic") is None
    assert s.kernel_info("linux-image-generic-hwe-22.04") is None


def test_active_is_exact_not_substring():
    st = dict(s.classify_kernels(INSTALLED, "6.8.0-45-generic"))
    assert st["linux-image-6.8.0-45-generic"] == "active"
    assert st["linux-headers-6.8.0-45"] == "active"
    assert st["linux-image-6.8.0-4-generic"] == "old"        # 6.8.0-4 не «внутри» 6.8.0-45
    assert st["linux-image-6.8.0-50-generic"] == "newest"
    assert st["linux-image-generic"] == "meta" and st["linux-image-generic-hwe-22.04"] == "meta"
    assert st["bash"] == "other" and st["linux-firmware"] == "meta"


def test_purge_only_kernels():
    assert s.purge_command(["linux-image-6.8.0-4-generic"])[:3] == ["apt-get", "purge", "-y"]
    for bad in ("linux-image-generic", "bash", "linux-image-generic-hwe-22.04"):
        with pytest.raises(ValueError):
            s.purge_command([bad])


@pytest.mark.parametrize("name,ok", [
    ("ubuntu.sources", False), ("ubuntu.list", False), ("../passwd", False),
    ("a/b.list", False), ("deadsnakes-ubuntu-ppa-jammy.list", True),
    ("google-chrome.sources", True), ("notes.txt", False), (".hidden.list", False),
])
def test_sources(name, ok):
    assert s.is_removable_source(name) is ok
    if ok:
        assert s.source_remove_command(name)[-1] == "/etc/apt/sources.list.d/" + name
    else:
        with pytest.raises(ValueError):
            s.source_remove_command(name)


def test_leftover_whole_word(tmp_path):
    for n in ("vlc", "vlc-qt", "gimp", "cvlcache", "VLC", "myvlcthing", "go"):
        (tmp_path / n).mkdir()
    got = [os.path.basename(p) for p in s.find_leftovers("org.videolan.vlc", [str(tmp_path)])]
    assert sorted(got) == ["VLC", "vlc", "vlc-qt"]          # не cvlcache и не myvlcthing
    assert s.find_leftovers("a.go", [str(tmp_path)]) == []   # слишком короткое имя


def test_safe_targets_reject_outside_and_symlink_escape(tmp_path):
    base = tmp_path / "cfg"; base.mkdir()
    (base / "vlc").mkdir()
    outside = tmp_path / "secret"; outside.mkdir()
    (base / "link").symlink_to(outside)
    ok = s.safe_leftover_targets([str(base / "vlc"), str(base / "link"),
                                  str(outside), str(base / ".." / "secret")], [str(base)])
    assert ok == [str(base / "vlc"), str(base / "link")]
    # ссылка сама внутри base: удаляться будет ссылка, а не целевая папка (os.remove на ссылке)
    assert os.path.islink(base / "link")


def test_kill_command():
    assert s.kill_command("1234", own_pid=99) == ["kill", "-TERM", "1234"]
    for bad in ("1", "0", "-5", "abc", None, "99"):
        with pytest.raises(ValueError):
            s.kill_command(bad, own_pid=99)
