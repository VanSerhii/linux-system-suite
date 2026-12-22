import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import gnome_ext as G  # noqa: E402
from core import widget_ctl as C  # noqa: E402
from core import widget_status as W  # noqa: E402
from core.tests.test_gnome_ext import Fake  # noqa: E402

SUP = {"gnome": True, "version": "50.1", "major": 50, "supported": True, "session": "wayland", "tool": True}


def test_install_writes_files_config_and_enables(tmp_path):
    cfgp = str(tmp_path / "widget.json")
    f = Fake(known=False)
    res = C.install("de", str(tmp_path), f, SUP, cfgp)
    assert res == ("pending", "")                                       # оболочка ещё не видит расширение: нужен повторный вход
    assert G.installed(str(tmp_path)) and G.UUID in G.parse_list(f.gs["enabled-extensions"])
    cfg = json.load(open(cfgp))
    assert cfg["cli"] == C.CLI and cfg["lang"] == "de" and os.path.exists(cfg["cli"])
    assert C.install("ru", str(tmp_path), Fake(known=True), SUP, cfgp)[0] == "done"


def test_install_refused_on_unsupported_or_blocked(tmp_path):
    cfgp = str(tmp_path / "widget.json")
    assert C.install("ru", str(tmp_path), Fake(), dict(SUP, supported=False, major=42), cfgp)[0] == "na"
    assert not G.installed(str(tmp_path))                                # ничего не создано
    f = Fake(known=False)
    f.gs["disable-user-extensions"] = "true"
    assert C.install("ru", str(tmp_path), f, SUP, cfgp)[0] == "blocked"


def test_sync_config_keeps_valid_values_only(tmp_path):
    p = str(tmp_path / "w.json")
    cfg = C.sync_config("ru", p, show={"cpu": False, "evil": True}, panel="cpuram", interval=999)
    assert cfg["show"]["cpu"] is False and "evil" not in cfg["show"] and cfg["panel"] == "cpuram"
    assert cfg["interval"] == 600 and cfg["cli"] == C.CLI
    assert C.sync_config("", p, panel="hack")["panel"] == "none"        # неверное значение заменено безопасным


def test_language_follows_program_only_when_widget_exists(tmp_path):
    p = str(tmp_path / "w.json")
    C.set_language("fr", p)
    assert not os.path.exists(p)                                        # виджет не настроен - ничего не создаём
    C.sync_config("ru", p)
    C.set_language("fr", p)
    assert json.load(open(p))["lang"] == "fr"


def test_refresh_after_program_update(tmp_path):
    home, p = str(tmp_path), str(tmp_path / "w.json")
    f = Fake(known=True)
    assert C.refresh_after_update("ru", home, f, p) == ""               # не установлен - не трогаем
    G.install(home, 50)
    C.sync_config("ru", p)
    assert C.refresh_after_update("ru", home, f, p) == ""               # всё свежее
    open(os.path.join(G.ext_dir(home), G.STAMP), "w").write("old")      # «обновили программу»
    assert C.refresh_after_update("ru", home, f, p) == "hot" and not G.stale(home, 50)      # загрузчик есть: без повторного входа
    # старая установка без загрузчика: новый вид только после повторного входа
    open(os.path.join(G.ext_dir(home), "extension.js"), "w").write("// очень старый виджет")
    open(os.path.join(G.ext_dir(home), G.STAMP), "w").write("old")
    assert C.refresh_after_update("ru", home, f, p) == "relogin" and G.has_loader(home)
    cfg = W.load_config(p)
    cfg["cli"] = "/old/path/widget_status.py"
    W.save_config(cfg, p)
    assert C.refresh_after_update("ru", home, f, p) == "hot" and W.load_config(p)["cli"] == C.CLI


def test_uninstall_removes_everything(tmp_path):
    home, p = str(tmp_path), str(tmp_path / "w.json")
    f = Fake()
    C.install("ru", home, f, SUP, p)
    assert C.uninstall(home, f, p) == (True, "")
    assert not G.installed(home) and not os.path.exists(p)
