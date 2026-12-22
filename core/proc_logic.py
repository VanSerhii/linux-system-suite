# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""ОЗУ и процессы без GTK: чтение /proc, группировка процессов по программам, безопасное завершение."""
from __future__ import annotations

import os
import re
import signal
from dataclasses import dataclass, field
from typing import Dict, List, Optional

PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
HZ = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
# Без этих процессов рабочий стол или система перестанут работать - их не закрываем
PROTECTED = {"systemd", "systemd-journal", "systemd-logind", "systemd-udevd", "dbus-daemon", "dbus-broker", "gdm3",
             "gdm-session-wor", "gdm-wayland-ses", "gdm-x-session", "gnome-shell", "gnome-session-b", "gnome-session-c",
             "Xorg", "Xwayland", "mutter", "pipewire", "wireplumber", "pulseaudio", "NetworkManager", "polkitd",
             "login", "sshd", "init", "gnome-keyring-d", "ibus-daemon", "kwin_x11", "kwin_wayland", "plasmashell",
             "Xorg.bin", "snapd", "udisksd", "upowerd", "cupsd", "bluetoothd", "wpa_supplicant", "agetty"}
WRAPPERS = {"python", "python3", "java", "node", "perl", "ruby", "bash", "sh", "electron"}


@dataclass
class Proc:
    pid: int
    ppid: int
    name: str
    uid: int
    mem: int              # байт, приблизительно "личная" память процесса
    ticks: int            # utime+stime
    cmd: List[str] = field(default_factory=list)


@dataclass
class Group:
    name: str             # имя процесса (или «понятное» имя, если программа найдена в меню)
    pids: List[int]
    mem: int
    cpu: float
    count: int
    mine: bool
    protected: bool
    title: str = ""       # человеческое название из меню приложений, например «Калькулятор»
    icon: str = ""
    names: set = field(default_factory=set)   # имена процессов группы (для перепроверки перед завершением)
    members: list = field(default_factory=list)   # [(pid, имя, память, cpu%)] - что входит в программу

    @property
    def label(self) -> str:
        return self.title or self.name

    @property
    def closable(self) -> bool:
        return self.mine and not self.protected


def parse_meminfo(text: str) -> dict:
    kv = {}
    for ln in text.splitlines():
        k, _, v = ln.partition(":")
        p = v.split()
        if p and p[0].isdigit():
            kv[k.strip()] = int(p[0]) * 1024
    total = kv.get("MemTotal", 0)
    avail = kv.get("MemAvailable", kv.get("MemFree", 0))
    st, sf = kv.get("SwapTotal", 0), kv.get("SwapFree", 0)
    return {"total": total, "available": avail, "used": max(0, total - avail), "swap_total": st,
            "swap_used": max(0, st - sf)}


def _parse_stat(text: str):
    """(имя, ppid, utime+stime) из /proc/PID/stat; имя в скобках может содержать пробелы."""
    a, b = text.find("("), text.rfind(")")
    if a < 0 or b < 0:
        return None
    rest = text[b + 2:].split()
    try:
        return text[a + 1:b], int(rest[1]), int(rest[11]) + int(rest[12])
    except (IndexError, ValueError):
        return None


def read_procs(proc: str = "/proc") -> List[Proc]:
    out = []
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        base = os.path.join(proc, n)
        try:
            with open(os.path.join(base, "stat"), encoding="utf-8", errors="replace") as fh:
                st = _parse_stat(fh.read())
            if st is None:
                continue
            with open(os.path.join(base, "statm"), encoding="utf-8") as fh:
                m = fh.read().split()
            mem = max(0, int(m[1]) - int(m[2])) * PAGE
            uid = os.stat(base).st_uid
            try:
                with open(os.path.join(base, "cmdline"), "rb") as fh:
                    cmd = [x.decode("utf-8", "replace") for x in fh.read().split(b"\0") if x]
            except OSError:
                cmd = []
        except (OSError, ValueError, IndexError):
            continue
        if not cmd and not mem:         # потоки ядра
            continue
        out.append(Proc(int(n), st[1], st[0], uid, mem, st[2], cmd))
    return out


def display_name(p: Proc) -> str:
    if p.name in WRAPPERS and len(p.cmd) > 1:
        for a in p.cmd[1:]:
            if not a.startswith("-"):
                return os.path.basename(a) or p.name
    return p.name


APP_DIRS = ("/usr/share/applications", "/var/lib/flatpak/exports/share/applications",
            "~/.local/share/flatpak/exports/share/applications", "~/.local/share/applications",
            "/var/lib/snapd/desktop/applications")
_SKIP_EXEC = {"env", "flatpak", "run", "snap", "sh", "bash", "gtk-launch", "sudo", "pkexec"}


def _norm(k: str) -> str:
    k = k.lower().strip()
    for suf in ("-stable", "-bin", ".real", ".bin", "-wrapper", ".desktop"):
        if k.endswith(suf):
            k = k[: -len(suf)]
    return k


def build_app_index(dirs=APP_DIRS, lang: str = "ru") -> Dict[str, tuple]:
    """Ключи (имя запускаемого файла, класс окна, имя ярлыка) -> (название, значок) из меню приложений."""
    idx: Dict[str, tuple] = {}
    for d in dirs:
        d = os.path.expanduser(d)
        try:
            files = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in files:
            if not fn.endswith(".desktop"):
                continue
            try:
                with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
            except OSError:
                continue
            kv, inside = {}, False
            for ln in txt.splitlines():
                t = ln.strip()
                if t.startswith("["):
                    inside = t == "[Desktop Entry]"
                elif inside and "=" in t and not t.startswith("#"):
                    k, v = t.split("=", 1)
                    kv[k.strip()] = v.strip()
            if kv.get("Type", "Application") != "Application" or kv.get("NoDisplay", "").lower() == "true":
                continue
            name = kv.get(f"Name[{lang}]") or kv.get("Name") or ""
            if not name:
                continue
            info = (name, kv.get("Icon", ""))
            keys = [fn[:-8], kv.get("StartupWMClass", "")]
            try:
                parts = [a for a in re.split(r"\s+", kv.get("Exec", "")) if a and not a.startswith("%")]
            except ValueError:
                parts = []
            for a in parts:
                b = os.path.basename(a.strip("\"'"))
                if b and b not in _SKIP_EXEC and not b.startswith("-") and "=" not in b:
                    keys.append(b)
                    break
            for k in keys:
                if k:
                    idx.setdefault(_norm(k), info)
                    idx.setdefault(_norm(k.split(".")[-1]), info)
    return idx


def lookup_app(p: "Proc", idx: Dict[str, tuple]) -> Optional[tuple]:
    cands = [p.name, display_name(p)]
    if p.cmd:
        cands.append(os.path.basename(p.cmd[0]))
        for a in p.cmd[:3]:
            m = re.search(r"/(?:snap|app)/([^/]+)/", a)
            if m:
                cands.append(m.group(1))
    for c in cands:
        n = _norm(c)
        if n in idx:
            return idx[n]
    for c in cands[:1]:       # google-chrome-stable <- процесс «chrome»: единственный ключ с таким окончанием
        n = _norm(c)
        if len(n) >= 4:
            hits = {v for k, v in idx.items() if k.endswith("-" + n) or k.endswith("." + n)}
            if len(hits) == 1:
                return next(iter(hits))
    for c in cands:           # comm обрезается ядром до 15 символов
        n = _norm(c)
        if len(n) >= 15:
            for k, v in idx.items():
                if k.startswith(n):
                    return v
    return None


def describe(p: "Proc") -> str:
    """Что именно делает процесс: скрипт, режим работы или короткая командная строка."""
    args = p.cmd[1:] if p.cmd else []
    for a in args:
        if a.startswith("--type="):
            return a                                    # у браузеров: --type=renderer, gpu-process, ...
    for a in args:
        if not a.startswith("-"):
            parts = [x for x in a.split("/") if x]
            return "/".join(parts[-2:]) if parts else a
    for a in args:
        if a.startswith("--") and len(a) > 2:
            return a
    return os.path.dirname(p.cmd[0]) if p.cmd and "/" in p.cmd[0] else ""


def ancestors(procs: List[Proc], pid: int) -> set:
    by = {p.pid: p for p in procs}
    out, cur = set(), pid
    while cur in by and cur not in out:
        out.add(cur)
        cur = by[cur].ppid
    return out


def group_procs(procs: List[Proc], prev: Optional[Dict[int, int]] = None, dt: float = 0.0, own_uid: Optional[int] = None,
                own_pid: Optional[int] = None, index: Optional[Dict[str, tuple]] = None) -> List[Group]:
    """Объединяет процессы одной программы (у браузера их десятки). cpu - в % одного ядра за интервал dt."""
    own_uid = os.getuid() if own_uid is None else own_uid
    own_pid = os.getpid() if own_pid is None else own_pid
    shield = ancestors(procs, own_pid)
    groups: Dict[tuple, Group] = {}
    by_pid = {p.pid: p for p in procs}
    found: Dict[int, Optional[tuple]] = {}

    def app_of(p: Proc, depth: int = 0) -> Optional[tuple]:
        if p.pid in found:
            return found[p.pid]
        r = lookup_app(p, index) if index else None
        par = by_pid.get(p.ppid)
        if r is None and par is not None and par.uid == p.uid and depth < 4 and par.pid > 1:
            # помощники программы (вкладки браузера и т.п.) лежат рядом с главным файлом или называются так же
            same_dir = p.cmd and par.cmd and os.path.dirname(p.cmd[0]) == os.path.dirname(par.cmd[0]) \
                and os.path.dirname(p.cmd[0]) not in ("", "/usr/bin", "/bin")
            if same_dir or p.name.startswith(par.name):
                r = app_of(par, depth + 1)
        found[p.pid] = r
        return r

    for p in procs:
        name = display_name(p)
        app = app_of(p)
        key = (app[0] if app else name, p.uid)
        g = groups.get(key)
        if g is None:
            g = groups[key] = Group(name, [], 0, 0.0, 0, p.uid == own_uid,
                                    p.name in PROTECTED or p.pid <= 1, app[0] if app else "", app[1] if app else "")
        g.names.add(name)
        if p.name in PROTECTED or p.pid <= 1:
            g.protected = True
        g.pids.append(p.pid)
        g.mem += p.mem
        g.count += 1
        if p.pid in shield:
            g.protected = True
        pc = 0.0
        if prev and dt > 0 and p.pid in prev:
            pc = max(0, p.ticks - prev[p.pid]) / HZ / dt * 100
            g.cpu += pc
        g.members.append((p.pid, name, p.mem, pc, describe(p)))
    for g in groups.values():
        g.members.sort(key=lambda m: -m[2])
    return sorted(groups.values(), key=lambda g: -g.mem)


def can_terminate(p: Proc, own_uid: int, own_pid: int, procs: List[Proc]) -> Optional[str]:
    if p.pid <= 1:
        return "system"
    if p.uid != own_uid:
        return "other"
    if p.name in PROTECTED:
        return "system"
    if p.pid in ancestors(procs, own_pid):
        return "self"
    return None


def terminate(group: Group, sig: int = signal.SIGTERM, proc: str = "/proc", own_uid: Optional[int] = None,
              own_pid: Optional[int] = None) -> tuple:
    """Посылает сигнал всем процессам группы, предварительно перепроверив каждый (защита от повторного PID).
    -> (послано, отказано)."""
    own_uid = os.getuid() if own_uid is None else own_uid
    own_pid = os.getpid() if own_pid is None else own_pid
    procs = read_procs(proc)
    want = set(group.pids)
    sent = denied = 0
    for p in procs:
        if p.pid not in want or display_name(p) not in (group.names or {group.name}):
            continue
        if can_terminate(p, own_uid, own_pid, procs):
            denied += 1
            continue
        try:
            os.kill(p.pid, sig)
            sent += 1
        except OSError:
            denied += 1
    return sent, denied


def alive(group: Group, proc: str = "/proc") -> int:
    want = set(group.pids)
    return sum(1 for p in read_procs(proc) if p.pid in want and display_name(p) in (group.names or {group.name}))
