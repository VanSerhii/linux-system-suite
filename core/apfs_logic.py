# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Просмотр дисков macOS (APFS) на Linux: подключение только для чтения через apfs-fuse (собирается из исходников в окне «Компоненты»)."""
from __future__ import annotations

import re
import shlex
from typing import Optional

TOOL = "apfs-fuse"
PACKAGE = "apfs-fuse"
_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")
_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def mountdir(dev: str, user: str) -> str:
    """Постоянное место подключения: /run/media/<пользователь>/apfs-<имя раздела> (его видит файловый менеджер)."""
    if not _DEV.match(dev) or ".." in dev:
        raise ValueError("Недопустимое имя устройства")
    if not _USER.match(user or ""):
        raise ValueError("Недопустимое имя пользователя")
    return f"/run/media/{user}/apfs-{dev.rsplit('/', 1)[-1]}"


def mounted_at(mounts_text: str, target: str) -> bool:
    """Есть ли подключённые тома APFS в нашей папке (каждый том - своя подпапка volN)."""
    for ln in mounts_text.splitlines():
        p = ln.split()
        if len(p) >= 3 and p[2].startswith("fuse"):
            m = p[1].replace("\\040", " ")
            if m == target or m.startswith(target + "/"):
                return True
    return False


_TARGET = re.compile(r"^/run/media/[A-Za-z0-9_][A-Za-z0-9_.-]*/apfs-[A-Za-z0-9_.-]+$")
MAX_VOLUMES = 8
# подключённые тома внутри нашей папки (по /proc/self/mounts; сама папка точкой монтирования не является)
_LIST = "awk -v p={d}/ 'index($2,p)==1{{print $2}}' /proc/self/mounts"


def mount_script(dev: str, target: str) -> str:
    """Подключение только для чтения. В одном контейнере APFS несколько томов: пробуем номера 0..7,
    каждый том - в свою папку volN (apfs-fuse открывает один том за раз: ключ -v)."""
    if not _DEV.match(dev) or ".." in dev:
        raise ValueError("Недопустимое имя устройства")
    if not _TARGET.match(target):
        raise ValueError("Недопустимая папка подключения")
    d, q, t = shlex.quote(target), shlex.quote(dev), TOOL
    user = shlex.quote(target.split("/")[3])
    own = f"-o uid=$(id -u {user}),gid=$(id -g {user}),allow_other"
    return (
        f"command -v {t} >/dev/null || {{ echo 'Не установлена программа {t} (пакет {PACKAGE})'; exit 1; }}; "
        f"if {_LIST.format(d=d)} | grep -q .; then echo 'Уже подключено'; exit 1; fi; "
        f"mkdir -p {d} || exit 1; N=0; FIRST=; LOG=$(mktemp); "
        f"for i in $(seq 0 {MAX_VOLUMES - 1}); do V={d}/vol$i; mkdir -p \"$V\"; "
        f"if {t} -v $i {own} {q} \"$V\" >\"$LOG\" 2>&1 || {t} -v $i -o allow_other {q} \"$V\" >\"$LOG\" 2>&1 || {t} -v $i {q} \"$V\" >\"$LOG\" 2>&1; then "
        f"N=$((N+1)); else [ -n \"$FIRST\" ] || FIRST=$(cat \"$LOG\"); rmdir \"$V\" 2>/dev/null; break; fi; done; "
        f"rm -f \"$LOG\"; sleep 1; "
        f"if [ \"$N\" -eq 0 ]; then echo \"$FIRST\"; rmdir {d} 2>/dev/null; exit 1; fi; "
        f"{_LIST.format(d=d)} | grep -q . || {{ echo 'Не удалось подключить диск'; exit 1; }}"
    )


def unmount_script(target: str) -> str:
    if not _TARGET.match(target):
        raise ValueError("Недопустимая папка подключения")
    d = shlex.quote(target)
    return (f"sync; for m in $({_LIST.format(d=d)} | tac); do umount \"$m\" || fusermount3 -u \"$m\"; done; "
            f"rmdir {d}/vol* 2>/dev/null; rmdir {d} 2>/dev/null; true")


def hint_for_error(text: str) -> Optional[str]:
    """Ключ подсказки по тексту ошибки: шифрование FileVault или нет программы."""
    low = text.lower()
    if "encrypt" in low or "password" in low or "unlock" in low or "keybag" in low:
        return "encrypted"
    if "не установлена" in low or "not found" in low:
        return "missing"
    return None
