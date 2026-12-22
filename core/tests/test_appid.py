
from core import appid, gnome_ext as G


def test_names_are_neutral():
    assert "ubuntu" not in appid.NAME and "ubuntu" not in appid.APP_ID.lower()
    assert appid.DISPLAY == "Linux System Suite"


def test_migrate_moves_everything_and_is_repeatable(tmp_path, monkeypatch):
    for k in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k))
    old = tmp_path / "XDG_CONFIG_HOME" / "ubuntu-system-suite"
    (old / "backup_keys").mkdir(parents=True)
    (old / "rclone.conf").write_text("[x]")
    (old / "backup_keys" / "job.key").write_text("k")
    st = tmp_path / "XDG_STATE_HOME" / "ubuntu-system-suite"
    st.mkdir(parents=True)
    (st / "jobs.log").write_text("log")
    assert appid.migrate() == 2
    new = tmp_path / "XDG_CONFIG_HOME" / "linux-system-suite"
    assert (new / "rclone.conf").read_text() == "[x]" and (new / "backup_keys" / "job.key").read_text() == "k"
    assert not old.exists() and (tmp_path / "XDG_STATE_HOME" / "linux-system-suite" / "jobs.log").exists()
    assert appid.migrate() == 0


def test_migrate_merges_when_new_folder_already_exists(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "s"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "c"))
    old, new = tmp_path / "ubuntu-system-suite", tmp_path / "linux-system-suite"
    old.mkdir()
    new.mkdir()
    (old / "settings.json").write_text("old")
    (old / "same.txt").write_text("old")
    (new / "same.txt").write_text("new")          # у нового уже есть такой файл: он не перезаписывается
    (new / "launch.log").write_text("x")
    appid.migrate()
    assert (new / "settings.json").read_text() == "old" and (new / "same.txt").read_text() == "new"
    assert (old / "same.txt").read_text() == "old"           # а прежний не потерян


def test_old_extension_is_replaced_by_new(tmp_path):
    home = tmp_path
    d = home / ".local/share/gnome-shell/extensions" / G.OLD_UUID
    d.mkdir(parents=True)
    (d / "extension.js").write_text("x")
    calls = []

    def run(argv):
        calls.append(argv)
        if argv[:3] == ["gsettings", "get", "org.gnome.shell"] and argv[3] == "enabled-extensions":
            return 0, f"['{G.OLD_UUID}', 'other@x']"
        if argv[3:4] == ["disabled-extensions"]:
            return 0, "@as []"
        return 0, ""
    assert G.migrate_old(str(home), 50, run) is True
    sets = [c for c in calls if c[:2] == ["gsettings", "set"]]
    assert sets and G.UUID in sets[0][-1] and G.OLD_UUID not in sets[0][-1] and "other@x" in sets[0][-1]
    assert not d.exists() and G.installed(str(home))
    assert G.migrate_old(str(home), 50, lambda a: (0, "@as []")) is False
