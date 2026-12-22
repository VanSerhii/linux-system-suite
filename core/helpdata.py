# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Справка: разбор текстовых файлов статей (core/help/<язык>.txt) и поиск по ним. Без GTK.

Формат файла:
    @@ Название группы                   группа для следующих статей (карточки на главной странице)
    == id | Заголовок | Короткое описание для карточки
    IMG: имя_картинки | подпись          картинка из app/help/img (без расширения)
    LEG: 1 | пояснение цифры на картинке  (подряд идущие строки - одна легенда)
    ## Подзаголовок
    Обычный абзац (соседние строки склеиваются; пустая строка - новый абзац).
    - пункт списка
    1. шаг по порядку
    TIP: совет      WARN: важное предупреждение
    GO: tab_rec#disk | Текст кнопки          кнопка перехода (цели те же, что в мастере «Что случилось?»)
"""
from __future__ import annotations

import os
import re
from typing import Dict, List, Optional

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "help")
FALLBACK = "en"
_NUM = re.compile(r"^(\d+)\.\s+(.*)$")


def parse(text: str) -> List[dict]:
    topics: List[dict] = []
    cur: Optional[dict] = None
    group = ""
    para: List[str] = []

    def flush():
        if para and cur is not None:
            cur["blocks"].append(("p", " ".join(para)))
        para.clear()

    def push_list(kind, item):
        flush()
        b = cur["blocks"]
        if b and b[-1][0] == kind:
            b[-1][1].append(item)
        else:
            b.append((kind, [item]))

    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#!") or line.startswith("// "):
            continue
        if line.startswith("@@ "):
            flush()
            group = line[3:].strip()
            continue
        if line.startswith("== "):
            flush()
            parts = [p.strip() for p in line[3:].split(" | ", 2)]
            if len(parts) != 3:
                raise ValueError(f"плохой заголовок статьи: {line!r}")
            cur = {"id": parts[0], "title": parts[1], "summary": parts[2], "group": group, "blocks": []}
            topics.append(cur)
            continue
        if cur is None:
            continue
        if not line:
            flush()
        elif line.startswith("## "):
            flush()
            cur["blocks"].append(("h", line[3:].strip()))
        elif line.startswith("IMG: "):
            flush()
            name, _, cap = line[5:].partition(" | ")
            cur["blocks"].append(("img", name.strip(), cap.strip()))
        elif line.startswith("LEG: "):
            num, _, txt = line[5:].partition(" | ")
            push_list("leg", (num.strip(), txt.strip()))
        elif line.startswith("TIP: "):
            flush()
            cur["blocks"].append(("tip", line[5:].strip()))
        elif line.startswith("WARN: "):
            flush()
            cur["blocks"].append(("warn", line[6:].strip()))
        elif line.startswith("GO: "):
            flush()
            tgt, _, lbl = line[4:].partition(" | ")
            cur["blocks"].append(("go", tgt.strip(), lbl.strip()))
        elif line.startswith("- "):
            push_list("ul", line[2:].strip())
        elif _NUM.match(line):
            push_list("ol", _NUM.match(line).group(2))
        else:
            para.append(line)
    flush()
    return topics


def load(lang: str, base: str = HERE) -> List[dict]:
    """Статьи на языке lang; нет файла - английские."""
    for code in (lang, FALLBACK):
        p = os.path.join(base, f"{code}.txt")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return parse(f.read())
    return []


def available(base: str = HERE) -> List[str]:
    return sorted(f[:-4] for f in os.listdir(base) if f.endswith(".txt"))


def signature(topics: List[dict]) -> list:
    """Структура статей без слов: по ней проверяют, что переводы повторяют оригинал."""
    out = []
    for t in topics:
        sig = []
        for b in t["blocks"]:
            if b[0] in ("ul", "ol"):
                sig.append((b[0], len(b[1])))
            elif b[0] == "leg":
                sig.append(("leg", tuple(n for n, _ in b[1])))
            elif b[0] == "img":
                sig.append(("img", b[1]))
            elif b[0] == "go":
                sig.append(("go", b[1]))
            else:
                sig.append((b[0],))
        out.append((t["id"], t["group"] != "", tuple(sig)))
    return out


def plain_text(t: dict) -> str:
    parts = [t["title"], t["summary"]]
    for b in t["blocks"]:
        if b[0] in ("ul", "ol"):
            parts.extend(b[1])
        elif b[0] == "leg":
            parts.extend(x for _, x in b[1])
        elif b[0] == "img":
            parts.append(b[2])
        elif b[0] == "go":
            parts.append(b[2])
        else:
            parts.append(b[1])
    return " ".join(parts)


def search(topics: List[dict], query: str) -> List[dict]:
    """Статьи, подходящие под запрос: совпадения в заголовке весят больше, окончания слов не важны."""
    words = [w for w in query.lower().replace(",", " ").split() if len(w) >= 2]
    if not words:
        return list(topics)
    scored = []
    for n, t in enumerate(topics):
        title = (t["title"] + " " + t["summary"]).lower()
        body = plain_text(t).lower()
        hit = 0
        for w in words:
            stem = w[:-2] if len(w) >= 5 else w
            if w in title:
                hit += 4
            elif stem in title:
                hit += 3
            elif w in body:
                hit += 2
            elif stem in body:
                hit += 1
        if hit:
            scored.append((-hit, n, t))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [t for _, _, t in scored]


def image_size(path: str) -> Dict[str, int]:
    """Ширина/высота PNG из заголовка (без PIL)."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return {"w": 0, "h": 0}
    return {"w": int.from_bytes(head[16:20], "big"), "h": int.from_bytes(head[20:24], "big")}


# Какая статья справки подходит к открытому разделу (кнопка «?» в шапке и клавиша F1)
TAB_TOPICS = {"tab_health": "health", "tab_wizard": "wizard", "tab_space": "space", "tab_diskmgr": "diskmgr",
              "tab_backup": "backup", "tab_rec": "recovery", "tab_clean": "cleaner", "tab_uninst": "apps",
              "tab_auto": "autostart", "tab_ram": "ram", "tab_history": "history", "tab_sysinfo": "health", "tab_help": "start", "tab_about": "about"}
SECTION_TOPICS = {("tab_space", "large"): "large", ("tab_space", "dups"): "large", ("tab_uninst", "kernels"): "kernels"}


def topic_for(tab_key: str, section: str = "") -> str:
    """Идентификатор статьи для раздела (и подраздела); для неизвестного - «С чего начать»."""
    return SECTION_TOPICS.get((tab_key, section)) or TAB_TOPICS.get(tab_key, "start")
