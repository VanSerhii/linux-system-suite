# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Ядра и репозитории без GTK: версии ядер с размером и статусом, источники программ (PPA), команды удаления."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List

from . import sys_logic as sl
from . import appid

SOURCES_DIR = "/etc/apt/sources.list.d"
BACKUP_DIR = appid.BACKUP_ROOT
QUERY = ["dpkg-query", "-W", "-f=${Package}\t${Installed-Size}\t${db:Status-Abbrev}\n", "linux-*"]


@dataclass
class KernelVersion:
    version: str                 # 6.8.0-45
    pkgs: List[str]
    size: int                    # байт
    flavors: List[str] = field(default_factory=list)
    status: str = "old"          # active | newest | old

    @property
    def removable(self) -> bool:
        return self.status == "old"


def collect_kernels(dpkg_text: str, uname_r: str) -> List[KernelVersion]:
    """Группирует установленные пакеты ядер по версии. Новейшие сверху."""
    rows = []
    for ln in dpkg_text.splitlines():
        p = ln.split("\t")
        if len(p) >= 3 and p[2].strip().startswith("ii"):
            try:
                rows.append((p[0], int(p[1] or 0) * 1024))
            except ValueError:
                rows.append((p[0], 0))
    names = [r[0] for r in rows]
    status = {}
    for pkg, st in sl.classify_kernels(names, uname_r):
        ki = sl.kernel_info(pkg)
        if ki:
            # версия «active/newest» побеждает, если у неё есть и другие пакеты
            prev = status.get(ki[0])
            rank = {"active": 0, "newest": 1, "old": 2}
            if prev is None or rank[st] < rank[prev]:
                status[ki[0]] = st
    groups: Dict[str, KernelVersion] = {}
    for pkg, size in rows:
        ki = sl.kernel_info(pkg)
        if not ki:
            continue
        g = groups.setdefault(ki[0], KernelVersion(ki[0], [], 0, [], status.get(ki[0], "old")))
        g.pkgs.append(pkg)
        g.size += size
        if ki[1] and ki[1] not in g.flavors:
            g.flavors.append(ki[1])
    out = list(groups.values())
    out.sort(key=lambda g: sl._vkey(g.version), reverse=True)
    return out


def purge_script(kernels: List[KernelVersion]) -> str:
    """Только старые версии; активное и самое новое ядро удалить нельзя."""
    pkgs: List[str] = []
    for k in kernels:
        if not k.removable:
            raise ValueError(f"Ядро {k.version} нужно системе, удалять нельзя")
        pkgs += k.pkgs
    if not pkgs:
        raise ValueError("Нечего удалять")
    cmd = sl.purge_command(pkgs)
    return "DEBIAN_FRONTEND=noninteractive " + " ".join(cmd)


def extra_removals(sim_names: List[str], kernels: List[KernelVersion]) -> List[str]:
    """Пакеты из симуляции apt, которых нет среди пакетов выбранных ядер."""
    own = {p for k in kernels for p in k.pkgs}
    return sorted({n for n in sim_names if n not in own})


# ------------------------------------------------------------------ репозитории
@dataclass
class Source:
    fname: str
    kind: str                    # ppa | repo | system
    title: str
    uris: List[str]
    enabled: bool
    protected: bool


_PPA_RE = re.compile(r"https?://ppa\.launchpad(?:content)?\.net/([^/]+)/([^/]+)")


def _list_uris(text: str):
    uris, active = [], False
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith("#"):
            continue
        m = re.match(r"^deb(?:-src)?\s+(?:\[[^\]]*\]\s+)?(\S+)", s)
        if m:
            active = True
            if m.group(1) not in uris:
                uris.append(m.group(1))
    return uris, active


def _sources_uris(text: str):
    uris, enabled = [], True
    for ln in text.splitlines():
        s = ln.strip()
        if s.lower().startswith("uris:"):
            for u in s.split(":", 1)[1].split():
                if u not in uris:
                    uris.append(u)
        elif s.lower().startswith("enabled:") and s.split(":", 1)[1].strip().lower() in ("no", "false"):
            enabled = False
    return uris, enabled


def parse_source(fname: str, text: str) -> Source:
    if fname.endswith(".sources"):
        uris, enabled = _sources_uris(text)
    else:
        uris, enabled = _list_uris(text)
    prot = fname in sl.PROTECTED_SOURCES
    kind, title = "repo", ""
    for u in uris:
        m = _PPA_RE.match(u)
        if m:
            kind, title = "ppa", f"ppa:{m.group(1)}/{m.group(2)}"
            break
    if prot:
        kind = "system"
    if not title:
        host = re.sub(r"^https?://", "", uris[0]).split("/")[0] if uris else ""
        title = host or os.path.splitext(fname)[0]
    return Source(fname, kind, title, uris, enabled, prot)


def list_sources(directory: str = SOURCES_DIR) -> List[Source]:
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    out = []
    for n in names:
        if not n.endswith((".list", ".sources")) or n.startswith("."):
            continue
        try:
            with open(os.path.join(directory, n), encoding="utf-8", errors="replace") as fh:
                out.append(parse_source(n, fh.read()))
        except OSError:
            continue
    out.sort(key=lambda s: (s.protected is False, s.title.lower()))
    return out


def source_script(fname: str) -> str:
    """Копия файла в /var/backups, затем удаление и обновление списка пакетов."""
    sl.source_remove_command(fname)                      # проверка: защищён ли файл
    f = f"{SOURCES_DIR}/{fname}"
    q = sl.shell_quote
    return (f"mkdir -p {BACKUP_DIR} && cp -a -- {q(f)} {BACKUP_DIR}/ && rm -f -- {q(f)} && "
            f"(apt-get update || true)")
