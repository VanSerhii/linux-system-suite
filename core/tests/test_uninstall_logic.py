import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import uninstall_logic as u  # noqa: E402

DPKG = ("vlc\t3.0.20\t1500\t\toptional\tii \n"
        "bash\t5.2\t1800\tyes\trequired\tii \n"
        "oldpkg\t1\t10\t\toptional\trc \n"
        "libc6:amd64\t2.39\t13000\t\trequired\tii \n"
        "bad name\t1\t1\t\t\tii \n")


def test_parse_dpkg_query_only_installed():
    rows = u.parse_dpkg_query(DPKG)
    assert [r["pkg"] for r in rows] == ["vlc", "bash", "libc6"]
    assert rows[0]["size"] == 1500 * 1024 and rows[1]["essential"]


def test_parse_dpkg_S():
    text = "vlc: /usr/share/applications/vlc.desktop\nlibfoo:amd64, bar: /usr/share/applications/x.desktop\nnonsense\n"
    assert u.parse_dpkg_S(text) == {"/usr/share/applications/vlc.desktop": ["vlc"],
                                    "/usr/share/applications/x.desktop": ["libfoo", "bar"]}


def test_parse_desktop_prefers_language_and_skips_other_sections():
    t = ("[Desktop Entry]\nName=Files\nName[ru]=Файлы\nIcon=nautilus\nType=Application\n"
         "[Desktop Action new]\nName=New window\n")
    d = u.parse_desktop(t, "ru")
    assert d["name"] == "Файлы" and d["icon"] == "nautilus" and not d["nodisplay"]
    assert u.parse_desktop(t, "en")["name"] == "Files"
    assert u.parse_desktop("[Desktop Entry]\nName=X\nNoDisplay=true\n")["nodisplay"]


def test_parse_snap_and_flatpak():
    snap = ("Name Version Rev Tracking Publisher Notes\ncore22 20240111 1122 latest/stable canonical** base\n"
            "firefox 120 3836 latest/stable mozilla** -\n")
    assert u.parse_snap_list(snap) == [("core22", "20240111", "1122", "base"), ("firefox", "120", "3836", "-")]
    assert u.parse_size("1.5 GB") == 1500000000 and u.parse_size("12,5 MB") == 12500000 and u.parse_size("") == 0
    fp = "org.gimp.GIMP\tGIMP\t2.10\t512.0 MB\nbad id!\tx\n"
    assert u.parse_flatpak(fp) == [("org.gimp.GIMP", "GIMP", "2.10", 512000000)]


def test_parse_remv():
    assert u.parse_remv("Remv vlc [3.0]\nPurg vlc-data [3.0]\nInst x\nRemv libfoo:amd64 [1]\n") == \
        ["vlc", "vlc-data", "libfoo"]


def test_protection():
    for p in ("ubuntu-desktop", "linux-image-6.8.0-generic", "systemd", "libc6", "sudo", "gnome-shell",
              "network-manager", "grub-efi-amd64", "snapd"):
        assert u.PROTECTED_RE.match(p), p
    for p in ("vlc", "firefox", "gimp", "libreoffice-calc", "claude-desktop"):
        assert not u.PROTECTED_RE.match(p), p
    assert u.is_protected_apt("whatever", essential=True)
    assert u.is_protected_apt("whatever", priority="required")
    assert u.blocked_names(["vlc", "ubuntu-desktop", "sudo"]) == ["sudo", "ubuntu-desktop"]


def test_collect_apt_with_fake_runner(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir()
    (apps_dir / "vlc.desktop").write_text("[Desktop Entry]\nName=VLC\nIcon=vlc\nType=Application\n")
    (apps_dir / "hidden.desktop").write_text("[Desktop Entry]\nName=H\nNoDisplay=true\n")

    def run(cmd):
        if cmd[0] == "dpkg-query":
            return DPKG
        return f"vlc: {apps_dir}/vlc.desktop\nbash: {apps_dir}/hidden.desktop\n"
    apps = {a.ident: a for a in u.collect_apt(run, str(apps_dir))}
    assert apps["vlc"].desktop and apps["vlc"].name == "VLC" and not apps["vlc"].protected
    assert not apps["bash"].desktop and apps["bash"].protected


def test_collect_snap_marks_system(tmp_path):
    (tmp_path / "firefox_3836.snap").write_bytes(b"x" * 1000)
    run = lambda c: ("Name Version Rev Tracking Publisher Notes\ncore22 1 1122 l c base\n"  # noqa: E731
                     "firefox 120 3836 l m -\n")
    apps = {a.ident: a for a in u.collect_snap(run, str(tmp_path), sizes={})}
    assert apps["core22"].protected and not apps["core22"].desktop
    assert apps["firefox"].desktop and apps["firefox"].size == 1000
    apps = {a.ident: a for a in u.collect_snap(run, str(tmp_path), sizes={"firefox": 5000})}
    assert apps["firefox"].size == 5000


def test_dpkg_files_size(tmp_path):
    f = tmp_path / "file.bin"
    f.write_bytes(b"x" * 700)
    info = tmp_path / "info"
    info.mkdir()
    (info / "mypkg.list").write_text(f"/nonexistent/x\n{f}\n{tmp_path}\n")
    assert u.dpkg_files_size("mypkg", str(info)) == 700
    assert u.dpkg_files_size("absent", str(info)) == 0


def test_filter_sort_summary():
    a = [u.App("apt", "vlc", "VLC", size=5, desktop=True), u.App("apt", "libx", "libx", size=9),
         u.App("snap", "gimp", "GIMP", size=7, desktop=True)]
    assert [x.ident for x in u.filter_apps(a)] == ["vlc", "gimp"]
    assert [x.ident for x in u.filter_apps(a, show_system=True)] == ["vlc", "libx", "gimp"]
    assert [x.ident for x in u.filter_apps(a, "gim")] == ["gimp"]
    assert [x.ident for x in u.filter_apps(a, kinds={"snap"}, show_system=True)] == ["gimp"]
    assert [x.ident for x in u.sort_apps(a, "size")] == ["libx", "gimp", "vlc"]
    assert u.summary(a) == (2, 3, 12)


def test_build_remove():
    vlc = u.App("apt", "vlc", "VLC", desktop=True)
    gimp = u.App("snap", "gimp", "GIMP", desktop=True)
    fl = u.App("flatpak", "org.gimp.GIMP", "GIMP", desktop=True)
    jobs = u.build_remove([vlc], False)
    assert jobs == [(True, "DEBIAN_FRONTEND=noninteractive apt-get -y remove vlc")]
    jobs = u.build_remove([vlc, gimp, fl], True)
    assert jobs[0][0] is True and "apt-get -y purge vlc" in jobs[0][1] and "snap remove --purge gimp" in jobs[0][1]
    assert jobs[1] == (False, "flatpak uninstall -y --noninteractive --delete-data org.gimp.GIMP")
    with pytest.raises(ValueError):
        u.build_remove([u.App("apt", "sudo", "sudo", protected=True)], False)
    with pytest.raises(ValueError):
        u.build_remove([u.App("apt", "vlc;rm -rf /", "x")], False)


def test_leftovers_inside_home_only(tmp_path):
    home = tmp_path
    (home / ".config/vlc").mkdir(parents=True)
    (home / ".config/vlcfoo").mkdir()
    (home / ".cache/vlc").mkdir(parents=True)
    (home / ".var/app/org.videolan.VLC").mkdir(parents=True)
    app = u.App("apt", "vlc", "VLC")
    got = sorted(os.path.relpath(p, home) for p in u.find_app_leftovers(app, str(home)))
    assert got == [".cache/vlc", ".config/vlc"]
    fl = u.App("flatpak", "org.videolan.VLC", "VLC")
    assert [os.path.relpath(p, home) for p in u.find_app_leftovers(fl, str(home))] == [".var/app/org.videolan.VLC"]
    (home / "snap/vlc").mkdir(parents=True)
    sn = u.App("snap", "vlc", "VLC")
    assert "snap/vlc" in [os.path.relpath(p, home) for p in u.find_app_leftovers(sn, str(home))]
    cmd = u.cmd_delete_leftovers([str(home / ".config/vlc"), "/etc/passwd", str(home)], str(home))
    assert cmd.startswith("rm -rf -- ") and "/etc/passwd" not in cmd and cmd.count("/") > 2
    with pytest.raises(ValueError):
        u.cmd_delete_leftovers(["/etc/passwd"], str(home))


def _mk_home(tmp_path):
    home = tmp_path
    (home / "Applications").mkdir()
    (home / "Applications/Foo-1.0.AppImage").write_bytes(b"a" * 3000)
    (home / "opt/bar/bin").mkdir(parents=True)
    (home / "opt/bar/bin/bar").write_bytes(b"b" * 2000)
    (home / "opt/bar/data.bin").write_bytes(b"c" * 1000)
    (home / ".local/share/applications").mkdir(parents=True)
    (home / ".local/share/applications/bar.desktop").write_text(
        f"[Desktop Entry]\nName=Bar Tool\nType=Application\nExec={home}/opt/bar/bin/bar %U\n")
    (home / ".local/share/applications/sys.desktop").write_text(
        "[Desktop Entry]\nName=Sys\nType=Application\nExec=/usr/bin/true\n")
    return home


def test_collect_portable(tmp_path):
    home = _mk_home(tmp_path)
    apps = {a.name: a for a in u.collect_portable(str(home))}
    assert set(apps) == {"Bar Tool", "Foo-1.0"}
    bar = apps["Bar Tool"]
    assert bar.kind == "portable" and bar.size >= 3000 and bar.ident == str(home / "opt/bar")
    assert str(home / ".local/share/applications/bar.desktop") in bar.targets and str(home / "opt/bar") in bar.targets
    assert apps["Foo-1.0"].targets == (str(home / "Applications/Foo-1.0.AppImage"),)


def test_portable_remove_and_safety(tmp_path):
    home = _mk_home(tmp_path)
    apps = {a.name: a for a in u.collect_portable(str(home))}
    jobs = u.build_remove([apps["Bar Tool"]], False, str(home))
    assert jobs == [(False, "rm -rf -- " + " ".join(__import__("shlex").quote(p) for p in apps["Bar Tool"].targets))]
    for evil in ([str(home)], ["/etc"], [str(home / "Applications")], [str(home / "..")], []):
        bad = u.App("portable", "x", "X", targets=tuple(evil))
        with pytest.raises(ValueError):
            u.build_remove([bad], False, str(home))


def test_portable_unknown_places_are_ignored(tmp_path):
    (tmp_path / "Documents").mkdir()
    (tmp_path / "Documents/tool").write_bytes(b"x")
    assert u.portable_payload(str(tmp_path / "Documents/tool"), str(tmp_path)) == ""
    assert u.portable_payload("/usr/bin/true", str(tmp_path)) == ""


def test_portable_leftovers(tmp_path):
    home = _mk_home(tmp_path)
    (home / ".config/foo").mkdir(parents=True)
    foo = next(a for a in u.collect_portable(str(home)) if a.name == "Foo-1.0")
    assert [os.path.relpath(p, home) for p in u.find_app_leftovers(foo, str(home))] == [".config/foo"]
