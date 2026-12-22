# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Установка и включение виджета верхней панели GNOME Shell (расширение). Всё в профиле пользователя, права root не нужны.
Все команды выполняются через переданную функцию run(argv) -> (код, вывод), поэтому логика проверяется тестами без GNOME."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
from typing import Callable, Dict, List, Optional, Tuple

UUID = "suite-widget@linux-system-suite"
OLD_UUID = "suite-widget@ubuntu-system-suite"      # до переименования программы
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gnome_ext_src")
FILES = ("loader.js", "impl.js")
MIN_MAJOR = 45                       # с GNOME 45 расширения - модули ES (import ... from 'gi://...'); старее не поддерживаем
KNOWN = list(range(45, 51))
STAMP = ".suite-stamp"

Run = Callable[[List[str]], Tuple[int, str]]


def _run(argv: List[str]) -> Tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def detect(run: Run = _run, env: Optional[Dict[str, str]] = None, which: Callable[[str], object] = shutil.which) -> Dict[str, object]:
    """Что за рабочий стол: {gnome, version, major, supported, session, tool}. Определяется автоматически."""
    env = os.environ if env is None else env
    desk = (env.get("XDG_CURRENT_DESKTOP") or "").upper()
    info: Dict[str, object] = {"gnome": "GNOME" in desk, "version": "", "major": 0, "supported": False,
                               "session": env.get("XDG_SESSION_TYPE", ""), "tool": bool(which("gnome-extensions"))}
    if which("gnome-shell"):
        rc, out = run(["gnome-shell", "--version"])
        m = re.search(r"GNOME Shell\s+(\d+)(?:\.(\S+))?", out) if rc == 0 else None
        if m:
            info["version"] = m.group(1) + ("." + m.group(2) if m.group(2) else "")
            info["major"] = int(m.group(1))
    info["supported"] = bool(info["gnome"] and info["major"] >= MIN_MAJOR and info["tool"])
    return info


def ext_dir(home: str) -> str:
    return os.path.join(home, ".local/share/gnome-shell/extensions", UUID)


def metadata(major: int) -> Dict[str, object]:
    versions = sorted({str(v) for v in KNOWN} | ({str(major)} if major else set()), key=int)
    return {"uuid": UUID, "name": "Linux System Suite", "version": 1,
            "description": "Disk health and usage, CPU, memory, battery and backups in the top bar. Part of Linux System Suite.",
            "shell-version": versions}


def bundle_hash(major: int = 0) -> str:
    h = hashlib.sha256(json.dumps(metadata(major), sort_keys=True).encode())
    for f in FILES:
        with open(os.path.join(SRC, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def impl_name() -> str:
    """Имя файла с самим виджетом: зависит от его текста, поэтому у каждой версии оно новое."""
    with open(os.path.join(SRC, "impl.js"), "rb") as fh:
        return "impl-" + hashlib.sha256(fh.read()).hexdigest()[:12] + ".js"


def has_loader(home: str) -> bool:
    """Установлена ли версия с загрузчиком (её можно обновлять без повторного входа в систему)."""
    try:
        with open(os.path.join(ext_dir(home), "extension.js"), encoding="utf-8") as fh:
            return "SuiteLoader" in fh.read()
    except OSError:
        return False


def reload(run: Run = _run) -> bool:
    """Выключить и снова включить: загрузчик подхватит свежий файл виджета."""
    a = run(["gnome-extensions", "disable", UUID])[0]
    b = run(["gnome-extensions", "enable", UUID])[0]
    return a == 0 and b == 0


def installed(home: str) -> bool:
    d = ext_dir(home)
    return os.path.exists(os.path.join(d, "extension.js")) and os.path.exists(os.path.join(d, "metadata.json"))


def stale(home: str, major: int) -> bool:
    """Установлено, но файлы старее поставляемых с программой (после обновления программы)."""
    if not installed(home):
        return False
    try:
        with open(os.path.join(ext_dir(home), STAMP), encoding="utf-8") as fh:
            return fh.read().strip() != bundle_hash(major)
    except OSError:
        return True


def install(home: str, major: int) -> Tuple[bool, str]:
    d = ext_dir(home)
    try:
        os.makedirs(d, exist_ok=True)
        name = impl_name()
        for src, dst in (("loader.js", "extension.js"), ("impl.js", name)):
            shutil.copyfile(os.path.join(SRC, src), os.path.join(d, dst + ".tmp"))
            os.replace(os.path.join(d, dst + ".tmp"), os.path.join(d, dst))
        for old in os.listdir(d):                          # старые версии виджета больше не нужны
            if re.fullmatch(r"impl-[0-9a-f]+\.js", old) and old != name:
                os.unlink(os.path.join(d, old))
        with open(os.path.join(d, "metadata.json"), "w", encoding="utf-8") as fh:
            json.dump(metadata(major), fh, indent=1)
        with open(os.path.join(d, STAMP), "w", encoding="utf-8") as fh:
            fh.write(bundle_hash(major))
    except OSError as e:
        return False, str(e)
    return True, ""


# ---------- включение и выключение ----------
def parse_list(text: str) -> List[str]:
    """Вывод `gsettings get ... enabled-extensions`: ['a', 'b'] или @as []."""
    t = text.strip()
    if t.startswith("@as"):
        t = t[3:].strip()
    try:
        v = ast.literal_eval(t)
    except (ValueError, SyntaxError):
        return []
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else []


def format_list(items: List[str]) -> str:
    return "[" + ", ".join("'" + i.replace("'", "") + "'" for i in items) + "]" if items else "@as []"


def _gs(run: Run, key: str) -> List[str]:
    rc, out = run(["gsettings", "get", "org.gnome.shell", key])
    return parse_list(out) if rc == 0 else []


def _gs_set(run: Run, key: str, items: List[str]) -> bool:
    return run(["gsettings", "set", "org.gnome.shell", key, format_list(items)])[0] == 0


def state(run: Run = _run) -> Dict[str, object]:
    """{known: оболочка уже знает расширение, enabled: включено в настройках, active: сейчас работает, blocked: все расширения выключены}."""
    rc, out = run(["gnome-extensions", "info", UUID])
    known = rc == 0 and UUID in out
    st = ""
    m = re.search(r"State:\s*(\S+)", out) if known else None
    if m:
        st = m.group(1).upper()
    enabled = UUID in _gs(run, "enabled-extensions") and UUID not in _gs(run, "disabled-extensions")
    rc2, blk = run(["gsettings", "get", "org.gnome.shell", "disable-user-extensions"])
    return {"known": known, "enabled": enabled, "active": st in ("ACTIVE", "ENABLED"), "state": st,
            "blocked": rc2 == 0 and blk.strip() == "true"}


def set_enabled(on: bool, run: Run = _run) -> str:
    """'done' - применено сразу; 'pending' - применится после повторного входа в систему (оболочка ещё не видит расширение);
    'error' - не удалось."""
    rc, _out = run(["gnome-extensions", "enable" if on else "disable", UUID])
    if rc == 0:
        return "done"
    enabled = _gs(run, "enabled-extensions")
    disabled = _gs(run, "disabled-extensions")
    if on:
        if UUID not in enabled:
            enabled.append(UUID)
        disabled = [x for x in disabled if x != UUID]
    else:
        enabled = [x for x in enabled if x != UUID]
    ok = _gs_set(run, "enabled-extensions", enabled) and _gs_set(run, "disabled-extensions", disabled)
    return "pending" if ok else "error"


def migrate_old(home: str, major: int, run: Run = _run) -> bool:
    """Расширение со старым именем (до переименования программы): если оно было включено, включаем новое, старое удаляем.
    True - что-то изменилось (новый вид появится после повторного входа в систему)."""
    d = os.path.join(home, ".local/share/gnome-shell/extensions", OLD_UUID)
    enabled = _gs(run, "enabled-extensions")
    had = OLD_UUID in enabled
    if not had and not os.path.isdir(d):
        return False
    if had:
        enabled = [x for x in enabled if x != OLD_UUID]
        if UUID not in enabled:
            enabled.append(UUID)
        _gs_set(run, "enabled-extensions", enabled)
        install(home, major)
    try:
        shutil.rmtree(d)
    except OSError:
        pass
    return True


def uninstall(home: str, run: Run = _run) -> Tuple[bool, str]:
    set_enabled(False, run)
    d = ext_dir(home)
    try:
        shutil.rmtree(d)
    except FileNotFoundError:
        pass
    except OSError as e:
        return False, str(e)
    return True, ""
