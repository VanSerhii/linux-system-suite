#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Проверка черновиков переводов: python3 tools/i18n_check.py <папка_i18n> [язык ...]
Папка: src/cNN.tsv (английский оригинал), out/<язык>_cNN.tsv (перевод). Строка: ключ<TAB>текст, \\n = перевод строки."""
import glob
import os
import re
import sys

TECH = ["NTFS", "APFS", "SMART", "GPT", "LBA", "MBR", "HFS", "RAM", "USB", "TRIM", "FAT", "EFI", "PPA", "SSD", "FS",
        "ISO", "APT", "TestDisk", "PARTUUID", "UUID", "FAT32", "FileVault", "HDD", "NVMe", "XFS",
        "PhotoRec", "EXT4", "VanSerhii", "ext4", "btrfs", "sudo", "apt"]
UNITS = {"MB": "Mo", "GB": "Go", "KB": "Ko", "TB": "To", "MiB": "Mio", "GiB": "Gio"}   # французские обозначения
ALLOW_SAME = {"Label", "Swap", "OK", "ok", "SMART", "Root"}
EN_WORDS = ["the", "will", "your", "with", "this", "that", "are", "not", "from", "and", "you", "before", "after"]
# термины: английский шаблон -> {язык: допустимые корни} (корень должен встретиться в переводе, без учёта регистра)
GLOSS = {
    r"\bTrash\b": {"de": ["papierkorb"], "es": ["papelera"], "fr": ["corbeille"], "pl": ["kosz"], "pt": ["lixeira"],
                   "it": ["cestino"], "tr": ["çöp"]},
    r"\bbackups?\b|\bBackups?\b": {"de": ["sicher", "backup"], "es": ["copia", "respaldo"], "fr": ["sauvegarde"],
                                   "pl": ["kopi"], "pt": ["backup", "cópia"], "it": ["backup", "copia"], "tr": ["yedek"]},
    r"\bpartitions?\b": {"de": ["partition"], "es": ["partici"], "fr": ["partition"], "pl": ["partycj"],
                         "pt": ["partiç"], "it": ["partizion"], "tr": ["bölüm"]},
    r"\bclon(e|ing)\b|\bClon(e|ing)\b": {"de": ["klon"], "es": ["clon"], "fr": ["clon"], "pl": ["klon"], "pt": ["clon"],
                                         "it": ["clon"], "tr": ["klon"]},
}


def unesc(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            out.append("\n" if s[i + 1] == "n" else s[i + 1])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def load(path):
    d, errs = {}, []
    for n, ln in enumerate(open(path, encoding="utf-8").read().split("\n"), 1):
        if not ln.strip():
            continue
        if "\t" not in ln:
            errs.append(f"{os.path.basename(path)}:{n}: нет табуляции")
            continue
        k, v = ln.split("\t", 1)
        if k in d:
            errs.append(f"{k}: дубль")
        d[k] = unesc(v)
    return d, errs


def ph(s):
    return sorted(re.findall(r"\{[^{}]*\}", s))


def check_pair(lang, k, en, tr):
    err, warn = [], []
    if not tr.strip():
        return [f"{k}: пусто"], warn
    if ph(en) != ph(tr):
        err.append(f"{k}: плейсхолдеры {ph(en)} != {ph(tr)}")
    try:
        tr.format(**{n: 1 for n in re.findall(r"\{(\w+)", tr)})
    except (ValueError, KeyError, IndexError) as e:
        err.append(f"{k}: format() падает: {e}")
    if en.count("\n") != tr.count("\n"):
        err.append(f"{k}: переносов строк {en.count(chr(10))} != {tr.count(chr(10))}")
    if en != en.strip() and (en[:1].isspace() != tr[:1].isspace() or en[-1:].isspace() != tr[-1:].isspace()):
        err.append(f"{k}: края/пробелы")
    if lang not in ("ru", "uk") and re.search(r"[\u0400-\u04FF]", tr):
        err.append(f"{k}: кириллица в переводе")
    if lang != "zh" and re.search(r"[\u3000-\u9FFF]", tr):
        err.append(f"{k}: иероглифы")
    for t in TECH:
        if re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", en) and not re.search(
                r"(?<![\w])" + re.escape(t) + r"(?![\w])", tr):
            err.append(f"{k}: потерян термин {t}")
    for t in re.findall(r"(?:~/|(?<![\w])/)[\w./~-]*[\w/]", en):
        if len(t) > 2 and t not in tr and t != "/s":
            err.append(f"{k}: потерян путь {t}")
    for u, fr in UNITS.items():
        if re.search(r"(?<![\w])" + u + r"(?![\w])", en):
            ok = u in tr or (lang == "fr" and fr in tr)
            if not ok:
                err.append(f"{k}: потеряна единица {u}")
    caps = [w for w in re.findall(r"\b[A-Z]{5,}\b", en) if w not in TECH]
    if caps and not re.search(r"[A-ZÄÖÜÇŞĞİÑÁÉÍÓÚÀÈÙÂÊÎÔÛŁŚŻŹĆŃÃÕ]{4,}", tr):
        warn.append(f"{k}: в оригинале ВЕРХНИЙ РЕГИСТР ({caps[0]}), в переводе нет")
    low = re.findall(r"[a-zäöüßçşğıñáéíóúàèùâêîôûœłśżźćńãõ']+", tr.lower())
    hits = [w for w in EN_WORDS if w in low]
    if len(hits) >= 2 and not (lang == "en"):
        warn.append(f"{k}: похоже на английский ({', '.join(hits)})")
    if tr == en and len(en) > 5 and en not in ALLOW_SAME and not re.fullmatch(r"[\W\d]*|\{[^}]*\}", en):
        warn.append(f"{k}: не переведено")
    for pat, per in GLOSS.items():
        if re.search(pat, en) and lang in per and not any(r in tr.lower() for r in per[lang]):
            warn.append(f"{k}: термин по глоссарию {per[lang]}")
    n = len(en)
    if n >= 12 and len(tr) > 1.7 * n + 8:
        warn.append(f"{k}: длиннее оригинала в {len(tr)/n:.1f} раза")
    elif 4 < n <= 26 and len(tr) > 1.4 * n + 6:
        warn.append(f"{k}: короткая подпись, длина {len(tr)} против {n} (может не влезть)")
    if n >= 20 and len(tr) < 0.4 * n:
        warn.append(f"{k}: подозрительно коротко ({len(tr)} против {n})")
    for ch in "…:":
        if en.rstrip().endswith(ch) and not tr.rstrip().rstrip(" \u00a0").endswith(ch):
            warn.append(f"{k}: оригинал оканчивается на «{ch}»")
    return err, warn


def main():
    root = sys.argv[1]
    langs = sys.argv[2:] or sorted({os.path.basename(p).split("_")[0] for p in glob.glob(os.path.join(root, "out", "*_c*.tsv"))})
    total_e = total_w = 0
    for lang in langs:
        for sp in sorted(glob.glob(os.path.join(root, "src", "c*.tsv"))):
            cid = os.path.basename(sp)[:-4]
            op = os.path.join(root, "out", f"{lang}_{cid}.tsv")
            if not os.path.exists(op):
                print(f"[{lang}] {cid}: нет файла")
                total_e += 1
                continue
            en, e0 = load(sp)
            tr, e1 = load(op)
            errs = e0 + e1
            warns = []
            for k in en:
                if k not in tr:
                    errs.append(f"{k}: нет перевода")
                    continue
                e, w = check_pair(lang, k, en[k], tr[k])
                errs += e
                warns += w
            for k in tr:
                if k not in en:
                    errs.append(f"{k}: лишний ключ")
            for x in errs:
                print(f"[{lang}] {cid} ERR  {x}")
            for x in warns:
                print(f"[{lang}] {cid} warn {x}")
            total_e += len(errs)
            total_w += len(warns)
    print(f"ИТОГО: ошибок {total_e}, предупреждений {total_w}")
    return 1 if total_e else 0


if __name__ == "__main__":
    sys.exit(main())
