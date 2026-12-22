# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Запуск rclone для облачных копий: отправка, список и скачивание версий, проверка подключения, вход через браузер."""
from __future__ import annotations

import os
import subprocess
import time
from typing import Callable, Dict, List, Optional

from . import cloud as K

Progress = Optional[Callable[[int, int], None]]


class Cancelled(Exception):
    pass


def _env(extra: Dict[str, str]) -> Dict[str, str]:
    env = dict(os.environ)
    env.update(extra)
    env["RCLONE_CONFIG_PASS"] = ""                      # у нашего файла настроек нет своего пароля
    env.pop("RCLONE_PASSWORD_COMMAND", None)
    return env


def _stream(cmd: List[str], env: Dict[str, str], on_stats: Optional[Callable[[int, int], None]],
            cancel: Optional[Callable[[], bool]], popen=subprocess.Popen, on_info=None) -> List[str]:
    """Запускает rclone, читает его журнал построчно. Возвращает список ошибок; код возврата != 0 - исключение."""
    errors: List[str] = []
    raw: List[str] = []                                   # последние непонятные строки: если rclone упал молча, покажем их
    p = popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, bufsize=1)
    try:
        for line in p.stderr:                            # type: ignore[union-attr]
            if cancel and cancel():
                p.terminate()
                raise Cancelled()
            st = K.parse_stats(line)
            if st is not None:
                if on_info:
                    full = K.parse_stats_full(line)
                    if full:
                        on_info(full)
                if on_stats:
                    on_stats(*st)
                continue
            e = K.log_error(line)
            if e and e not in errors:
                errors.append(e)
            elif not e and line.strip():
                raw.append(K.raw_text(line))
                del raw[:-5]
        rc = p.wait()
    except BaseException:
        if p.poll() is None:
            p.terminate()
        raise
    if rc != 0:
        raise K.CloudError("; ".join(errors[:2]) or "; ".join(x for x in raw[-3:] if x) or f"rclone rc={rc}")
    return errors


def backup(job: Dict, password: str = "", cb: Progress = None, cancel: Optional[Callable[[], bool]] = None,
           conf: str = K.CONF, now: Optional[float] = None, popen=subprocess.Popen, run=subprocess.run, info=None) -> Dict:
    c = job.get("cloud") or {}
    why = K.validate(c)
    if why or not c.get("on"):
        raise K.CloudError(why or "off")
    if not K.rclone_bin():
        raise K.CloudError("no_rclone")
    for s in job["sources"]:
        if not os.path.isdir(s):
            raise K.CloudError(f"Папка не найдена: {s}")
    env_x, root = K.remote_env(c, password, run)
    env = _env(env_x)
    stamp = K.stamp_now(now)
    cmds = K.sync_commands(job, root, stamp, conf)
    n = len(cmds)
    errors: List[str] = []
    last = [-1]
    base = [0, 0]                                    # файлы, уже переданные предыдущими папками (передано, всего)
    cur = [0, 0]
    for i, cmd in enumerate(cmds):
        cur[:] = [0, 0]

        def on_info(d, i=i):
            cur[:] = [d["files"], d["files_total"]]
            if info:
                info(dict(d, files=base[0] + d["files"], files_total=base[1] + d["files_total"]))

        def stats(done, total, i=i):
            frac = (done / total) if total else 0.0
            pct = min(99, int((i + frac) * 100 / n))
            if pct != last[0]:
                last[0] = pct
                if cb:
                    cb(pct, 100)
        errors += _stream(cmd, env, stats, cancel, popen, on_info)
        base[0] += cur[0]
        base[1] += cur[1]
    pruned = prune(job, password, conf, env, run)
    if cb:
        cb(100, 100)
    return {"stamp": stamp, "errors": errors, "pruned": pruned}


def list_versions(job: Dict, password: str = "", conf: str = K.CONF, run=subprocess.run, env: Optional[Dict[str, str]] = None) -> List[str]:
    c = job["cloud"]
    if env is None:
        env_x, root = K.remote_env(c, password, run)
        env = _env(env_x)
    else:
        root = f"{K.CRYPT}:" if c.get("encrypt") else f"{c['account']}:{K.safe_folder(c['folder'])}/"
    r = run([K.rclone_bin() or "rclone", "lsf", f"{root}versions", "--dirs-only", "--config", conf], env=env,
            capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return []                                         # папки versions ещё нет - это нормально
    return sorted(x.strip("/") for x in r.stdout.splitlines() if K._STAMP.match(x.strip("/")))


def prune(job: Dict, password: str, conf: str, env: Dict[str, str], run=subprocess.run) -> List[str]:
    c = job["cloud"]
    names = list_versions(job, password, conf, run, env)
    old = K.versions_to_prune(names, int(c.get("keep", 10)))
    root = f"{K.CRYPT}:" if c.get("encrypt") else f"{c['account']}:{K.safe_folder(c['folder'])}/"
    for name in old:
        run([K.rclone_bin() or "rclone", "purge", f"{root}versions/{name}", "--config", conf], env=env,
            capture_output=True, text=True, timeout=600)
    return old


def restore(job: Dict, password: str, dest: str, sub: str = "current", cb: Progress = None,
            cancel: Optional[Callable[[], bool]] = None, conf: str = K.CONF, popen=subprocess.Popen, run=subprocess.run,
            info=None) -> List[str]:
    if not os.path.isabs(dest):
        raise K.CloudError("bad_dest")
    env_x, root = K.remote_env(job["cloud"], password, run)
    cmd = K.restore_command(root, dest, sub, conf)

    def stats(done, total):
        if cb and total:
            cb(min(99, done * 100 // total), 100)
    errors = _stream(cmd, _env(env_x), stats, cancel, popen, info)
    if cb:
        cb(100, 100)
    return errors


def test_account(aid: str, conf: str = K.CONF, run=subprocess.run) -> str:
    """Пустая строка - подключение работает; иначе текст ошибки."""
    if not K.rclone_bin():
        return "no_rclone"
    if not K._ID.match(aid):
        return "account"
    try:
        r = run([K.rclone_bin(), "lsd", f"{aid}:", "--config", conf, "--max-depth", "1", "--contimeout", "15s",
                 "--timeout", "30s", "--retries", "1", "--low-level-retries", "1"], env=_env({}), capture_output=True, text=True,
                timeout=90)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if r.returncode == 0:
        return ""
    return (r.stderr.strip().splitlines() or [f"rc={r.returncode}"])[-1][:300]


def authorize(kind: str, on_url: Optional[Callable[[str], None]] = None, cancel: Optional[Callable[[], bool]] = None,
              timeout: int = 300, popen=subprocess.Popen) -> str:
    """Вход через браузер (Google, Яндекс): rclone сам открывает страницу входа и возвращает токен."""
    if kind not in K.OAUTH:
        raise K.CloudError("bad_kind")
    if not K.rclone_bin():
        raise K.CloudError("no_rclone")
    cmd = [K.rclone_bin(), "authorize", kind]
    blob = K.authorize_blob(kind)
    if blob:
        cmd.append(blob)
    p = popen(cmd, env=_env({}), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    lines: List[str] = []
    t0 = time.monotonic()
    try:
        for line in p.stdout:                              # type: ignore[union-attr]
            lines.append(line)
            u = K.parse_url(line)
            if u and on_url:
                on_url(u)
            if (cancel and cancel()) or time.monotonic() - t0 > timeout:
                p.terminate()
                raise Cancelled()
        p.wait()
    except BaseException:
        if p.poll() is None:
            p.terminate()
        raise
    tok = K.parse_token(lines)
    if not tok:
        raise K.CloudError("no_token")
    return tok
