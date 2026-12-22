# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Уведомления о дисках: перегрев или ухудшение состояния (SMART). Без окна программы, GTK не нужен.
Вызывается из сборщика данных виджета (он и так периодически смотрит на диски). Уведомляет только когда стало ХУЖЕ,
а не каждый раз, пока диск горячий: прошлое состояние хранится в файле, между повторами - пауза."""
from __future__ import annotations

import json
import os
import subprocess
import shutil
import time
from typing import Callable, Dict, List, Optional
from . import appid

STATE = os.path.join(appid.state_dir(), "health_watch.json")
COOLDOWN = 6 * 3600
RANK = {"ok": 0, "unknown": 0, "warn": 1, "bad": 2}

# (заголовок «внимание», заголовок «опасность», совет при опасности, «температура»)
MSG = {
    "ru": ("Диск требует внимания: {n}", "Диск может выйти из строя: {n}", "Сделайте резервную копию важных данных.", "сейчас {t}°C"),
    "uk": ("Диск потребує уваги: {n}", "Диск може вийти з ладу: {n}", "Зробіть резервну копію важливих даних.", "зараз {t}°C"),
    "en": ("Disk needs attention: {n}", "Disk may fail: {n}", "Back up your important data.", "now {t}°C"),
    "de": ("Datenträger braucht Aufmerksamkeit: {n}", "Datenträger kann ausfallen: {n}", "Sichern Sie wichtige Daten.", "jetzt {t}°C"),
    "es": ("El disco necesita atención: {n}", "El disco puede fallar: {n}", "Haga una copia de sus datos importantes.", "ahora {t}°C"),
    "fr": ("Le disque demande de l’attention : {n}", "Le disque risque de tomber en panne : {n}", "Sauvegardez vos données importantes.", "actuellement {t}°C"),
    "pl": ("Dysk wymaga uwagi: {n}", "Dysk może ulec awarii: {n}", "Zrób kopię ważnych danych.", "teraz {t}°C"),
    "pt": ("O disco precisa de atenção: {n}", "O disco pode falhar: {n}", "Faça backup dos dados importantes.", "agora {t}°C"),
    "it": ("Il disco richiede attenzione: {n}", "Il disco potrebbe guastarsi: {n}", "Fai una copia dei dati importanti.", "ora {t}°C"),
    "tr": ("Disk dikkat istiyor: {n}", "Disk bozulabilir: {n}", "Önemli verilerinizi yedekleyin.", "şu an {t}°C"),
}


def _load(path: str) -> Dict[str, dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path: str, data: Dict[str, dict]) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def send(title: str, body: str) -> None:
    """Обычное (не временное) уведомление, чтобы его не пропустили; имя отправителя не совпадает с именем программы -
    иначе док рисует цифру на её значке."""
    exe = shutil.which("notify-send")
    if not exe:
        return
    try:
        subprocess.run([exe, "-a", "USS Health", "-i", "dialog-warning", "-u", "critical", title, body], timeout=15,
                       capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def check(groups: List[dict], reasons: Dict[str, str], lang: str, state_path: str = STATE,
          notifier: Callable[[str, str], None] = send, now: Optional[float] = None) -> List[str]:
    """Сравнивает состояние дисков с прошлым и уведомляет об ухудшении. Возвращает названия дисков, о которых сообщено.
    reasons: {ключ причины: понятный текст} на языке пользователя (из таблицы виджета)."""
    now = time.time() if now is None else now
    m = MSG.get(lang, MSG["en"])
    st = _load(state_path)
    told: List[str] = []
    for g in groups:
        if not g.get("devices") or g.get("health") in (None, "unknown") and not g.get("why"):
            continue
        key = str(g["devices"][0])
        name = g.get("name") or key
        rank = RANK.get(str(g.get("health")), 0)
        why = sorted(str(w) for w in g.get("why", []))
        new = key not in st
        prev = st.get(key) or {"rank": 0, "why": [], "t": 0}
        worse = rank > int(prev.get("rank", 0)) or bool(set(why) - set(prev.get("why", [])))
        if new:        # первый раз видим диск: молчим, если всё нормально; о серьёзном и о перегреве говорим сразу
            worse = rank >= 2 or "hot" in why
        urgent = rank >= 2 and int(prev.get("rank", 0)) < 2
        calm = not prev.get("t") or now - float(prev["t"]) >= COOLDOWN
        spoke = False
        if worse and rank >= 1 and (calm or urgent):
            lines = [reasons.get(w, w) for w in why]
            t = g.get("temp")
            if "hot" in why and t is not None:
                lines = [x + f" ({m[3].format(t=int(round(float(t))))})" if x == reasons.get("hot") else x for x in lines]
            if rank >= 2:
                lines.append(m[2])
            notifier((m[1] if rank >= 2 else m[0]).format(n=name), "\n".join(lines))
            told.append(name)
            spoke = True
        st[key] = {"rank": rank, "why": why, "t": now if spoke else float(prev.get("t", 0))}
    _save(state_path, st)
    return told
