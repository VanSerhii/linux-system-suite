# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Виджет для панели Cinnamon (Linux Mint): апплет ставится в профиль пользователя, права администратора не нужны.
Все команды идут через переданную функцию run(argv) -> (код, вывод), поэтому логика проверяется тестами без Cinnamon."""
from __future__ import annotations

import ast
import hashlib
import os
import re
import shutil
import subprocess
from typing import Callable, Dict, List, Optional, Tuple

UUID = "suite-widget@linux-system-suite"
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cinnamon_applet_src")
FILES = ("applet.js", "metadata.json")
MIN_MAJOR = 5
STAMP = ".suite-stamp"
KEY = ("org.cinnamon", "enabled-applets")

Run = Callable[[List[str]], Tuple[int, str]]


def _run(argv: List[str]) -> Tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def detect(run: Run = _run, env: Optional[Dict[str, str]] = None, which: Callable[[str], object] = shutil.which) -> Dict[str, object]:
    """{cinnamon, version, major, supported}: рабочий стол определяется автоматически."""
    env = os.environ if env is None else env
    desk = (env.get("XDG_CURRENT_DESKTOP") or "").upper()
    info: Dict[str, object] = {"cinnamon": "CINNAMON" in desk, "version": "", "major": 0, "supported": False}
    if which("cinnamon"):
        rc, out = run(["cinnamon", "--version"])
        m = re.search(r"(\d+)\.(\d+)", out) if rc == 0 else None
        if m:
            info["version"] = m.group(0)
            info["major"] = int(m.group(1))
    info["supported"] = bool(info["cinnamon"] and info["major"] >= MIN_MAJOR)
    return info


def applet_dir(home: str) -> str:
    return os.path.join(home, ".local/share/cinnamon/applets", UUID)


def bundle_hash() -> str:
    h = hashlib.sha256()
    for f in FILES:
        with open(os.path.join(SRC, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def installed(home: str) -> bool:
    d = applet_dir(home)
    return all(os.path.exists(os.path.join(d, f)) for f in FILES)


def stale(home: str) -> bool:
    if not installed(home):
        return False
    try:
        with open(os.path.join(applet_dir(home), STAMP), encoding="utf-8") as fh:
            return fh.read().strip() != bundle_hash()
    except OSError:
        return True


def install(home: str) -> Tuple[bool, str]:
    d = applet_dir(home)
    try:
        os.makedirs(d, exist_ok=True)
        for f in FILES:
            shutil.copyfile(os.path.join(SRC, f), os.path.join(d, f + ".tmp"))
            os.replace(os.path.join(d, f + ".tmp"), os.path.join(d, f))
        with open(os.path.join(d, STAMP), "w", encoding="utf-8") as fh:
            fh.write(bundle_hash())
    except OSError as e:
        return False, str(e)
    return True, ""


# ---------- включение: запись вида «panel1:right:3:uuid:12» в настройке org.cinnamon enabled-applets ----------
def parse_list(text: str) -> List[str]:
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


def _get(run: Run) -> Optional[List[str]]:
    rc, out = run(["gsettings", "get", *KEY])
    return parse_list(out) if rc == 0 else None


def _set(run: Run, items: List[str]) -> bool:
    return run(["gsettings", "set", *KEY, format_list(items)])[0] == 0


def entry_for(items: List[str]) -> str:
    """Новая запись на ту же панель, что и у остальных апплетов (справа, после последнего), с неиспользованным номером."""
    panel, order, ids = "panel1", -1, [0]
    for it in items:
        p = it.split(":")
        if len(p) >= 5:
            panel = p[0] if p[1] == "right" or order < 0 else panel
            if p[1] == "right" and p[2].isdigit():
                order = max(order, int(p[2]))
            if p[4].isdigit():
                ids.append(int(p[4]))
    return f"{panel}:right:{order + 1}:{UUID}:{max(ids) + 1}"


def enabled(run: Run = _run) -> bool:
    return any(f":{UUID}:" in x for x in (_get(run) or []))


def set_enabled(on: bool, run: Run = _run) -> str:
    """'done' - применено сразу (Cinnamon подхватывает апплеты на лету); 'error' - не удалось."""
    items = _get(run)
    if items is None:
        return "error"
    has = any(f":{UUID}:" in x for x in items)
    if on and not has:
        items.append(entry_for(items))
    elif not on and has:
        items = [x for x in items if f":{UUID}:" not in x]
    else:
        return "done"
    return "done" if _set(run, items) else "error"


def reload(run: Run = _run) -> bool:
    """Перезагрузить апплет, чтобы подхватить обновлённый файл (без выхода из сеанса)."""
    return run(["gdbus", "call", "--session", "--dest", "org.Cinnamon.LookingGlass", "--object-path", "/org/Cinnamon/LookingGlass",
                "--method", "org.Cinnamon.LookingGlass.ReloadExtension", UUID, "APPLET"])[0] == 0


def uninstall(home: str, run: Run = _run) -> Tuple[bool, str]:
    set_enabled(False, run)
    try:
        shutil.rmtree(applet_dir(home))
    except FileNotFoundError:
        pass
    except OSError as e:
        return False, str(e)
    return True, ""
