# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Очередь отложенных операций над разделами (без GTK).

Операции не выполняются сразу: каждая меняет ВИРТУАЛЬНУЮ копию дисков, и следующая операция
строится уже по этому результату (сжали -> создали раздел в освободившемся месте -> отформатировали).
Реальный диск не трогается, пока не вызван apply (скрипты уходят в Runner по порядку)."""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, List

from core.disk_logic import PlanError, plan_snapshot
from core.disk_model import Disk

STAMP_FMT = "%Y%m%d_%H%M%S"


@dataclass
class Op:
    kind: str                                     # shrink, grow, create, delete, format, label, wipe, hide, active
    target: str                                   # раздел или диск, к которому относится
    detail: str                                   # краткое описание (размер, ФС, метка)
    disk: str                                     # путь диска, например /dev/loop24
    script_fn: Callable[[str, str, str], str]     # (каталог бэкапов, метка времени, владелец) -> скрипт
    effect: Callable[[List[Disk]], None]          # меняет виртуальные диски


def stamp_plus(stamp: str, i: int) -> str:
    """Своя метка времени для i-й операции: файлы бэкапов одной очереди не затирают друг друга."""
    return (datetime.strptime(stamp, STAMP_FMT) + timedelta(seconds=i)).strftime(STAMP_FMT)


class OpQueue:
    def __init__(self, base: List[Disk]):
        self.base = base
        self.ops: List[Op] = []
        self._virt = None

    def __len__(self):
        return len(self.ops)

    def set_base(self, base: List[Disk]):
        """Новое реальное состояние (после применения или обновления списка дисков); очередь сбрасывается."""
        self.base = base
        self.clear()

    def virtual(self) -> List[Disk]:
        if self._virt is None:
            v = copy.deepcopy(self.base)
            for op in self.ops:
                op.effect(v)
            self._virt = v
        return self._virt

    def add(self, op: Op):
        trial = copy.deepcopy(self.virtual())
        op.effect(trial)                          # если эффект не применим - исключение, очередь не меняется
        self.ops.append(op)
        self._virt = trial

    def undo(self):
        if self.ops:
            self.ops.pop()
            self._virt = None

    def clear(self):
        self.ops = []
        self._virt = None

    def touched_disks(self) -> List[str]:
        seen = []
        for op in self.ops:
            if op.disk not in seen:
                seen.append(op.disk)
        return seen

    def scripts(self, bk_dir: str, stamp: str, owner: str = "") -> list:
        """[(op | None, скрипт)]: сначала копия таблиц затронутых дисков, затем операции по порядку."""
        if not self.ops:
            raise PlanError("Очередь пуста")
        out = []
        devs = [os.path.basename(p) for p in self.touched_disks()]
        snap = plan_snapshot(devs, bk_dir, stamp, "queue")
        if owner:
            snap += f"; rc=$?; chown -R {owner} '{bk_dir}'; exit $rc"
        out.append((None, snap))
        for i, op in enumerate(self.ops, 1):
            out.append((op, op.script_fn(bk_dir, stamp_plus(stamp, i), owner)))
        return out
