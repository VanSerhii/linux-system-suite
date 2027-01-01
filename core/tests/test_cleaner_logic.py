import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import cleaner_logic as c  # noqa: E402


def test_parse_autoremove_takes_only_remv_lines():
    text = "Reading package lists...\nRemv libfoo1 [1.0]\nRemv bar-data [2:3.1+x] [x]\nInst baz\nRemv ;rm -rf [1]\n"
    assert c.parse_autoremove(text) == ["libfoo1", "bar-data"]


def test_parse_installed_sizes():
    assert c.parse_installed_sizes("libfoo1 100\nbar 5\nbad line here\nzzz x\n") == {"libfoo1": 102400, "bar": 5120}


def test_parse_snap_disabled():
    text = ("Name Version Rev Tracking Publisher Notes\n"
            "core22 20240111 1122 latest/stable canonical** base\n"
            "core22 20240111 1033 latest/stable canonical** base,disabled\n"
            "firefox 120 3836 latest/stable mozilla** disabled\n"
            "evil;x 1 5 a b disabled\n")
    assert c.parse_snap_disabled(text) == [("core22", "1033"), ("firefox", "3836")]


def test_parse_journal_usage():
    assert c.parse_journal_usage("Archived and active journals take up 1.5G in the file system.") == int(1.5 * 1024 ** 3)
    assert c.parse_journal_usage("take up 96.0M in the file system") == 96 * 1024 ** 2
    assert c.parse_journal_usage("nothing") == 0


def test_dir_stats_ignores_symlinks(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "a").write_bytes(b"x" * 5000)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"y" * 100000)
    os.symlink(outside, d / "link")
    size, files = c.dir_stats(str(d))
    assert files == 1 and 5000 <= size < 20000


def test_scan_thumbnails_and_trash(tmp_path):
    home = tmp_path
    (home / ".cache/thumbnails/large").mkdir(parents=True)
    (home / ".cache/thumbnails/large/a.png").write_bytes(b"1" * 4096)
    tr_ = home / ".local/share/Trash"
    (tr_ / "files").mkdir(parents=True)
    (tr_ / "info").mkdir()
    (tr_ / "files/doc.txt").write_bytes(b"d" * 4096)
    (tr_ / "info/doc.txt.trashinfo").write_text("[Trash Info]")
    s1 = c.scan_thumbnails(str(home))
    s2 = c.scan_trash(str(home))
    assert s1.count == 1 and s1.size >= 4096
    assert s2.count == 1 and s2.items == ["doc.txt"] and s2.size >= 4096


def test_scan_apt_cache(tmp_path):
    (tmp_path / "a.deb").write_bytes(b"x" * 1000)
    (tmp_path / "lock").write_text("")
    s = c.scan_apt_cache(str(tmp_path))
    assert s.count == 1 and s.size == 1000
    assert not c.scan_apt_cache(str(tmp_path / "nope")).ok


def test_scan_autoremove_with_fake_runner():
    def run(cmd):
        if cmd[0] == "apt-get":
            return "Remv libfoo1 [1.0]\nRemv bar [2]\n"
        return "libfoo1 100\nbar 20\n"
    s = c.scan_autoremove(run)
    assert s.count == 2 and s.size == 120 * 1024 and s.items == ["libfoo1", "bar"]


def test_scan_snap_sizes(tmp_path):
    (tmp_path / "core22_1033.snap").write_bytes(b"s" * 2000)
    run = lambda cmd: "Name Version Rev Tracking Publisher Notes\ncore22 1 1033 l c base,disabled\n"  # noqa: E731
    s = c.scan_snap(run, str(tmp_path))
    assert s.count == 1 and s.size == 2000 and s.extra["revs"] == [("core22", "1033")]


def test_commands_refuse_paths_outside_home(tmp_path):
    with pytest.raises(ValueError):
        c._empty_dir_cmd("/etc", str(tmp_path))
    with pytest.raises(ValueError):
        c._empty_dir_cmd(str(tmp_path), str(tmp_path))          # сама домашняя папка
    cmd = c.cmd_trash(str(tmp_path))
    assert "find" in cmd and str(tmp_path) in cmd and "/etc" not in cmd


def test_symlinked_cache_dir_pointing_outside_is_refused(tmp_path):
    home = tmp_path / "h"
    (home / ".cache").mkdir(parents=True)
    victim = tmp_path / "victim"
    victim.mkdir()
    os.symlink(victim, home / ".cache" / "thumbnails")
    with pytest.raises(ValueError):
        c.cmd_thumbnails(str(home))


def test_cmd_snap_validates():
    assert c.cmd_snap([("core22", "1033"), ("firefox", "3836")]) == \
        "snap remove core22 --revision=1033 && snap remove firefox --revision=3836"
    with pytest.raises(ValueError):
        c.cmd_snap([("core22;ls", "1")])
    with pytest.raises(ValueError):
        c.cmd_snap([])


def test_fixed_commands():
    assert c.cmd_apt_cache() == "apt-get clean"
    assert "autoremove" in c.cmd_autoremove() and "--purge" not in c.cmd_autoremove()
    assert c.cmd_journal() == "journalctl --vacuum-time=14d"


def test_categories_cover_old_program_features():
    keys = [x.key for x in c.categories()]
    assert keys[:6] == ["cl_autoremove", "cl_aptcache", "cl_thumbs", "cl_appcache", "cl_trash", "cl_snap"]
    cat = {x.key: x for x in c.categories()}
    assert cat["cl_trash"].irreversible and not cat["cl_trash"].root
    assert cat["cl_autoremove"].root


def test_scan_journal_counts_only_old_archived(tmp_path):
    import time
    d = tmp_path / "mid"
    d.mkdir()
    now = time.time()
    old = d / "system@aaa-1-2.journal"
    new = d / "system@bbb-3-4.journal"
    active = d / "system.journal"
    for f, sz in ((old, 1000), (new, 2000), (active, 4000)):
        f.write_bytes(b"x" * sz)
    os.utime(old, (now - 40 * 86400, now - 40 * 86400))
    s = c.scan_journal(root=str(tmp_path), now=now)
    assert s.size == 1000 and s.count == 1 and not s.extra


def test_scan_journal_falls_back_to_estimate(tmp_path):
    run = lambda cmd: "take up 24.0M in the file system"  # noqa: E731
    s = c.scan_journal(run, root=str(tmp_path / "missing"))
    assert s.extra.get("estimate") and s.size == 24 * 1024 ** 2


def test_app_cache_scan_and_command(tmp_path):
    home = tmp_path
    cache = home / ".cache"
    (cache / "mozilla").mkdir(parents=True)
    (cache / "mozilla" / "a.bin").write_bytes(b"x" * 20000)
    (cache / "pip").mkdir()
    (cache / "pip" / "b.whl").write_bytes(b"y" * 8000)
    (cache / "thumbnails").mkdir()
    (cache / "thumbnails" / "t.png").write_bytes(b"z" * 5000)
    (cache / "keyring").mkdir()
    (cache / "keyring" / "k").write_bytes(b"k" * 100)
    sc = c.scan_app_cache(str(home))
    assert sc.count == 2 and sc.size >= 28000
    assert sc.extra["dirs"] == ["mozilla", "pip"]          # крупнее - выше; миниатюры и служебное не входят
    cmd = c.cmd_app_cache(str(home), sc.extra["dirs"])
    assert "mozilla" in cmd and "pip" in cmd and "keyring" not in cmd and "thumbnails" not in cmd
    import subprocess
    subprocess.run(["bash", "-c", cmd], check=True)
    assert (cache / "mozilla").is_dir() and not list((cache / "mozilla").iterdir())
    assert (cache / "keyring" / "k").exists() and (cache / "thumbnails" / "t.png").exists()
    assert c.scan_app_cache(str(home)).empty


def test_app_cache_command_rejects_bad_names(tmp_path):
    for bad in ("../x", "a/b", "", ".", "keyring", "thumbnails"):
        with pytest.raises(ValueError):
            c.cmd_app_cache(str(tmp_path), [bad])
    with pytest.raises(ValueError):
        c.cmd_app_cache(str(tmp_path), [])
