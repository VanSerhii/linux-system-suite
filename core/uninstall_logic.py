# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Деинсталлятор без GTK: список установленных программ (APT, Snap, Flatpak), защита системных
пакетов, проверка «что ещё удалится», команды удаления и поиск остатков в домашней папке."""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from dataclasses import dataclass
from typing import Callable, List, Optional

from .sys_logic import find_leftovers, safe_leftover_targets

_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")
_SNAP_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_FLAT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# Пакеты, без которых система не загрузится или не будет работать: удалять нельзя ни при каких условиях.
PROTECTED_RE = re.compile(
    r"^(ubuntu-(desktop|minimal|standard|session|server|release-upgrader.*)|"
    r"linux-(image|modules|headers|generic|base|firmware).*|"
    r"systemd.*|libsystemd.*|udev|libc6.*|libc-bin|apt|apt-utils|dpkg|sudo|bash|coreutils|login|passwd|"
    r"grub.*|shim.*|initramfs-tools.*|gdm3|gnome-shell.*|gnome-session.*|network-manager.*|netplan.*|"
    r"xorg.*|xserver-xorg.*|wayland.*|mutter.*|dbus.*|polkit.*|policykit.*|pkexec|snapd|"
    r"python3|python3-minimal|libpython3.*|perl-base|util-linux|mount|e2fsprogs|ubuntu-keyring|"
    r"base-files|base-passwd|dash|diffutils|findutils|grep|gzip|sed|tar|init|ca-certificates|openssl|"
    r"mint-.*|mintsystem|mintupdate|mintinstall|mintsources|linuxmint-keyring|cinnamon.*|muffin.*|nemo.*|lightdm.*|slick-greeter)$")
SNAP_SYSTEM_RE = re.compile(r"^(core\d*|bare|snapd|gtk-common-themes|gnome-\d+-\d+-.*|mesa-\d+.*|kf\d+-.*|"
                            r"kde-frameworks-.*|gnome-.*-(platform|sdk)|snapd-desktop-integration)$")


@dataclass
class App:
    kind: str            # apt | snap | flatpak
    ident: str           # пакет / имя snap / идентификатор flatpak
    name: str            # название для человека
    version: str = ""
    size: int = 0        # байт
    icon: str = ""
    desktop: bool = False    # «обычная программа» (есть ярлык в меню)
    protected: bool = False  # системное: удалять нельзя
    targets: tuple = ()      # для портативных: что именно удалится (ярлык и файл/папка программы)
    leftover_id: str = ""    # по какому слову искать остатки в настройках

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.ident}"


# ---------------------------------------------------------------- разбор
def parse_dpkg_query(text: str):
    """`dpkg-query -W -f='${Package}\\t${Version}\\t${Installed-Size}\\t${Essential}\\t${Priority}\\t${db:Status-Abbrev}\\n'`
    -> [dict(pkg, version, size, essential, priority)] только установленные (статус ii)."""
    out = []
    for ln in text.splitlines():
        p = ln.split("\t")
        if len(p) < 6 or not p[5].strip().startswith("ii"):
            continue
        name = p[0].split(":")[0]
        if not _PKG_RE.match(name):
            continue
        out.append({"pkg": name, "version": p[1], "size": int(p[2]) * 1024 if p[2].isdigit() else 0,
                    "essential": p[3].strip().lower() == "yes", "priority": p[4].strip().lower()})
    return out


def parse_dpkg_S(text: str) -> dict:
    """`dpkg -S файл...` -> {путь: [пакеты]}."""
    out = {}
    for ln in text.splitlines():
        if ": /" not in ln:
            continue
        left, path = ln.split(": /", 1)
        pkgs = [x.strip().split(":")[0] for x in left.split(",")]
        out["/" + path.strip()] = [p for p in pkgs if _PKG_RE.match(p)]
    return out


def parse_desktop(text: str, lang: str = "ru") -> dict:
    """Нужные поля секции [Desktop Entry]: Name (на языке интерфейса, если есть), Icon, NoDisplay, Type."""
    d = {}
    inside = False
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("["):
            inside = ln == "[Desktop Entry]"
            continue
        if not inside or "=" not in ln or ln.startswith("#"):
            continue
        k, v = ln.split("=", 1)
        d[k.strip()] = v.strip()
    name = d.get(f"Name[{lang}]") or d.get("Name", "")
    return {"name": name, "icon": d.get("Icon", ""), "nodisplay": d.get("NoDisplay", "").lower() == "true"
            or d.get("Hidden", "").lower() == "true", "type": d.get("Type", "Application")}


def parse_snap_list(text: str):
    """`snap list` -> [(имя, версия, ревизия, заметки)]."""
    out = []
    for ln in text.splitlines()[1:]:
        c = ln.split()
        if len(c) >= 3 and _SNAP_RE.match(c[0]):
            out.append((c[0], c[1], c[2], c[-1] if len(c) >= 6 else ""))
    return out


_UNITS = {"B": 1, "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "KIB": 1024, "MIB": 1024 ** 2, "GIB": 1024 ** 3}


def parse_size(s: str) -> int:
    m = re.match(r"^\s*([\d.,]+)\s*([A-Za-z]*)", s or "")
    if not m:
        return 0
    return int(float(m.group(1).replace(",", ".")) * _UNITS.get(m.group(2).upper() or "B", 1))


def parse_flatpak(text: str):
    """`flatpak list --app --columns=application,name,version,size` (через табуляцию)."""
    out = []
    for ln in text.splitlines():
        p = ln.split("\t")
        if len(p) >= 2 and _FLAT_RE.match(p[0].strip()):
            out.append((p[0].strip(), p[1].strip(), p[2].strip() if len(p) > 2 else "",
                        parse_size(p[3]) if len(p) > 3 else 0))
    return out


def parse_remv(text: str) -> List[str]:
    """Пакеты из `apt-get -s remove|purge` (строки `Remv`/`Purg`)."""
    out = []
    for ln in text.splitlines():
        m = re.match(r"^(?:Remv|Purg)\s+(\S+)", ln)
        if m:
            n = m.group(1).split(":")[0]
            if _PKG_RE.match(n):
                out.append(n)
    return out


# ---------------------------------------------------------------- сбор списка
def _run(cmd, timeout=120) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def is_protected_apt(pkg: str, essential: bool = False, priority: str = "") -> bool:
    return essential or priority == "required" or bool(PROTECTED_RE.match(pkg))


def collect_apt(run: Callable = _run, apps_dir: str = "/usr/share/applications", lang: str = "ru") -> List[App]:
    rows = parse_dpkg_query(run(["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Installed-Size}\t"
                                 "${Essential}\t${Priority}\t${db:Status-Abbrev}\n"]))
    desk = {}
    try:
        files = [os.path.join(apps_dir, f) for f in os.listdir(apps_dir) if f.endswith(".desktop")]
    except OSError:
        files = []
    if files:
        owners = parse_dpkg_S(run(["dpkg", "-S", *files]))
        for path, pkgs in owners.items():
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    info = parse_desktop(fh.read(), lang)
            except OSError:
                continue
            if info["nodisplay"] or info["type"] != "Application" or not info["name"]:
                continue
            for p in pkgs:
                desk.setdefault(p, info)
    apps = []
    for r in rows:
        info = desk.get(r["pkg"])
        if info is not None and not r["size"]:
            r["size"] = dpkg_files_size(r["pkg"])
        apps.append(App("apt", r["pkg"], (info or {}).get("name") or r["pkg"], r["version"], r["size"],
                        (info or {}).get("icon", ""), info is not None,
                        is_protected_apt(r["pkg"], r["essential"], r["priority"])))
    return apps


def snapd_sizes(sock: str = "/run/snapd.socket") -> dict:
    """{имя snap: установленный размер в байтах} через сокет snapd (читается без прав root)."""
    import http.client
    import json
    import socket

    class _Conn(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(10)
            self.sock.connect(sock)
    try:
        c = _Conn("localhost")
        c.request("GET", "/v2/snaps")
        data = json.loads(c.getresponse().read().decode("utf-8", "replace"))
        return {x["name"]: int(x.get("installed-size", 0)) for x in data.get("result", []) if "name" in x}
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        return {}


def dpkg_files_size(pkg: str, info_dir: str = "/var/lib/dpkg/info") -> int:
    """Сумма размеров файлов пакета по его списку (если dpkg не знает Installed-Size)."""
    total = 0
    for name in (f"{pkg}.list", f"{pkg}:amd64.list", f"{pkg}:all.list"):
        try:
            with open(os.path.join(info_dir, name), encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    try:
                        st = os.lstat(ln.rstrip("\n"))
                    except OSError:
                        continue
                    if os.path.isfile(os.path.join("/", ln.rstrip("\n"))) and not os.path.islink(ln.rstrip("\n")):
                        total += st.st_size
            break
        except OSError:
            continue
    return total


def collect_snap(run: Callable = _run, snap_dir: str = "/var/lib/snapd/snaps",
                 sizes: Optional[dict] = None) -> List[App]:
    if sizes is None:
        sizes = snapd_sizes()
    apps = []
    for name, ver, rev, notes in parse_snap_list(run(["snap", "list"])):
        system = bool(SNAP_SYSTEM_RE.match(name)) or "base" in notes.split(",") or "snapd" in notes.split(",")
        size = sizes.get(name, 0)
        if not size:
            try:
                size = os.stat(os.path.join(snap_dir, f"{name}_{rev}.snap")).st_size
            except OSError:
                size = 0
        apps.append(App("snap", name, name, ver, size, name, not system, system))
    return apps


def collect_flatpak(run: Callable = _run) -> List[App]:
    text = run(["flatpak", "list", "--app", "--columns=application,name,version,size"])
    return [App("flatpak", aid, name, ver, size, aid, True, False) for aid, name, ver, size in parse_flatpak(text)]


# ---------------------------------------------------------------- портативные программы
PORTABLE_BASES = ("Applications", "Apps", "AppImages", "opt", ".local/opt")
PORTABLE_DIRS_FOR_FILES = PORTABLE_BASES + (".local/bin", "bin", "Downloads", "Desktop", "")


def _exec_path(exec_line: str, home: str) -> str:
    """Путь к запускаемому файлу из строки Exec= (без env, аргументов и кавычек)."""
    try:
        parts = shlex.split(exec_line)
    except ValueError:
        return ""
    parts = [x for x in parts if x != "env" and "=" not in x.split("/")[0]]
    if not parts:
        return ""
    path = os.path.expanduser(parts[0].replace("$HOME", home))
    return path if os.path.isabs(path) else ""


def portable_payload(exec_path: str, home: str) -> str:
    """Что удалять вместе с ярлыком: файл .AppImage или папку программы прямо внутри ~/Applications, ~/opt и т. п.
    Пустая строка - место незнакомое, такую программу не предлагаем."""
    home = os.path.realpath(home)
    p = os.path.realpath(exec_path)
    if not os.path.isfile(p) or not p.startswith(home + os.sep):
        return ""
    rel = os.path.relpath(p, home)
    top = rel.split(os.sep)
    for base in PORTABLE_BASES:
        b = base.split("/")
        if top[:len(b)] == b and len(top) > len(b) + 1:
            return os.path.join(home, *b, top[len(b)])          # папка программы
    if p.lower().endswith(".appimage") and os.path.dirname(p) in {
            os.path.join(home, d) if d else home for d in PORTABLE_DIRS_FOR_FILES}:
        return p
    for base in PORTABLE_BASES:
        if os.path.dirname(p) == os.path.join(home, base) and p.lower().endswith(".appimage"):
            return p
    return ""


def collect_portable(home: str, lang: str = "ru") -> List[App]:
    from .cleaner_logic import dir_stats
    apps = {}
    appdir = os.path.join(home, ".local", "share", "applications")
    try:
        entries = sorted(os.listdir(appdir))
    except OSError:
        entries = []
    for fn in entries:
        if not fn.endswith(".desktop"):
            continue
        dfile = os.path.join(appdir, fn)
        try:
            with open(dfile, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        info = parse_desktop(text, lang)
        exec_line = next((ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("Exec=")), "")
        payload = portable_payload(_exec_path(exec_line, home), home) if exec_line else ""
        if not payload or info["nodisplay"]:
            continue
        apps[payload] = (info, dfile)
    for base in PORTABLE_DIRS_FOR_FILES:
        d = os.path.join(home, base) if base else home
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n.lower().endswith(".appimage") and os.path.isfile(os.path.join(d, n)):
                pl = portable_payload(os.path.join(d, n), home)
                if pl and pl not in apps:
                    apps[pl] = ({"name": n[:-9], "icon": ""}, "")
    out = []
    for payload, (info, dfile) in sorted(apps.items()):
        size = dir_stats(payload)[0] if os.path.isdir(payload) else os.path.getsize(payload)
        stem = os.path.splitext(os.path.basename(payload))[0].lower().split("-")[0].split("_")[0]
        targets = tuple(x for x in (dfile, payload) if x)
        out.append(App("portable", payload, info.get("name") or os.path.basename(payload), "", size,
                       "", True, False, targets, stem))
    return out


def portable_targets_ok(targets, home: str) -> bool:
    """Каждая цель - внутри домашней папки, не сама папка из списка баз и не ссылка за её пределы."""
    home_r = os.path.realpath(home)
    bad = {home_r} | {os.path.join(home_r, b) for b in PORTABLE_DIRS_FOR_FILES + (".local/share/applications",)}
    for t in targets:
        parent = os.path.realpath(os.path.dirname(t))
        if not (parent + os.sep).startswith(home_r + os.sep) or os.path.join(parent, os.path.basename(t)) in bad:
            return False
        if os.path.basename(t) in ("", ".", ".."):
            return False
    return bool(targets)


def collect_all(lang: str = "ru") -> List[App]:
    return collect_apt(lang=lang) + collect_snap() + collect_flatpak() + collect_portable(os.path.expanduser("~"), lang)


# ---------------------------------------------------------------- фильтры и сводка
def filter_apps(apps, query: str = "", kinds=None, show_system: bool = False):
    q = query.strip().lower()
    out = []
    for a in apps:
        if kinds and a.kind not in kinds:
            continue
        if not show_system and not a.desktop:
            continue
        if q and q not in a.name.lower() and q not in a.ident.lower():
            continue
        out.append(a)
    return out


def sort_apps(apps, by: str = "name"):
    if by == "size":
        return sorted(apps, key=lambda a: (-a.size, a.name.lower()))
    return sorted(apps, key=lambda a: (a.name.lower(), a.ident))


def summary(apps):
    """(программ с ярлыком, всего пакетов, байт у программ с ярлыком)."""
    dk = [a for a in apps if a.desktop]
    return len(dk), len(apps), sum(a.size for a in dk)


# ---------------------------------------------------------------- удаление
def blocked_names(names) -> List[str]:
    """Из списка пакетов, которые собирается удалить apt, - те, что удалять нельзя."""
    return sorted({n for n in names if PROTECTED_RE.match(n)})


def simulate_command(pkgs, purge: bool) -> List[str]:
    for p in pkgs:
        if not _PKG_RE.match(p):
            raise ValueError(f"Недопустимое имя пакета: {p}")
    return ["apt-get", "-s", "purge" if purge else "remove", *pkgs]


def build_remove(apps, purge: bool, home: Optional[str] = None):
    """[(нужен_root, bash-скрипт)] для выбранных программ. Защищённые - ValueError."""
    apt, snap, flat, port = [], [], [], []
    for a in apps:
        if a.protected:
            raise ValueError(f"{a.name}: системный пакет, удалять нельзя")
        if a.kind == "portable":
            if not portable_targets_ok(a.targets, home or os.path.expanduser("~")):
                raise ValueError(f"{a.name}: небезопасный путь, удаление отменено")
            port += list(a.targets)
            continue
        if a.kind == "apt" and _PKG_RE.match(a.ident):
            apt.append(a.ident)
        elif a.kind == "snap" and _SNAP_RE.match(a.ident):
            snap.append(a.ident)
        elif a.kind == "flatpak" and _FLAT_RE.match(a.ident):
            flat.append(a.ident)
        else:
            raise ValueError(f"Недопустимое имя: {a.ident}")
    root_parts = []
    if apt:
        root_parts.append("DEBIAN_FRONTEND=noninteractive apt-get -y " + ("purge " if purge else "remove ")
                          + " ".join(apt))
    for s in snap:
        root_parts.append("snap remove " + ("--purge " if purge else "") + s)
    jobs = []
    if root_parts:
        jobs.append((True, "rc=0; " + "; ".join(f"( {p} ) || rc=1" for p in root_parts) + "; exit $rc"
                     if len(root_parts) > 1 else root_parts[0]))
    if flat:
        jobs.append((False, "flatpak uninstall -y --noninteractive " + ("--delete-data " if purge else "")
                     + " ".join(flat)))
    if port:
        jobs.append((False, "rm -rf -- " + " ".join(shlex.quote(p) for p in port)))
    return jobs


# ---------------------------------------------------------------- остатки
def leftover_bases(home: str):
    return [os.path.join(home, p) for p in (".config", ".cache", ".local/share", ".var/app", "snap")]


def find_app_leftovers(app: App, home: str) -> List[str]:
    """Личные данные программы. Каждая программа ищется только в «своих» местах, чтобы не задеть
    данные другой копии (например, Flatpak-версию при удалении deb-пакета)."""
    found: List[str] = []
    if app.kind == "portable" and len(app.leftover_id) >= 3:
        found += find_leftovers(app.leftover_id, [os.path.join(home, p) for p in (".config", ".cache", ".local/share")])
    if app.kind in ("apt", "snap"):
        found += find_leftovers(app.ident, [os.path.join(home, p) for p in (".config", ".cache", ".local/share")])
    if app.kind == "snap":
        p = os.path.join(home, "snap", app.ident)
        if os.path.isdir(p):
            found.append(p)
    if app.kind == "flatpak":
        p = os.path.join(home, ".var", "app", app.ident)
        if os.path.isdir(p):
            found.append(p)
    return safe_leftover_targets(found, leftover_bases(home))


def cmd_delete_leftovers(paths, home: str) -> str:
    ok = safe_leftover_targets(paths, leftover_bases(home))
    if not ok:
        raise ValueError("Нечего удалять")
    return "rm -rf -- " + " ".join(shlex.quote(p) for p in ok)


