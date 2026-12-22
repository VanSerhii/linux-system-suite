# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Управление виджетом верхней панели из программы: установка, включение, настройки, обновление после обновления программы.
Без GTK; команды и домашняя папка передаются снаружи (поэтому всё проверяется тестами)."""
from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

from . import cinnamon_applet as C
from . import gnome_ext as G
from . import widget_status as W

CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "widget_status.py")


def sync_config(lang: str = "", path: str = W.CONFIG, **changes) -> Dict[str, object]:
    """Записывает рядом с расширением путь к сборщику данных, язык и выбранные настройки."""
    cfg = W.load_config(path)
    cfg["cli"] = CLI
    if lang:
        cfg["lang"] = lang
    for k, v in changes.items():
        if k == "show" and isinstance(v, dict):
            cfg["show"] = {**cfg["show"], **{a: bool(b) for a, b in v.items() if a in W.ITEMS}}
        elif k in ("panel", "interval", "notify"):
            cfg[k] = v
    cfg = W.load_config_from(cfg)
    W.save_config(cfg, path)
    return cfg


def set_language(lang: str, path: str = W.CONFIG) -> None:
    """Смена языка программы: если виджет настроен, его тексты тоже переключаются."""
    if os.path.exists(path):
        sync_config(lang, path)


def install(lang: str, home: str, run: G.Run = G._run, detect: Optional[Dict[str, object]] = None,
            path: str = W.CONFIG) -> Tuple[str, str]:
    """-> (результат, пояснение): done / pending (нужен повторный вход) / blocked (расширения выключены вообще) / na / error."""
    info = detect or G.detect(run)
    if not info["supported"]:
        return "na", ""
    ok, err = G.install(home, int(info["major"]))
    if not ok:
        return "error", err
    sync_config(lang, path)
    res = G.set_enabled(True, run)
    if res == "error":
        return "error", ""
    if G.state(run).get("blocked"):
        return "blocked", ""
    return res, ""


def set_enabled(on: bool, run: G.Run = G._run) -> str:
    return G.set_enabled(on, run)


def refresh_after_update(lang: str, home: str, run: G.Run = G._run, path: str = W.CONFIG) -> str:
    """При запуске программы: если виджет установлен, а файлы устарели (программу обновили) или путь сборщика изменился - обновить.
    -> "" (ничего не менялось), "hot" (виджет перезагружен сразу) или "relogin" (новый вид появится после повторного входа)."""
    info = G.detect(run)
    if not info["gnome"] and C.detect(run)["cinnamon"]:            # Linux Mint (Cinnamon): свой апплет
        return refresh_cinnamon(lang, home, run, path)
    major = int(info["major"]) or 50
    if G.migrate_old(home, major, run):           # виджет со старым именем -> новый
        sync_config(lang, path)
        return "relogin"
    if not G.installed(home):
        return ""
    result = ""
    if G.stale(home, major):
        had_loader = G.has_loader(home)
        if G.install(home, major)[0]:
            result = "hot" if had_loader and G.state(run).get("active") and G.reload(run) else "relogin"
    cfg = W.load_config(path)
    if cfg.get("cli") != CLI or (lang and cfg.get("lang") != lang):
        sync_config(lang, path)
        result = result or ("hot" if G.state(run).get("active") and G.reload(run) else "")
    return result


def uninstall(home: str, run: G.Run = G._run, path: str = W.CONFIG) -> Tuple[bool, str]:
    ok, err = G.uninstall(home, run)
    if ok:
        try:
            os.unlink(path)
        except OSError:
            pass
    return ok, err


# ---------- один интерфейс для GNOME (расширение) и Cinnamon (апплет) ----------
def kind(run: G.Run = G._run) -> str:
    """Какой виджет подходит этому рабочему столу: "gnome", "cinnamon" или "" (виджет недоступен)."""
    if G.detect(run)["supported"]:
        return "gnome"
    if C.detect(run)["supported"]:
        return "cinnamon"
    return ""


def is_installed(k: str, home: str) -> bool:
    return C.installed(home) if k == "cinnamon" else G.installed(home)


def widget_state(k: str, run: G.Run = G._run) -> Dict[str, object]:
    if k == "cinnamon":
        on = C.enabled(run)
        return {"enabled": on, "active": on, "blocked": False}
    return G.state(run)


def set_on(k: str, on: bool, run: G.Run = G._run) -> str:
    return C.set_enabled(on, run) if k == "cinnamon" else G.set_enabled(on, run)


def install_for(k: str, lang: str, home: str, run: G.Run = G._run, path: str = W.CONFIG) -> Tuple[str, str]:
    """Установка и включение виджета для рабочего стола k. -> (done / pending / blocked / na / error, пояснение)."""
    if k != "cinnamon":
        return install(lang, home, run, None, path)
    ok, err = C.install(home)
    if not ok:
        return "error", err
    sync_config(lang, path)
    return C.set_enabled(True, run), ""


def uninstall_for(k: str, home: str, run: G.Run = G._run, path: str = W.CONFIG) -> Tuple[bool, str]:
    if k != "cinnamon":
        return uninstall(home, run, path)
    ok, err = C.uninstall(home, run)
    if ok:
        try:
            os.unlink(path)
        except OSError:
            pass
    return ok, err


def refresh_cinnamon(lang: str, home: str, run: G.Run = G._run, path: str = W.CONFIG) -> str:
    """При запуске программы на Cinnamon: обновить файлы апплета и настройки после обновления программы. -> "" или "hot"."""
    if not C.installed(home):
        return ""
    result = ""
    if C.stale(home) and C.install(home)[0]:
        result = "hot" if C.reload(run) else ""
    cfg = W.load_config(path)
    if cfg.get("cli") != CLI or (lang and cfg.get("lang") != lang):
        sync_config(lang, path)
        result = result or ("hot" if C.reload(run) else "")
    return result
