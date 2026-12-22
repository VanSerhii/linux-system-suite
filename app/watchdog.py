# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сторож зависаний: если окно «замерзло» дольше 4 секунд, в файл hang.log пишется, где именно застряла программа.
Так причину можно найти, даже когда система показывает «Приложение не отвечает»."""
from __future__ import annotations

import faulthandler
import os
import threading
import time

from gi.repository import GLib
from core import appid

LOG = os.path.join(appid.state_dir(), "hang.log")
LIMIT = 4.0

_beat = [time.monotonic()]


def _watch():
    reported = False
    while True:
        time.sleep(1.0)
        late = time.monotonic() - _beat[0]
        if late > LIMIT and not reported:
            reported = True
            try:
                os.makedirs(os.path.dirname(LOG), exist_ok=True)
                with open(LOG, "a", encoding="utf-8") as fh:
                    fh.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')}: интерфейс не отвечает {late:.0f} с ===\n")
                    fh.flush()
                    faulthandler.dump_traceback(file=fh, all_threads=True)
            except OSError:
                pass
        elif late <= LIMIT:
            reported = False


_started = [False]


def start():
    if _started[0]:
        return
    _started[0] = True

    def beat():
        _beat[0] = time.monotonic()
        return True
    GLib.timeout_add(500, beat)
    threading.Thread(target=_watch, daemon=True).start()
