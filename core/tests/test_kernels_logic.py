import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import kernels_logic as K  # noqa: E402

DPKG = "\n".join([
    "linux-image-6.8.0-31-generic\t13000\tii ", "linux-modules-6.8.0-31-generic\t90000\tii ",
    "linux-headers-6.8.0-31\t10000\tii ", "linux-headers-6.8.0-31-generic\t20000\tii ",
    "linux-image-6.8.0-45-generic\t13000\tii ", "linux-modules-6.8.0-45-generic\t90000\tii ",
    "linux-image-6.8.0-50-generic\t13000\tii ", "linux-image-generic\t20\tii ",
    "linux-image-6.8.0-20-generic\t13000\trc ", "linux-libc-dev\t7810\tii ", "linux-kernel-headers\t\tun "])


def test_collect_statuses_sizes_order():
    ks = K.collect_kernels(DPKG, "6.8.0-45-generic")
    assert [k.version for k in ks] == ["6.8.0-50", "6.8.0-45", "6.8.0-31"]
    assert [k.status for k in ks] == ["newest", "active", "old"]
    old = ks[2]
    assert len(old.pkgs) == 4 and old.size == (13000 + 90000 + 10000 + 20000) * 1024 and old.flavors == ["generic"]
    assert all(k.version != "6.8.0-20" for k in ks)            # удалённое (rc) не показываем


def test_purge_script_only_old():
    ks = K.collect_kernels(DPKG, "6.8.0-45-generic")
    s = K.purge_script([ks[2]])
    assert "apt-get purge -y" in s and "linux-image-6.8.0-31-generic" in s and "6.8.0-45" not in s
    with pytest.raises(ValueError):
        K.purge_script([ks[1]])
    with pytest.raises(ValueError):
        K.purge_script([ks[0]])
    with pytest.raises(ValueError):
        K.purge_script([])


def test_extra_removals():
    ks = K.collect_kernels(DPKG, "6.8.0-45-generic")
    assert K.extra_removals(ks[2].pkgs, [ks[2]]) == []
    assert K.extra_removals(ks[2].pkgs + ["linux-generic"], [ks[2]]) == ["linux-generic"]


def test_parse_sources():
    ppa = K.parse_source("x.list", "# c\ndeb [arch=amd64] https://ppa.launchpadcontent.net/foo/bar/ubuntu noble main\n")
    assert ppa.kind == "ppa" and ppa.title == "ppa:foo/bar" and ppa.enabled and not ppa.protected
    off = K.parse_source("y.list", "# deb https://x.example.com/ubuntu noble main\n")
    assert not off.enabled and off.uris == []
    sys_ = K.parse_source("ubuntu.sources", "Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\n")
    assert sys_.kind == "system" and sys_.protected
    d = K.parse_source("z.sources", "Types: deb\nURIs: https://dl.google.com/linux/chrome/deb\nEnabled: no\n")
    assert d.kind == "repo" and d.title == "dl.google.com" and not d.enabled


def test_list_sources_and_script(tmp_path):
    (tmp_path / "ubuntu.sources").write_text("URIs: http://archive.ubuntu.com/ubuntu\n")
    (tmp_path / "a.list").write_text("deb https://ppa.launchpad.net/u/p/ubuntu noble main\n")
    (tmp_path / "a.list.save").write_text("x")
    ss = K.list_sources(str(tmp_path))
    assert [s.fname for s in ss] == ["ubuntu.sources", "a.list"]
    sc = K.source_script("a.list")
    assert "cp -a" in sc and "rm -f" in sc and "/etc/apt/sources.list.d/a.list" in sc
    with pytest.raises(ValueError):
        K.source_script("ubuntu.sources")
    with pytest.raises(ValueError):
        K.source_script("../evil.list")


def test_all_versioned_kernel_packages_are_grouped():
    """Модули zfs/nvidia/tools относятся к своей версии ядра: иначе apt при удалении просит убрать «ещё и другие пакеты»."""
    dpkg = "".join(f"{n}\t1000\tii \n" for n in [
        "linux-image-7.0.0-48-generic", "linux-image-7.0.0-15-generic", "linux-headers-7.0.0-15",
        "linux-headers-7.0.0-15-generic", "linux-modules-7.0.0-15-generic", "linux-modules-extra-7.0.0-15-generic",
        "linux-main-modules-zfs-7.0.0-15-generic", "linux-tools-7.0.0-15-generic", "linux-modules-nvidia-550-7.0.0-15-generic",
        "linux-generic", "linux-libc-dev", "linux-firmware"])
    ks = K.collect_kernels(dpkg, "7.0.0-48-generic")
    old = next(k for k in ks if k.version == "7.0.0-15")
    assert "linux-main-modules-zfs-7.0.0-15-generic" in old.pkgs and "linux-modules-nvidia-550-7.0.0-15-generic" in old.pkgs
    assert "linux-generic" not in old.pkgs and "linux-libc-dev" not in old.pkgs
    assert K.extra_removals(["linux-main-modules-zfs-7.0.0-15-generic"], [old]) == []
    assert "linux-main-modules-zfs-7.0.0-15-generic" in K.purge_script([old])
    from core import sys_logic as sl
    assert sl.kernel_info("linux-image-6.8.0-45-generic-64k") == ("6.8.0-45", "generic-64k")
