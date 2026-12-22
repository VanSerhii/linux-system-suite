# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Отчёт об ошибке для разработчика. Без GTK.

Главное правило: в отчёт не должно попасть ничего личного. Поэтому текст проходит очистку (redact) ещё до показа пользователю:
имя пользователя и компьютера, пути и имена файлов, адреса почты, IP и MAC, серийные номера, пароли и ключи заменяются метками.
Программа ничего не отправляет сама: она готовит текст обращения на GitHub, который пользователь видит целиком и отправляет сам."""
from __future__ import annotations

import json
import os
import platform
import re
import socket
import sys
import threading
import time
import traceback
import urllib.parse
from typing import Callable, Dict, List, Optional

from . import appid

MAX_REPORT = 24000            # символов во всём отчёте
ISSUE_BODY = 3000             # столько текста влезает в адрес страницы GitHub; полный отчёт всегда ещё и в буфере обмена
ISSUE_URL_MAX = 4500          # предел длины закодированного адреса (GitHub отвергает слишком длинные)
ERRORS_LOG = "errors.log"

# пути, где личного нет: системные программы, устройства, служебные папки самой программы
SAFE_ROOTS = ("usr", "etc", "dev", "proc", "sys", "boot", "lib", "lib64", "bin", "sbin", "opt", "snap", "var/lib", "var/log",
              "var/backups", "var/cache", "run/user", "run/systemd", "run/udev", "run/lock")
_SAFE = "|".join(re.escape(x) for x in SAFE_ROOTS)
PATH_RE = re.compile(r"(?<![\w.~:/])/(?!(?:" + _SAFE + r")(?:/|\b))[^\n'\"<>|:;,)\]]*")
HOME_RE = re.compile(r"~/[^\n'\"<>|:;,)\]]*")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}\b")
MAC_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b")
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
URL_RE = re.compile(r"(https?://[^\s/'\"<>]+)[^\s'\"<>]*")
SECRET_KV_RE = re.compile(r"(?i)\b((?:serial|s/n|wwn|uuid|label|token|pass(?:word|phrase)?|secret|key|auth|cookie|client_id|client_secret|"
                          r"refresh_token|access_token|account)\w*(?:[ ]\w+)?)(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)")
LONG_RE = re.compile(r"(?<![\w/.])[A-Za-z0-9_+=-]{24,}(?![\w/.])")
QUOTED_RE = re.compile(r"«[^»]*»|“[^”]*”|„[^“]*“")


def context() -> Dict[str, object]:
    """Что считать личным на этом компьютере."""
    names: List[str] = []
    try:
        import getpass
        names.append(getpass.getuser())
    except Exception:           # noqa: BLE001
        pass
    full = ""
    try:
        import pwd
        full = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0]
    except Exception:           # noqa: BLE001
        pass
    return {"home": os.path.expanduser("~"), "names": names, "full": full, "host": socket.gethostname()}


def redact(text: str, ctx: Optional[Dict[str, object]] = None) -> str:
    """Заменяет личное метками. Лучше убрать лишнее, чем оставить личное."""
    ctx = ctx or context()
    t = text
    home = str(ctx.get("home") or "")
    if len(home) > 1:
        t = t.replace(home, "~")
    t = EMAIL_RE.sub("<email>", t)
    t = SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<скрыто>", t)
    t = URL_RE.sub(lambda m: m.group(1) + "/…", t)
    t = HOME_RE.sub("<путь>", t)          # пути убираем раньше имён: в пути имя пользователя - часть пути
    t = PATH_RE.sub("<путь>", t)
    words = [str(ctx.get("full") or "")] + str(ctx.get("full") or "").split() + [*(ctx.get("names") or []), ctx.get("host")]
    for n in words:
        n = str(n or "")
        if len(n) >= 3 and n.lower() not in ("root", "user", "localhost"):
            t = re.sub(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", "<имя>", t, flags=re.I)
    t = MAC_RE.sub("<mac>", t)
    t = UUID_RE.sub("<uuid>", t)
    t = IPV6_RE.sub("<ip>", t)
    t = IPV4_RE.sub("<ip>", t)
    t = QUOTED_RE.sub(lambda m: m.group(0)[0] + "…" + m.group(0)[-1], t)
    t = LONG_RE.sub("<скрыто>", t)
    return t


# ---------- запись ошибок самой программы ----------
def record_exception(exc_type, exc, tb, path: str = "") -> None:
    """Дописывает необработанную ошибку в errors.log (папка состояния программы). Сбой записи ничего не ломает."""
    try:
        path = path or os.path.join(appid.state_dir(), ERRORS_LOG)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > 200_000:
            with open(path, "rb") as fh:
                tail = fh.read()[-60_000:]
            with open(path, "wb") as fh:
                fh.write(tail)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            fh.write("".join(traceback.format_exception(exc_type, exc, tb)))
    except Exception:           # noqa: BLE001
        pass


def install_hooks() -> None:
    """Необработанные ошибки (в окне и в потоках) попадают в errors.log, а затем обрабатываются как обычно."""
    prev = sys.excepthook

    def hook(t, v, tb):
        record_exception(t, v, tb)
        prev(t, v, tb)
    sys.excepthook = hook
    prev_thread = threading.excepthook

    def thook(args):
        record_exception(args.exc_type, args.exc_value, args.exc_traceback)
        prev_thread(args)
    threading.excepthook = thook


# ---------- сбор ----------
def _tail(path: str, nbytes: int = 120_000) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - nbytes))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _os_release(root: str = "/") -> Dict[str, str]:
    out: Dict[str, str] = {}
    for p in ("etc/os-release", "usr/lib/os-release"):
        try:
            with open(os.path.join(root, p), encoding="utf-8") as fh:
                for ln in fh:
                    k, _, v = ln.strip().partition("=")
                    if k in ("PRETTY_NAME", "ID", "VERSION_ID") and v:
                        out[k] = v.strip('"')
            break
        except OSError:
            continue
    return out


def system_lines(extra: Optional[List[str]] = None, lang: str = "") -> List[str]:
    osr = _os_release()
    lines = [f"Program: {appid.DISPLAY} {appid.VERSION}",
             f"System: {osr.get('PRETTY_NAME', platform.system())} (id={osr.get('ID', '?')}, {osr.get('VERSION_ID', '?')})",
             f"Kernel: {platform.release()} {platform.machine()}",
             f"Desktop: {os.environ.get('XDG_CURRENT_DESKTOP', '?')}, session: {os.environ.get('XDG_SESSION_TYPE', '?')}",
             f"Python: {platform.python_version()}",
             f"Interface language: {lang or '?'}"]
    return lines + list(extra or [])


def _tracebacks(text: str, limit: int) -> List[str]:
    """Последние блоки ошибок Python из текста: «Traceback ...» и до строки с названием ошибки."""
    blocks, cur = [], []
    for ln in text.splitlines():
        if ln.startswith("Traceback (most recent call last)"):
            if cur:
                blocks.append(cur)
            cur = [ln]
        elif cur:
            cur.append(ln)
            if ln and not ln.startswith((" ", "\t", "During handling", "The above")) and not ln.startswith("Traceback"):
                blocks.append(cur)
                cur = []
    if cur:
        blocks.append(cur)
    return ["\n".join(b[-25:]) for b in blocks[-limit:]]


ERR_WORDS = re.compile(r"(?i)\b(error|err|failed|fatal|critical|denied|traceback|exception|не удалось|ошибк)\w*")


def _failed_jobs(text: str, limit: int) -> List[str]:
    """Из журнала заданий: только неудачные (rc != 0), без названий и без командной строки; из вывода - строки с ошибками."""
    out = []
    for blk in text.split("\n=== ")[1:]:
        head, _, body = blk.partition("\n")
        m = re.search(r"\| rc=(\S+)\s*$", head)
        if not m or m.group(1) in ("0", "None"):
            continue
        stamp = head.split(" | ")[0]
        errs = [ln for ln in body.splitlines() if not ln.startswith("$ ") and ERR_WORDS.search(ln)][-6:]
        out.append(f"{stamp}  rc={m.group(1)}" + ("".join("\n    " + e[:300] for e in errs)))
    return out[-limit:]


def _failed_actions(path: str, limit: int) -> List[str]:
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            rows = fh.readlines()[-400:]
    except OSError:
        return out
    for ln in rows:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("status") == "fail":
            out.append(f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(int(r.get('t', 0))))}  {r.get('kind', '')}: {str(r.get('detail', ''))[:300]}")
    return out[-limit:]


def collect(ctx: Optional[Dict[str, object]] = None, state_dir: str = "", extra: Optional[List[str]] = None, lang: str = "") -> str:
    """Готовый очищенный отчёт."""
    ctx = ctx or context()
    sd = state_dir or appid.state_dir()
    parts: List[str] = [f"{appid.DISPLAY} {appid.VERSION} — problem report", time.strftime("Created: %Y-%m-%d %H:%M (UTC%z)"), "",
                        "== System ==", *system_lines(extra, lang)]
    errs = _tracebacks(_tail(os.path.join(sd, ERRORS_LOG)), 4)
    launch = _tail(os.path.join(sd, "launch.log"))
    errs += [b for b in _tracebacks(launch, 3) if b not in errs]
    if errs:
        parts += ["", "== Program errors =="] + [b + "\n" for b in errs]
    warns = []
    for ln in launch.splitlines():
        if re.search(r"(?i)(warning|critical)", ln) and ln not in warns:
            warns.append(ln[:240])
    if warns:
        parts += ["", "== Warnings =="] + warns[-8:]
    hang = _tail(os.path.join(sd, "hang.log"), 8000).strip()
    if hang:
        parts += ["", "== Window freeze trace =="] + hang.splitlines()[-40:]
    jobs = _failed_jobs(_tail(os.path.join(sd, "jobs.log")), 5)
    if jobs:
        parts += ["", "== Failed operations =="] + jobs
    acts = _failed_actions(os.path.join(sd, "actions.jsonl"), 8)
    if acts:
        parts += ["", "== Failed actions =="] + acts
    text = redact("\n".join(parts), ctx)
    return text[:MAX_REPORT] + ("\n…(shortened)" if len(text) > MAX_REPORT else "")


def has_problems(report: str) -> bool:
    return any(h in report for h in ("== Program errors ==", "== Failed operations ==", "== Window freeze trace ==", "== Failed actions =="))


# ---------- обращение на GitHub ----------
def subject() -> str:
    return f"Bug report: {appid.DISPLAY} {appid.VERSION}"


def short_body(report: str, note: str = "", limit: int = ISSUE_BODY) -> str:
    head = (f"{note.strip()}\n\n" if note.strip() else "") + report
    if len(head) <= limit:
        return head
    return head[:limit].rsplit("\n", 1)[0] + "\n…\n(full report is in the clipboard: paste it here with Ctrl+V)"


def _fit(report: str, note: str, limit: int, max_enc: int) -> str:
    """Текст, который после кодирования в URL не длиннее max_enc (кириллица в URL занимает по 6 байт на букву; слишком длинный адрес сайты отвергают)."""
    body = short_body(report, note, limit)
    while len(urllib.parse.quote(body)) > max_enc and limit > 200:
        limit = int(limit * 0.8)
        body = short_body(report, note, limit)
    return body


def issue_url(report: str, note: str = "") -> str:
    """Страница нового обращения на GitHub с подготовленным текстом. Ничего не отправляется, пока человек сам не нажмёт кнопку на сайте."""
    body = _fit(report, note, ISSUE_BODY, ISSUE_URL_MAX)
    q = urllib.parse.urlencode({"title": subject(), "body": body}, quote_via=urllib.parse.quote)
    return f"https://github.com/{appid.REPO}/issues/new?{q}"


def full_text(report: str, note: str = "") -> str:
    return (f"{note.strip()}\n\n" if note.strip() else "") + report


_ = Callable
