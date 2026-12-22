import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PK = os.path.join(ROOT, "packaging")


def test_desktop_file_matches_app():
    with open(os.path.join(PK, "io.github.vanserhii.SystemSuite.desktop"), encoding="utf-8") as f:
        d = dict(l.rstrip("\n").split("=", 1) for l in f if "=" in l and not l.startswith("["))
    assert d["Exec"] == "linux-system-suite"
    assert d["Icon"] == "io.github.vanserhii.SystemSuite"
    assert d["StartupWMClass"] == "io.github.vanserhii.SystemSuite"
    assert os.path.exists(os.path.join(PK, d["Icon"] + ".svg"))
    for lang in ("ru", "uk", "de", "es", "fr", "pl", "pt", "it", "tr"):
        assert f"Comment[{lang}]" in d and f"GenericName[{lang}]" in d


def test_app_id_in_code_matches_desktop():
    from core import appid
    assert appid.APP_ID == "io.github.vanserhii.SystemSuite"
    with open(os.path.join(ROOT, "app", "main.py"), encoding="utf-8") as f:
        assert "application_id=appid.APP_ID" in f.read()


def test_build_script_present_and_executable():
    p = os.path.join(ROOT, "tools", "build_deb.sh")
    assert os.access(p, os.X_OK)


def test_no_clipboard_set_text():
    """В GTK4 у Gdk.Clipboard нет set_text: копирование идёт через app/clip.py."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    bad = [p.name for p in root.glob("*.py") if "get_clipboard().set_text" in p.read_text(encoding="utf-8")]
    assert not bad, bad


def test_run_skips_portals():
    """Быстрый холодный старт: GTK не ждёт ответа порталов (в журнале пользователя это давало 75 секунд задержки)."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "run.py").read_text(encoding="utf-8")
    assert "no-portals" in src and src.index("no-portals") < src.index("from app.main import")


def test_run_disables_adw_portal():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "run.py").read_text(encoding="utf-8")
    assert "ADW_DISABLE_PORTAL" in src and src.index("ADW_DISABLE_PORTAL") < src.index("from app.main import")
