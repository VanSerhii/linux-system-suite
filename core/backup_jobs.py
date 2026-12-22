# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Список заданий резервного копирования (~/.config/linux-system-suite/backup_jobs.json) и запуск CLI."""
from __future__ import annotations

import json
import os
import shlex
import tempfile
import uuid
from typing import Dict, List, Optional

from . import backup as B
from . import backup_codec as C
from . import appid

PATH = os.path.join(appid.config_dir(), "backup_jobs.json")
PW_DIR = os.path.join(appid.config_dir(), "backup_keys")
CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backup_cli.py")


def new_job(name: str, sources: List[str], dest: str, keep: int = 10, excludes: Optional[List[str]] = None,
            comp: str = "none", encrypt: bool = False, remember: bool = False, cloud: Optional[Dict] = None) -> Dict:
    return {"cloud": cloud, "id": uuid.uuid4().hex[:8], "name": name.strip(), "sources": list(sources), "dest": dest,
            "keep": max(1, min(60, int(keep))), "excludes": list(B.DEFAULT_EXCLUDES if excludes is None else excludes),
            "comp": comp, "encrypt": bool(encrypt), "remember": bool(encrypt and remember),
            "last": "", "schedule": {"mode": "off", "hour": 3, "minute": 0, "dow": 0}}


def validate(job: Dict) -> Optional[str]:
    """None, если задание корректно; иначе ключ причины."""
    if not job.get("name", "").strip() or "/" in job["name"] or job["name"].startswith("."):
        return "name"
    if not job.get("sources"):
        return "sources"
    for s in job["sources"]:
        if not os.path.isabs(s):
            return "sources"
    cl = job.get("cloud") or {}
    if cl.get("on"):
        from . import cloud as K
        bad = K.validate(cl)
        if bad:
            return "cloud_" + bad
        if not job.get("dest"):
            return None                 # копия только в облаке: локальные проверки не нужны
    if not os.path.isabs(job.get("dest", "")):
        return "dest"
    base = os.path.realpath(os.path.join(job["dest"], job["name"]))
    for s in job["sources"]:
        r = os.path.realpath(s)
        if base == r or base.startswith(r.rstrip("/") + "/"):
            return "inside"
    if job.get("comp", "none") not in C.COMP:
        return "comp"
    if job.get("encrypt"):
        if not C.have_crypto():
            return "nocrypto"
        if (job.get("schedule") or {}).get("mode", "off") != "off" and not job.get("remember"):
            return "enc_sched"          # по расписанию пароль спросить некому: его нужно запомнить
    return None


# ---------- пароль: хранится только если пользователь явно попросил «запомнить» (файл только для владельца)
def _pw_path(job_id: str, folder: str = "") -> str:
    return os.path.join(folder or PW_DIR, f"{job_id}.key")


def save_password(job_id: str, password: str, folder: str = "") -> bool:
    path = _pw_path(job_id, folder)
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        os.chmod(os.path.dirname(path), 0o700)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(password)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


def load_password(job_id: str, folder: str = "") -> str:
    try:
        with open(_pw_path(job_id, folder), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def delete_password(job_id: str, folder: str = "") -> None:
    try:
        os.unlink(_pw_path(job_id, folder))
    except OSError:
        pass


def write_pwfile(password: str) -> str:
    """Временный файл с паролем (только владелец) для передачи отдельному процессу: пароль не попадает в командную
    строку. Процесс читает файл и сразу удаляет его."""
    folder = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    fd, path = tempfile.mkstemp(prefix="uss-pw-", dir=folder)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(password)
    return path


def read_pwfile(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def load(path: str = PATH) -> List[Dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return [j for j in data if isinstance(j, dict) and j.get("id")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(jobs: List[Dict], path: str = PATH) -> bool:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(jobs, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def base_dir(job: Dict) -> str:
    return os.path.join(job["dest"], job["name"])


def cli_script(cmd: str, args: Dict) -> str:
    return f"python3 -I {shlex.quote(CLI)} {cmd} {shlex.quote(json.dumps(args, ensure_ascii=False))}"


def backup_script(job: Dict, pwfile: str = "") -> str:
    args = {"sources": job["sources"], "dest": job["dest"], "name": job["name"], "excludes": job.get("excludes"),
            "keep": job.get("keep", 10), "comp": job.get("comp", "none")}
    if pwfile:
        args["pwfile"] = pwfile
    return cli_script("backup", args)


def parse_output(lines: List[str]) -> Dict:
    """Итог из строк CLI: files, total, new, linked, errors[], snap, rc, problems[], verified, cancelled."""
    r: Dict = {"errors": [], "problems": [], "rc": None, "cancelled": False}
    for ln in lines:
        ln = ln.strip()
        if ln.startswith("STAT "):
            p = ln.split()
            try:
                r.update(files=int(p[1]), total=int(p[2]), new=int(p[3]), linked=int(p[4]))
                if len(p) > 5:
                    r["stored"] = int(p[5])
            except (ValueError, IndexError):
                pass
        elif ln == "BADPASS":
            r["badpass"] = True
        elif ln.startswith("ERR "):
            r["errors"].append(ln[4:])
        elif ln.startswith("PROB "):
            r["problems"].append(ln[5:])
        elif ln.startswith("VERIFIED "):
            try:
                r["verified"] = int(ln.split()[1])
            except (ValueError, IndexError):
                pass
        elif ln.startswith("SNAP "):
            r["snap"] = ln[5:]
        elif ln == "CANCELLED":
            r["cancelled"] = True
        elif ln.startswith("RC="):
            r["rc"] = ln[3:]
    return r


