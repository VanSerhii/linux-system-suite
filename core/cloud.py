# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Копии в облаке через rclone: Google Диск, Яндекс Диск, MEGA, FTP и SFTP.

Как это устроено (и почему это безопасно):
 * Свой файл настроек rclone: ~/.config/linux-system-suite/rclone.conf (права 0600). Системный rclone.conf не трогаем.
 * Пароли и ключи в командную строку не попадают: пароль подключения хранится в файле настроек (в «обфусцированном»
   виде rclone, права только для владельца), пароль шифрования копии передаётся процессу через переменные окружения.
 * Шифрование (по галочке) делает rclone crypt на этом компьютере ДО отправки: в облаке лежат нечитаемые файлы с
   нечитаемыми именами. Без пароля из облака ничего не восстановить - пароль хранится только здесь.
 * Копирование идёт «зеркалом»: в папке current/ лежит последнее состояние, а всё, что изменилось или удалилось,
   перед заменой переносится в versions/<дата>/. Ничего не пропадает сразу, старые версии удаляются по лимиту.
 * Источник только читается. Для Google Диска запрашивается доступ только к файлам, созданным этой программой.
"""
from __future__ import annotations

import base64
import configparser
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import time
import uuid
from typing import Dict, Iterable, List, Optional, Tuple
from . import appid

BASE = appid.config_dir()
CONF = os.path.join(BASE, "rclone.conf")
ACCOUNTS = os.path.join(BASE, "cloud_accounts.json")
KEY_DIR = os.path.join(BASE, "backup_keys")

PROVIDERS = ("drive", "yandex", "mega", "ftp", "sftp")
OAUTH = ("drive", "yandex")
CRYPT = "ussc"                                   # имя шифрующей надстройки (только в переменных окружения процесса)
_STAMP = re.compile(r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$")
_ID = re.compile(r"^acct_[0-9a-f]{8}$")
_HOST = re.compile(r"^[A-Za-z0-9._-]{1,253}$")


class CloudError(Exception):
    pass


def rclone_bin() -> str:
    return shutil.which("rclone") or ""


# ---------------------------------------------------------------- проверки значений
def safe_value(v: str) -> str:
    v = (v or "").strip()
    if "\n" in v or "\r" in v or "\x00" in v:
        raise CloudError("bad_value")
    return v


def safe_folder(folder: str) -> str:
    """Папка в облаке: относительный путь без «..», двоеточий и управляющих символов."""
    f = safe_value(folder).strip("/")
    if not f or ":" in f or any(p in ("..", ".") for p in f.split("/")) or any(ord(c) < 32 for c in f):
        raise CloudError("bad_folder")
    return f


def check_params(kind: str, p: Dict[str, str]) -> Dict[str, str]:
    if kind not in PROVIDERS:
        raise CloudError("bad_kind")
    out = {k: safe_value(str(v)) for k, v in p.items()}
    if kind in ("ftp", "sftp"):
        if not _HOST.match(out.get("host", "")):
            raise CloudError("bad_host")
        port = out.get("port") or ("21" if kind == "ftp" else "22")
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise CloudError("bad_port")
        out["port"] = port
        if not out.get("user"):
            raise CloudError("bad_user")
    if kind == "mega" and (not out.get("user") or not out.get("pass")):
        raise CloudError("bad_user")
    return out


# ---------------------------------------------------------------- rclone.conf
def _parser() -> configparser.RawConfigParser:
    cp = configparser.RawConfigParser(delimiters=("=",), interpolation=None)
    cp.optionxform = str                                   # type: ignore[assignment,method-assign]
    return cp


def read_conf(path: str = CONF) -> configparser.RawConfigParser:
    cp = _parser()
    try:
        cp.read(path, encoding="utf-8")
    except (OSError, configparser.Error):
        pass
    return cp


def write_conf(cp: configparser.RawConfigParser, path: str = CONF) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        cp.write(fh, space_around_delimiters=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def obscure(password: str, run=subprocess.run) -> str:
    """Пароль в формате rclone (обфускация, не шифрование). Пароль передаётся через stdin, не через аргументы."""
    exe = rclone_bin()
    if not exe:
        raise CloudError("no_rclone")
    try:
        r = run([exe, "obscure", "-"], input=password, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        raise CloudError("rclone_failed") from e
    out = (r.stdout or "").strip()
    if r.returncode != 0 or not out:
        raise CloudError("rclone_failed")
    return out


def section_for(kind: str, params: Dict[str, str], token: str = "", run=subprocess.run) -> Dict[str, str]:
    """Раздел rclone.conf для нового подключения. Пароли обфусцируются."""
    p = check_params(kind, params)
    if kind == "drive":
        return {"type": "drive", "scope": "drive.file", "token": safe_value(token)}
    if kind == "yandex":
        return {"type": "yandex", "token": safe_value(token)}
    if kind == "mega":
        return {"type": "mega", "user": p["user"], "pass": obscure(p["pass"], run)}
    sec = {"type": kind, "host": p["host"], "port": p["port"], "user": p["user"]}
    if p.get("pass"):
        sec["pass"] = obscure(p["pass"], run)
    if kind == "ftp" and p.get("tls") == "1":
        sec["explicit_tls"] = "true"
    return sec


# ---------------------------------------------------------------- список подключений
def load_accounts(path: str = ACCOUNTS) -> List[Dict[str, str]]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    return [a for a in data if isinstance(a, dict) and _ID.match(str(a.get("id", ""))) and a.get("kind") in PROVIDERS] \
        if isinstance(data, list) else []


def _save_accounts(items: List[Dict[str, str]], path: str = ACCOUNTS) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(items, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def add_account(kind: str, label: str, section: Dict[str, str], conf: str = CONF, accounts: str = ACCOUNTS) -> str:
    aid = "acct_" + uuid.uuid4().hex[:8]
    cp = read_conf(conf)
    cp[aid] = section
    write_conf(cp, conf)
    items = load_accounts(accounts)
    items.append({"id": aid, "kind": kind, "label": safe_value(label)[:80] or kind})
    _save_accounts(items, accounts)
    return aid


def remove_account(aid: str, conf: str = CONF, accounts: str = ACCOUNTS) -> None:
    if not _ID.match(aid):
        return
    cp = read_conf(conf)
    if cp.has_section(aid):
        cp.remove_section(aid)
        write_conf(cp, conf)
    _save_accounts([a for a in load_accounts(accounts) if a["id"] != aid], accounts)


def parse_token(lines: Iterable[str]) -> str:
    """Токен из вывода «rclone authorize»: блок между «--->» и «<---End paste»."""
    inside, out = False, []
    for ln in lines:
        s = ln.strip()
        if "--->" in s and not inside:
            inside = True
            after = s.split("--->", 1)[1].strip()
            if after:
                out.append(after)
            continue
        if s.startswith("<---") and inside:
            break
        if inside and s:
            out.append(s)
    return _token_from("".join(out))


def _token_from(tok: str) -> str:
    """Токен в виде JSON с access_token. Новые rclone при «authorize <тип> <параметры>» отдают весь набор настроек в base64
    ({"token": "<json>", "scope": ...}) - достаём из него токен."""
    tok = tok.strip()
    for _ in range(2):
        d = None
        try:
            d = json.loads(tok)
        except ValueError:
            try:
                d = json.loads(base64.b64decode(tok + "=" * (-len(tok) % 4), altchars=b"-_" if "-" in tok or "_" in tok else None))
            except (ValueError, TypeError):
                return ""
        if isinstance(d, dict) and d.get("access_token"):
            return json.dumps(d, separators=(",", ":"))
        inner = d.get("token") if isinstance(d, dict) else None
        if isinstance(inner, dict) and inner.get("access_token"):
            return json.dumps(inner, separators=(",", ":"))
        if not isinstance(inner, str):
            return ""
        tok = inner
    return ""


def parse_url(line: str) -> str:
    m = re.search(r"https?://(?:127\.0\.0\.1|localhost)[^\s]*", line)
    return m.group(0) if m else ""


def authorize_blob(kind: str) -> str:
    """Параметры авторизации для «rclone authorize»: для Google - доступ только к файлам, созданным программой."""
    if kind == "drive":
        return base64.b64encode(json.dumps({"scope": "drive.file"}).encode()).decode().rstrip("=")
    return ""


# ---------------------------------------------------------------- параметры задания
def new_cloud(account: str, folder: str, encrypt: bool = True, keep: int = 10) -> Dict:
    return {"on": True, "account": account, "folder": safe_folder(folder), "encrypt": bool(encrypt),
            "salt": secrets.token_hex(16), "keep": max(1, min(60, int(keep)))}


def validate(c: Optional[Dict], accounts: Optional[List[Dict]] = None) -> Optional[str]:
    """None - всё в порядке; иначе ключ причины."""
    if not c or not c.get("on"):
        return None
    if not _ID.match(str(c.get("account", ""))):
        return "account"
    if accounts is not None and c["account"] not in {a["id"] for a in accounts}:
        return "account"
    try:
        safe_folder(str(c.get("folder", "")))
    except CloudError:
        return "folder"
    return None


def _pw_path(job_id: str, folder: str = "") -> str:
    return os.path.join(folder or KEY_DIR, f"{job_id}.cloud.key")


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


def remote_env(c: Dict, password: str = "", run=subprocess.run) -> Tuple[Dict[str, str], str]:
    """(переменные окружения для rclone, корень в облаке «имя:»). С шифрованием корень - надстройка crypt."""
    folder = safe_folder(c["folder"])
    if not _ID.match(c["account"]):
        raise CloudError("account")
    base = f"{c['account']}:{folder}"
    if not c.get("encrypt"):
        return {}, base + "/"
    if not password:
        raise CloudError("need_password")
    up = CRYPT.upper()
    env = {f"RCLONE_CONFIG_{up}_TYPE": "crypt", f"RCLONE_CONFIG_{up}_REMOTE": base,
           f"RCLONE_CONFIG_{up}_FILENAME_ENCRYPTION": "standard", f"RCLONE_CONFIG_{up}_DIRECTORY_NAME_ENCRYPTION": "true",
           f"RCLONE_CONFIG_{up}_PASSWORD": obscure(password, run)}
    if c.get("salt"):
        env[f"RCLONE_CONFIG_{up}_PASSWORD2"] = obscure(str(c["salt"]), run)
    return env, f"{CRYPT}:"


def _excl(patterns: Iterable[str]) -> List[str]:
    out: List[str] = []
    for p in patterns:
        p = (p or "").strip().strip("/")
        if p and "\n" not in p:
            out += ["--exclude", p, "--exclude", p + "/**"]
    return out


COMMON = ["--retries", "3", "--low-level-retries", "5", "--transfers", "8", "--checkers", "16", "--fast-list", "--drive-chunk-size", "64M",
          "--use-json-log", "--stats", "1s", "--stats-log-level", "NOTICE"]


def labels(sources: List[str]) -> List[Tuple[str, str]]:
    """(папка, имя в облаке): одинаковые имена получают номера."""
    seen: Dict[str, int] = {}
    out = []
    for s in sources:
        n = os.path.basename(s.rstrip("/")) or "root"
        n = re.sub(r"[^\w.\- ]", "_", n)
        seen[n] = seen.get(n, 0) + 1
        out.append((s, n if seen[n] == 1 else f"{n}_{seen[n]}"))
    return out


def sync_commands(job: Dict, root: str, stamp: str, conf: str = CONF) -> List[List[str]]:
    """Команды rclone по одной на папку-источник (без пароля и ключей в аргументах)."""
    exe = rclone_bin() or "rclone"
    cmds = []
    for src, lab in labels(job["sources"]):
        cmds.append([exe, "sync", src, f"{root}current/{lab}", "--backup-dir", f"{root}versions/{stamp}/{lab}",
                     "--config", conf, "--create-empty-src-dirs", *COMMON, *_excl(job.get("excludes") or [])])
    return cmds


def parse_stats(line: str) -> Optional[Tuple[int, int]]:
    """(передано байт, всего байт) из строки JSON-статистики rclone; None - не статистика."""
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    st = d.get("stats") if isinstance(d, dict) else None
    if not isinstance(st, dict):
        return None
    try:
        return int(st.get("bytes", 0)), int(st.get("totalBytes", 0))
    except (TypeError, ValueError):
        return None


def parse_stats_full(line: str) -> Optional[Dict[str, int]]:
    """Подробная статистика: bytes, total, files (передано файлов), files_total, eta (секунд, -1 если неизвестно), speed (байт/с)."""
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        st = json.loads(line).get("stats")
    except (ValueError, AttributeError):
        return None
    if not isinstance(st, dict):
        return None

    def num(k, default=0):
        try:
            return int(float(st.get(k)))
        except (TypeError, ValueError):
            return default
    return {"bytes": num("bytes"), "total": num("totalBytes"), "files": num("transfers"), "files_total": num("totalTransfers"),
            "eta": num("eta", -1), "speed": num("speed")}


def raw_text(line: str) -> str:
    """Строка журнала rclone для показа пользователю: из JSON берём сообщение, секреты и длинные хвосты отбрасываем."""
    line = line.strip()
    if line.startswith("{"):
        try:
            d = json.loads(line)
            line = str(d.get("msg") or "") if isinstance(d, dict) else ""
        except ValueError:
            pass
    line = re.sub(r"(?i)(token|pass(word)?|secret|key)\S*\s*[:=]\s*\S+", r"\1=***", line)
    return line.replace("\n", " ")[:200]


def log_error(line: str) -> str:
    """Текст ошибки из JSON-строки rclone уровня error; иначе пусто."""
    line = line.strip()
    if not line.startswith("{"):
        return ""
    try:
        d = json.loads(line)
    except ValueError:
        return ""
    if isinstance(d, dict) and d.get("level") in ("error", "critical", "fatal") and d.get("msg"):
        return str(d["msg"]).replace("\n", " ")[:300]
    return ""


def versions_to_prune(names: Iterable[str], keep: int) -> List[str]:
    """Какие версии удалить: самые старые сверх лимита; чужие имена папок не трогаем."""
    st = sorted(n.strip("/") for n in names if _STAMP.match(n.strip("/")))
    return st[:-keep] if keep > 0 and len(st) > keep else []


def stamp_now(now: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now))


def restore_command(root: str, dest: str, sub: str = "current", conf: str = CONF) -> List[str]:
    """Скачать копию из облака в папку dest (rclone copy: ничего в облаке не меняет, существующие файлы не затирает без причины)."""
    if sub != "current" and not re.match(r"^versions/\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$", sub):
        raise CloudError("bad_version")
    return [rclone_bin() or "rclone", "copy", f"{root}{sub}", dest, "--config", conf, *COMMON]


def shell(cmd: List[str]) -> str:
    return " ".join(shlex.quote(c) for c in cmd)
