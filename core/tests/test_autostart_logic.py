import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import autostart_logic as a  # noqa: E402

TEXT = "[Desktop Entry]\nType=Application\nName=Foo\nName[ru]=Фу\nComment=Does foo\nExec=/bin/sh -c true\nIcon=foo\n"


def _dirs(tmp_path):
    sysd = tmp_path / "sys"
    usr = tmp_path / "usr"
    sysd.mkdir()
    usr.mkdir()
    return str(sysd), str(usr)


def test_set_key_adds_replaces_removes():
    t = a.set_key(TEXT, "Hidden", "true")
    assert "Hidden=true" in t and t.count("[Desktop Entry]") == 1
    t2 = a.set_key(t, "Hidden", "false")
    assert t2.count("Hidden=") == 1 and "Hidden=false" in t2
    assert "Hidden" not in a.set_key(t2, "Hidden", None)
    other = TEXT + "[Desktop Action x]\nName=Other\n"
    assert "Hidden=true\n[Desktop Action x]" in a.set_key(other, "Hidden", "true")


def test_list_merges_user_over_system_and_filters_desktop(tmp_path):
    sysd, usr = _dirs(tmp_path)
    open(os.path.join(sysd, "foo.desktop"), "w").write(TEXT)
    open(os.path.join(sysd, "kde.desktop"), "w").write(TEXT + "OnlyShowIn=KDE;\n")
    open(os.path.join(sysd, "svc.desktop"), "w").write(TEXT + "NoDisplay=true\n")
    open(os.path.join(usr, "mine.desktop"), "w").write(TEXT.replace("Foo", "Mine") + "X-GNOME-Autostart-enabled=false\n")
    es = {e.filename: e for e in a.list_entries(usr, (sysd,), "ru", "ubuntu:GNOME")}
    assert set(es) == {"foo.desktop", "svc.desktop", "mine.desktop"}
    assert es["foo.desktop"].name == "Фу" and es["foo.desktop"].enabled and es["foo.desktop"].source == "system"
    assert es["svc.desktop"].service and not es["mine.desktop"].enabled and es["mine.desktop"].source == "user"
    assert [e.filename for e in a.list_entries(usr, (sysd,), "ru", "ubuntu:GNOME")][-1] == "svc.desktop"  # служебные в конце


def test_disable_system_entry_makes_override_and_enable_removes_it(tmp_path):
    sysd, usr = _dirs(tmp_path)
    open(os.path.join(sysd, "foo.desktop"), "w").write(TEXT)
    e = a.list_entries(usr, (sysd,), "ru")[0]
    a.set_enabled(e, False, usr)
    t = open(os.path.join(usr, "foo.desktop")).read()
    assert "Hidden=true" in t and "X-GNOME-Autostart-enabled=false" in t
    e2 = a.list_entries(usr, (sysd,), "ru")[0]
    assert not e2.enabled and e2.override and e2.source == "system"
    assert open(os.path.join(sysd, "foo.desktop")).read() == TEXT       # системный файл не тронут
    a.set_enabled(e2, True, usr)
    assert not os.path.exists(os.path.join(usr, "foo.desktop"))
    assert a.list_entries(usr, (sysd,), "ru")[0].enabled


def test_toggle_user_entry_in_place(tmp_path):
    sysd, usr = _dirs(tmp_path)
    open(os.path.join(usr, "mine.desktop"), "w").write(TEXT)
    e = a.list_entries(usr, (sysd,), "ru")[0]
    a.set_enabled(e, False, usr)
    assert not a.list_entries(usr, (sysd,), "ru")[0].enabled
    a.set_enabled(a.list_entries(usr, (sysd,), "ru")[0], True, usr)
    t = open(os.path.join(usr, "mine.desktop")).read()
    assert "Hidden" not in t and "X-GNOME-Autostart-enabled=true" in t


def test_service_and_system_cannot_be_changed_or_removed(tmp_path):
    sysd, usr = _dirs(tmp_path)
    open(os.path.join(sysd, "svc.desktop"), "w").write(TEXT + "NoDisplay=true\n")
    open(os.path.join(sysd, "foo.desktop"), "w").write(TEXT)
    es = {e.filename: e for e in a.list_entries(usr, (sysd,), "ru")}
    with pytest.raises(ValueError):
        a.set_enabled(es["svc.desktop"], False, usr)
    with pytest.raises(ValueError):
        a.remove_entry(es["foo.desktop"], usr)


def test_remove_user_entry_and_bad_names(tmp_path):
    sysd, usr = _dirs(tmp_path)
    open(os.path.join(usr, "mine.desktop"), "w").write(TEXT)
    e = a.list_entries(usr, (sysd,), "ru")[0]
    a.remove_entry(e, usr)
    assert not os.path.exists(os.path.join(usr, "mine.desktop"))
    bad = a.Entry("../x.desktop", "x", "", "", "", True, "user", "/x")
    with pytest.raises(ValueError):
        a.remove_entry(bad, usr)
    with pytest.raises(ValueError):
        a.set_enabled(bad, False, usr)


def test_add_entry_and_candidates(tmp_path):
    sysd, usr = _dirs(tmp_path)
    apps = tmp_path / "apps"
    apps.mkdir()
    open(apps / "foo.desktop", "w").write(TEXT)
    open(apps / "hidden.desktop", "w").write(TEXT + "NoDisplay=true\n")
    c = a.candidate_apps(usr, "ru", "", (str(apps),))
    assert [x[0] for x in c] == ["Фу"]
    dest = a.add_entry(str(apps / "foo.desktop"), usr)
    t = open(dest).read()
    assert "X-GNOME-Autostart-enabled=true" in t and "Hidden" not in t
    assert a.candidate_apps(usr, "ru", "", (str(apps),)) == []           # уже добавлена
    with pytest.raises(ValueError):
        a.add_entry(str(apps / "foo.desktop"), usr)


def test_exec_missing():
    assert not a.exec_missing("/bin/sh -c true")
    assert a.exec_missing("/definitely/not/here --x")
    assert a.exec_missing("nonexistent-binary-xyz")
    assert not a.exec_missing("sh -c true")
