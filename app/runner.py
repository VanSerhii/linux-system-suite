# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Очередь команд без GTK: один рабочий поток, без таймаута, с отменой.

Команды с root запускаются через pkexec. Колбэки вызываются через `dispatch`
(в окне это GLib.idle_add, в тестах - прямой вызов).
"""
from __future__ import annotations

import collections
import os
import shutil
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "queued", "running", "done", "failed", "cancelled"


@dataclass
class Job:
    title: str
    script: str = ""                   # bash-скрипт (приоритетнее argv)
    argv: list = field(default_factory=list)
    root: bool = False
    ok_msg: str = ""
    state: str = QUEUED
    rc: Optional[int] = None
    tail: list = field(default_factory=list)   # последние строки вывода
    pgid: Optional[int] = None
    on_done: Optional[Callable] = None   # вызывается после завершения (в главном потоке окна)
    quiet: bool = False                  # не показывать диалог ошибки (обработает on_done)


def build_argv(job: Job, have_pkexec: bool = True) -> list:
    if job.script:
        cmd = ["bash", "-o", "pipefail", "-c", job.script]
    elif job.argv:
        cmd = list(job.argv)
    else:
        raise ValueError("Пустая команда")
    if job.root and os.geteuid() != 0:
        if not have_pkexec:
            raise FileNotFoundError("pkexec (Polkit) не найден")
        cmd = ["pkexec"] + cmd
    return cmd


class Runner:
    TAIL = 200

    def __init__(self, dispatch: Callable = None, on_state=None, on_line=None,
                 stop_on_error: bool = True, log_path: Optional[str] = None):
        self.log_path = log_path
        self._d = dispatch or (lambda f, *a: f(*a))
        self.on_state = on_state or (lambda job: None)
        self.on_line = on_line or (lambda job, line: None)
        self.stop_on_error = stop_on_error
        self._q = collections.deque()
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        self._cur: Optional[Job] = None
        self._proc = None
        self._thread = None
        self._cancel_flag = False
        self.idle = threading.Event()
        self.idle.set()

    # --- публичное ---
    def submit(self, job: Job) -> Job:
        with self._lock:
            job.state = QUEUED
            self._q.append(job)
            self.idle.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()
            self._cv.notify()
        self._d(self.on_state, job)
        return job

    def pending(self) -> list:
        with self._lock:
            return list(self._q)

    def current(self) -> Optional[Job]:
        return self._cur

    def cancel_pending(self):
        with self._lock:
            jobs = list(self._q)
            self._q.clear()
        for j in jobs:
            j.state = CANCELLED
            self._d(self.on_state, j)

    def cancel_current(self):
        """Остановить текущую команду (SIGTERM группе процессов)."""
        job, proc = self._cur, self._proc
        if not job or not proc:
            return
        self._cancel_flag = True
        try:
            os.killpg(job.pgid or proc.pid, signal.SIGTERM)
        except PermissionError:
            # процесс принадлежит root (pkexec): просим pkexec остановить группу
            try:
                subprocess.run(["pkexec", "kill", "-TERM", "--", f"-{job.pgid or proc.pid}"],
                               timeout=60, check=False)
            except Exception:
                pass
        except ProcessLookupError:
            pass

    def _log(self, job: Job, cmd, lines):
        """Журнал операций: команда, код возврата, весь вывод. Ошибки записи не мешают работе."""
        if not self.log_path:
            return
        try:
            import datetime
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(f"\n=== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} | {job.title} | rc={job.rc}\n")
                f.write("$ " + " ".join(map(str, cmd)) + "\n")
                f.write("\n".join(lines) + "\n")
        except OSError:
            pass

    # --- рабочий поток ---
    def _loop(self):
        while True:
            with self._lock:
                if not self._q:
                    self.idle.set()
                    return
                job = self._q.popleft()
            self._run(job)
            if job.state in (FAILED, CANCELLED) and self.stop_on_error:
                self.cancel_pending()

    def _run(self, job: Job):
        self._cur = job
        self._cancel_flag = False
        job.state = RUNNING
        self._d(self.on_state, job)
        try:
            cmd = build_argv(job, shutil.which("pkexec") is not None)
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace",
                                    start_new_session=True)
        except Exception as ex:
            job.tail = [str(ex)]
            self._log(job, [job.script or " ".join(job.argv)], [str(ex)])
            job.rc = None
            job.state = FAILED
            self._cur = None
            self._d(self.on_state, job)
            return
        self._proc = proc
        job.pgid = proc.pid          # start_new_session: pgid == pid
        tail = collections.deque(maxlen=self.TAIL)
        for line in proc.stdout:
            line = line.rstrip("\n")
            tail.append(line)
            self._d(self.on_line, job, line)
        job.rc = proc.wait()
        job.tail = list(tail)
        self._log(job, cmd, tail)
        if self._cancel_flag or job.rc in (-signal.SIGTERM, 143):
            job.state = CANCELLED
        else:
            job.state = DONE if job.rc == 0 else FAILED
        self._proc = None
        self._cur = None
        self._d(self.on_state, job)
