# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Компоненты, нужные программе: что установлено, чего не хватает и как это поставить одной командой."""
from __future__ import annotations

import importlib.util
import re
import shutil
from dataclasses import dataclass
from typing import Callable, List, Tuple

REQUIRED, RECOMMENDED, OPTIONAL = "required", "recommended", "optional"


@dataclass(frozen=True)
class Component:
    id: str
    pkg: str                 # пакет apt
    bins: Tuple[str, ...]    # программы, по которым определяем «установлено»
    level: str
    mod: str = ""            # модуль Python, если компонент - библиотека (проверяется вместо программ)
    kind: str = "apt"        # "apt" - пакет, ставится через apt; "widget" - виджет верхней панели GNOME, ставится самой программой


# порядок = порядок в окне
COMPONENTS: Tuple[Component, ...] = (
    Component("parted", "parted", ("parted", "partprobe"), REQUIRED),
    Component("util", "util-linux", ("lsblk", "sfdisk", "blkid", "wipefs", "losetup"), REQUIRED),
    Component("polkit", "policykit-1", ("pkexec",), REQUIRED),
    Component("e2fs", "e2fsprogs", ("e2fsck", "resize2fs", "tune2fs", "mkfs.ext4"), REQUIRED),
    Component("gdisk", "gdisk", ("sgdisk",), RECOMMENDED),
    Component("ntfs", "ntfs-3g", ("ntfsresize", "ntfsfix", "mkfs.ntfs"), RECOMMENDED),
    Component("fat", "dosfstools", ("mkfs.vfat", "fsck.vfat"), RECOMMENDED),
    Component("exfat", "exfatprogs", ("mkfs.exfat", "fsck.exfat"), RECOMMENDED),
    Component("udisks", "udisks2", ("udisksctl",), RECOMMENDED),
    Component("smart", "smartmontools", ("smartctl",), RECOMMENDED),
    Component("ddrescue", "gddrescue", ("ddrescue",), RECOMMENDED),
    Component("testdisk", "testdisk", ("photorec", "testdisk"), RECOMMENDED),
    Component("rclone", "rclone", ("rclone",), RECOMMENDED),   # облачные копии
    Component("crypto", "python3-cryptography", (), RECOMMENDED, "cryptography"),   # шифрование копий
    Component("hfs", "hfsprogs", ("mkfs.hfsplus",), OPTIONAL),
    Component("apfs", "apfs-fuse", ("apfs-fuse",), OPTIONAL),   # собирается из исходников
    Component("flatpak", "flatpak", ("flatpak",), OPTIONAL),
    Component("gnome", "", (), OPTIONAL, kind="widget"),        # расширение GNOME Shell: состояние определяет gnome_ext
)
# apfs-fuse нет в репозиториях Ubuntu (а fsapfsmount из Ubuntu собран без FUSE) - собираем из исходников
APFS_BUILD_PKGS = ("git", "cmake", "g++", "make", "fuse3", "libfuse3-dev", "libbz2-dev", "zlib1g-dev", "libattr1-dev")
APFS_REPO = "https://github.com/sgan81/apfs-fuse.git"
APFS_BUILD = (
    "T=$(mktemp -d) && cd \"$T\" && git clone --depth 1 --recursive " + APFS_REPO + " src && cd src && "
    "mkdir -p build && cd build && cmake -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_CXX_FLAGS=\"-include cstdint -include cstring -include cstdlib -Wno-error\" .. && make -j\"$(nproc)\" && install -m 0755 apfs-fuse /usr/local/bin/apfs-fuse && "
    "cd / && rm -rf \"$T\""
)
_PKGS = {c.pkg for c in COMPONENTS if c.id != "apfs" and c.kind == "apt"}
_PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def missing(have: Callable[[str], object] = shutil.which, has_mod: Callable[[str], object] = _has_module) -> List[Component]:
    """Компоненты, у которых не нашлась хотя бы одна нужная программа (или нужный модуль Python)."""
    return [c for c in COMPONENTS if c.kind == "apt" and (not all(have(b) for b in c.bins) or (c.mod and not has_mod(c.mod)))]


def need_attention(have: Callable[[str], object] = shutil.which, has_mod: Callable[[str], object] = _has_module) -> List[Component]:
    """Недостающее, без чего часть функций не работает (обязательные и рекомендуемые)."""
    return [c for c in missing(have, has_mod) if c.level in (REQUIRED, RECOMMENDED)]


def by_level(items: List[Component]) -> dict:
    out = {REQUIRED: [], RECOMMENDED: [], OPTIONAL: []}
    for c in items:
        out[c.level].append(c)
    return out


def install_script(items: List[Component]) -> str:
    """Команда установки только из известных пакетов (произвольные имена не принимаются)."""
    pkgs = []
    build = False
    for c in items:
        if c.id == "apfs":
            build = True
            pkgs.extend(p for p in APFS_BUILD_PKGS if p not in pkgs)
            continue
        if c.pkg not in _PKGS or not _PKG_RE.match(c.pkg):
            raise ValueError(f"Неизвестный пакет: {c.pkg}")
        if c.pkg not in pkgs:
            pkgs.append(c.pkg)
    if not pkgs:
        raise ValueError("Нечего устанавливать")
    s = ("export DEBIAN_FRONTEND=noninteractive; (apt-get update || true); "
         "apt-get install -y --no-install-recommends " + " ".join(pkgs))
    if build:
        s += " && " + APFS_BUILD
    return s


def shell_script_text() -> str:
    """Текст tools/install_deps.sh - тот же набор пакетов для установки вручную."""
    pk = " ".join(c.pkg for c in COMPONENTS if c.id != "apfs" and c.kind == "apt") + " " + " ".join(APFS_BUILD_PKGS)
    return ("#!/bin/sh\n# Устанавливает все компоненты, которые использует Linux System Suite.\n"
            "# Запуск: sudo ./tools/install_deps.sh\nset -e\n[ \"$(id -u)\" = 0 ] || { echo 'Запустите через sudo'; exit 1; }\n"
            "export DEBIAN_FRONTEND=noninteractive\napt-get update || true\n"
            f"apt-get install -y --no-install-recommends {pk}\n"
            f"command -v apfs-fuse >/dev/null || ( {APFS_BUILD} )\necho 'Готово'\n")
