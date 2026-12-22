# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Образы дисков в облаке (rclone): отправить готовый образ, посмотреть список, скачать обратно.

Образы большие, поэтому это отдельные ручные операции (не версии, как у копий папок). Шифрование - по галочке; пароль не сохраняется,
его вводят каждый раз (одинаковый пароль и на другом компьютере: соль не используется). Пароль в командную строку не попадает."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Callable, Dict, List, Optional

from . import cloud as K
from . import cloud_run as CR

META = ".imginfo.json"                    # то же, что core.diskimage.META_SUFFIX (файл с описанием рядом с образом)
EXTS = (".img", ".img.gz", ".raw", ".iso")
Progress = Optional[Callable[[int, int], None]]


def make(account: str, folder: str, encrypt: bool) -> Dict:
    c = K.new_cloud(account, folder, encrypt, 1)
    c["salt"] = ""                        # без соли: образ открывается тем же паролем на любом компьютере
    return c


def check(c: Dict) -> str:
    """Пустая строка - настройки годятся; иначе ключ причины."""
    return K.validate(c) or ""


def safe_name(name: str) -> str:
    if not name or "/" in name or "\x00" in name or "\n" in name or name.startswith(".") or name in (".", ".."):
        raise K.CloudError("bad_name")
    return name


def _remote(c: Dict, password: str, run=subprocess.run):
    why = check(c)
    if why or not c.get("on", True):
        raise K.CloudError(why or "account")
    if not K.rclone_bin():
        raise K.CloudError("no_rclone")
    env_x, root = K.remote_env(dict(c, on=True), password, run)
    return CR._env(env_x), root


def upload(c: Dict, password: str, path: str, cb: Progress = None, cancel: Optional[Callable[[], bool]] = None,
           conf: str = K.CONF, popen=subprocess.Popen, run=subprocess.run, info=None) -> List[str]:
    if not os.path.isfile(path):
        raise K.CloudError("bad_dest")
    name = safe_name(os.path.basename(path))
    env, root = _remote(c, password, run)

    def stats(done, total):
        if cb and total:
            cb(min(99, done * 100 // total), 100)
    errors = CR._stream([K.rclone_bin(), "copyto", path, f"{root}images/{name}", "--config", conf, *K.COMMON], env, stats, cancel, popen, info)
    if os.path.isfile(path + META):                       # описание образа (какой диск, размер, дата) - маленький файл рядом
        CR._stream([K.rclone_bin(), "copyto", path + META, f"{root}images/{name}{META}", "--config", conf, *K.COMMON],
                   env, None, cancel, popen)
    if cb:
        cb(100, 100)
    return errors


def list_images(c: Dict, password: str, conf: str = K.CONF, run=subprocess.run) -> List[Dict]:
    env, root = _remote(c, password, run)
    r = run([K.rclone_bin(), "lsjson", f"{root}images", "--files-only", "--config", conf], env=env, capture_output=True, text=True,
            timeout=180)
    if r.returncode != 0:
        if "not found" in (r.stderr or "").lower() or "directory not found" in (r.stderr or "").lower():
            return []
        raise K.CloudError(K.log_error(r.stderr.strip().splitlines()[-1]) if r.stderr.strip() else f"rclone rc={r.returncode}")
    try:
        items = json.loads(r.stdout or "[]")
    except ValueError:
        return []
    out = [{"name": i["Name"], "size": int(i.get("Size", 0))} for i in items
           if isinstance(i, dict) and str(i.get("Name", "")).lower().endswith(EXTS)]
    return sorted(out, key=lambda x: x["name"])


def download(c: Dict, password: str, name: str, dest_dir: str, cb: Progress = None, cancel: Optional[Callable[[], bool]] = None,
             conf: str = K.CONF, popen=subprocess.Popen, run=subprocess.run, info=None) -> str:
    """Скачивает образ в папку dest_dir (существующий файл не перезаписывается). Возвращает путь к файлу."""
    name = safe_name(name)
    if not os.path.isabs(dest_dir) or not os.path.isdir(dest_dir):
        raise K.CloudError("bad_dest")
    out = os.path.join(dest_dir, name)
    if os.path.exists(out):
        raise K.CloudError("exists")
    env, root = _remote(c, password, run)

    def stats(done, total):
        if cb and total:
            cb(min(99, done * 100 // total), 100)
    try:
        CR._stream([K.rclone_bin(), "copyto", f"{root}images/{name}", out + ".part", "--config", conf, *K.COMMON], env, stats, cancel, popen, info)
        os.replace(out + ".part", out)
    except BaseException:
        try:
            os.unlink(out + ".part")
        except OSError:
            pass
        raise
    try:                                                   # описание образа - если оно есть в облаке
        CR._stream([K.rclone_bin(), "copyto", f"{root}images/{name}{META}", out + META, "--config", conf, *K.COMMON], env, None, cancel, popen)
    except K.CloudError:
        pass
    if cb:
        cb(100, 100)
    return out
