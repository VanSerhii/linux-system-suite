import json
import os
import subprocess

from core import cinnamon_applet as C
from core import widget_ctl as WC


class Fake:
    def __init__(self, items=None):
        self.items = list(items or [])
        self.calls = []

    def __call__(self, argv):
        self.calls.append(argv)
        if argv[:2] == ["gsettings", "get"]:
            return 0, C.format_list(self.items)
        if argv[:2] == ["gsettings", "set"]:
            self.items = C.parse_list(argv[-1])
            return 0, ""
        if argv[0] == "cinnamon":
            return 0, "Cinnamon 6.0.4"
        return 0, ""


def test_detect_needs_cinnamon_desktop_and_version():
    f = Fake()
    which = lambda n: "/usr/bin/" + n
    assert C.detect(f, {"XDG_CURRENT_DESKTOP": "X-Cinnamon"}, which)["supported"] is True
    assert C.detect(f, {"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, which)["supported"] is False
    assert C.detect(f, {"XDG_CURRENT_DESKTOP": "X-Cinnamon"}, lambda n: None)["supported"] is False


def test_install_copies_files_and_tracks_updates(tmp_path):
    home = str(tmp_path)
    assert not C.installed(home)
    assert C.install(home) == (True, "")
    assert C.installed(home) and not C.stale(home)
    open(os.path.join(C.applet_dir(home), C.STAMP), "w").write("old")
    assert C.stale(home)
    meta = json.load(open(os.path.join(C.applet_dir(home), "metadata.json")))
    assert meta["uuid"] == C.UUID and meta["max-instances"] == 1


def test_enable_adds_one_entry_on_the_existing_panel_and_disable_removes_it():
    f = Fake(["panel1:left:0:menu@cinnamon.org:1", "panel1:right:0:systray@cinnamon.org:2", "panel1:right:3:calendar@cinnamon.org:7",
              "panel2:right:1:foo@bar:9"])
    assert C.set_enabled(True, f) == "done" and C.enabled(f)
    mine = [x for x in f.items if C.UUID in x]
    assert len(mine) == 1 and mine[0].startswith("panel2:right:") or mine[0].startswith("panel1:right:")
    assert mine[0].endswith(":10")                                    # номер экземпляра не совпадает с чужими
    assert C.set_enabled(True, f) == "done" and len([x for x in f.items if C.UUID in x]) == 1
    assert C.set_enabled(False, f) == "done" and not C.enabled(f) and len(f.items) == 4


def test_widget_ctl_install_for_cinnamon_writes_config(tmp_path):
    f = Fake(["panel1:right:0:systray@cinnamon.org:2"])
    cfgp = str(tmp_path / "widget.json")
    assert WC.install_for("cinnamon", "ru", str(tmp_path), f, cfgp) == ("done", "")
    assert C.installed(str(tmp_path)) and C.enabled(f)
    assert json.load(open(cfgp))["cli"] == WC.CLI
    assert WC.uninstall_for("cinnamon", str(tmp_path), f, cfgp) == (True, "")
    assert not C.installed(str(tmp_path)) and not C.enabled(f) and not os.path.exists(cfgp)


def test_refresh_cinnamon_updates_stale_files(tmp_path):
    home, p = str(tmp_path), str(tmp_path / "w.json")
    f = Fake()
    assert WC.refresh_cinnamon("ru", home, f, p) == ""
    C.install(home)
    WC.sync_config("ru", p)
    assert WC.refresh_cinnamon("ru", home, f, p) == ""
    open(os.path.join(C.applet_dir(home), C.STAMP), "w").write("old")
    assert WC.refresh_cinnamon("ru", home, f, p) == "hot" and not C.stale(home)


def test_applet_js_is_valid_syntax():
    import shutil
    node = shutil.which("node")
    if node:
        r = subprocess.run([node, "--check", os.path.join(C.SRC, "applet.js")], capture_output=True)
        assert r.returncode == 0, r.stderr


def test_mint_system_packages_are_protected():
    from core.uninstall_logic import PROTECTED_RE
    for pkg in ("mint-meta-cinnamon", "mintupdate", "cinnamon-session", "nemo", "muffin", "lightdm", "ubuntu-desktop"):
        assert PROTECTED_RE.match(pkg), pkg
    assert not PROTECTED_RE.match("vlc")
