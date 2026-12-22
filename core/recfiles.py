# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Найденные PhotoRec файлы: список, проверка целостности, возврат выбранных в понятную папку."""
from __future__ import annotations

import os
import shutil
import re
import struct
import time
import zipfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .recover_logic import _EXT_FAMILY

IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"}


@dataclass
class Rec:
    path: str
    name: str
    ext: str
    family: str          # photo/video/audio/doc/archive/other
    size: int
    state: str           # ok / damaged / unknown
    meta: dict = field(default_factory=dict)   # date / model / title - если удалось прочитать из файла


def _tail(path: str, n: int) -> bytes:
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        sz = fh.tell()
        fh.seek(max(0, sz - n))
        return fh.read(n)


def _head(path: str, n: int) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(n)


def integrity(path: str, ext: str) -> str:
    """ok / damaged / unknown - по началу и концу файла (быстро, без разбора содержимого)."""
    try:
        if os.path.getsize(path) == 0:
            return "damaged"
        ext = ext.lower()
        if ext in ("jpg", "jpeg"):
            h, t = _head(path, 3), _tail(path, 2048).rstrip(b"\0")
            return "ok" if h[:2] == b"\xff\xd8" and t.endswith(b"\xff\xd9") else "damaged"
        if ext == "png":
            return "ok" if _head(path, 8) == b"\x89PNG\r\n\x1a\n" and b"IEND" in _tail(path, 64) else "damaged"
        if ext == "gif":
            return "ok" if _head(path, 3) == b"GIF" and _tail(path, 16).rstrip(b"\0").endswith(b"\x3b") else "damaged"
        if ext == "pdf":
            return "ok" if _head(path, 5) == b"%PDF-" and b"%%EOF" in _tail(path, 2048) else "damaged"
        if ext in ("zip", "docx", "xlsx", "pptx", "odt", "ods"):
            return "ok" if _head(path, 2) == b"PK" and b"PK\x05\x06" in _tail(path, 70000) else "damaged"
        if ext in ("mp4", "mov", "m4a", "3gp"):
            h, t = _head(path, 1 << 20), _tail(path, 1 << 20)
            return "ok" if b"ftyp" in h[:16] and (b"moov" in h or b"moov" in t) else "damaged"
    except OSError:
        return "unknown"
    return "unknown"


def _exif(path: str) -> dict:
    """Дата съёмки и модель камеры из EXIF (JPEG)."""
    data = _head(path, 1 << 17)
    i = data.find(b"Exif\0\0")
    if i < 0:
        return {}
    t = data[i + 6:]
    if t[:2] == b"II":
        e = "<"
    elif t[:2] == b"MM":
        e = ">"
    else:
        return {}

    def u16(o):
        return struct.unpack(e + "H", t[o:o + 2])[0]

    def u32(o):
        return struct.unpack(e + "I", t[o:o + 4])[0]

    def ifd(off):
        res = {}
        n = u16(off)
        for k in range(min(n, 200)):
            b = off + 2 + k * 12
            tag, typ, cnt = u16(b), u16(b + 2), u32(b + 4)
            if typ == 2:
                vo = b + 8 if cnt <= 4 else u32(b + 8)
                res[tag] = t[vo:vo + cnt].split(b"\0")[0].decode("ascii", "ignore").strip()
            elif tag == 0x8769:
                res[tag] = u32(b + 8)
        return res
    out = {}
    try:
        main = ifd(u32(4))
        sub = ifd(main[0x8769]) if isinstance(main.get(0x8769), int) else {}
        d = sub.get(0x9003) or main.get(0x0132) or ""
        m = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)", d)
        if m and m.group(1) != "0000":
            out["date"] = "%s-%s-%s %s:%s:%s" % m.groups()
        if main.get(0x0110):
            out["model"] = main[0x0110][:40]
    except (struct.error, IndexError, KeyError, ValueError):
        return out
    return out


def meta(path: str, ext: str) -> dict:
    """Что можно узнать о файле для понятного имени: дата и камера у фото, заголовок у документов, песен."""
    try:
        ext = ext.lower()
        if ext in ("jpg", "jpeg"):
            return _exif(path)
        if ext in ("docx", "xlsx", "pptx", "odt", "ods", "odp"):
            with zipfile.ZipFile(path) as z:
                for name in ("docProps/core.xml", "meta.xml"):
                    if name in z.namelist():
                        m = re.search(r"<dc:title>([^<]{1,100})</dc:title>", z.read(name)[:200000].decode("utf-8", "ignore"))
                        if m and m.group(1).strip():
                            return {"title": m.group(1).strip()}
            return {}
        if ext == "pdf":
            data = _head(path, 1 << 16) + _tail(path, 1 << 16)
            m = re.search(rb"/Title\s*\(([^)\\]{1,100})\)", data)
            if m:
                tt = m.group(1).decode("latin-1").strip()
                return {"title": tt} if tt else {}
            return {}
        if ext == "mp3":
            t = _tail(path, 128)
            if t[:3] == b"TAG":
                title = t[3:33].split(b"\0")[0].decode("latin-1").strip()
                art = t[33:63].split(b"\0")[0].decode("latin-1").strip()
                if title:
                    return {"title": f"{art} - {title}" if art else title}
    except (OSError, zipfile.BadZipFile, KeyError, ValueError, struct.error):
        return {}
    return {}


def _safe(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", name).strip(" .")
    return name[:80]


RUN_RE = re.compile(r"^\d{4}-\d\d-\d\d_\d\d-\d\d(_\d+)?$")


def new_run_dir(outdir: str, now: Optional[float] = None) -> str:
    """Папка этого запуска внутри папки результатов: «2026-12-19_16-45». Занятое имя не трогаем - добавляем номер."""
    base = os.path.join(outdir, time.strftime("%Y-%m-%d_%H-%M", time.localtime(now)))
    path, n = base, 1
    while os.path.exists(path):
        n += 1
        path = f"{base}_{n}"
    return path


def latest_run(outdir: str) -> str:
    """Самый свежий запуск с найденными файлами; если датированных папок нет (старые результаты) - сама папка результатов."""
    try:
        runs = sorted((d for d in os.listdir(outdir) if RUN_RE.match(d) and os.path.isdir(os.path.join(outdir, d))), reverse=True)
    except OSError:
        return outdir
    return os.path.join(outdir, runs[0]) if runs else outdir


def list_found(outdir: str, check: bool = True) -> List[Rec]:
    out: List[Rec] = []
    try:
        dirs = sorted(d for d in os.listdir(outdir) if d.startswith("recup_dir"))
    except OSError:
        return out
    for d in dirs:
        base = os.path.join(outdir, d)
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for n in names:
            p = os.path.join(base, n)
            if not os.path.isfile(p) or os.path.islink(p):
                continue
            ext = n.rsplit(".", 1)[-1].lower() if "." in n else ""
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            out.append(Rec(p, n, ext, _EXT_FAMILY.get(ext, "other"), size, integrity(p, ext) if check else "unknown",
                           meta(p, ext) if check else {}))
    return out


def counts(items: List[Rec]) -> Dict[str, int]:
    c = {"all": len(items)}
    for r in items:
        c[r.family] = c.get(r.family, 0) + 1
    return c


def filter_recs(items: List[Rec], family: str = "all", query: str = "", hide_damaged: bool = True) -> List[Rec]:
    q = (query or "").strip().lower()
    return [r for r in items if (family == "all" or r.family == family) and (not q or q in r.name.lower())
            and not (hide_damaged and r.state == "damaged")]


def _unique(path: str) -> str:
    if not os.path.lexists(path):
        return path
    b, e = os.path.splitext(path)
    k = 1
    while os.path.lexists(f"{b} ({k}){e}"):
        k += 1
    return f"{b} ({k}){e}"


def restore_selected(items: List[Rec], dest: str, folder_names: Dict[str, str]) -> List[str]:
    """Переносит выбранное в dest/<папка типа>/<Тип>_0001.ext. Возвращает новые пути. Источник - только recup_dir."""
    moved: List[str] = []
    counters: Dict[str, int] = {}
    for r in items:
        if "recup_dir" not in r.path or not os.path.isfile(r.path):
            continue
        fam = folder_names.get(r.family, r.family)
        folder = os.path.join(dest, fam)
        os.makedirs(folder, exist_ok=True)
        counters[r.family] = counters.get(r.family, 0) + 1
        nice = _safe(r.meta.get("title", "")) if r.meta.get("title") else ""
        if not nice and r.meta.get("date"):
            nice = r.meta["date"].replace(":", "-").replace(" ", "_")
        if nice:
            name = nice + (f".{r.ext}" if r.ext else "")
        else:
            while True:
                name = f"{fam}_{counters[r.family]:04d}" + (f".{r.ext}" if r.ext else "")
                if not os.path.lexists(os.path.join(folder, name)):
                    break
                counters[r.family] += 1
        target = _unique(os.path.join(folder, name))
        shutil.move(r.path, target)
        moved.append(target)
    return moved


def foreign_owned(outdir: str, uid: int, sample: int = 5) -> bool:
    """Есть ли в папках результата (recup_dir.*) файлы или папки другого владельца (обычно root после остановленного поиска).
    Проверяются сами папки и несколько первых файлов в каждой: этого достаточно и работает мгновенно."""
    try:
        names = [d for d in os.listdir(outdir) if d.startswith("recup_dir")]
    except OSError:
        return False
    for d in names:
        p = os.path.join(outdir, d)
        try:
            if os.lstat(p).st_uid != uid:
                return True
            with os.scandir(p) as it:
                for i, e in enumerate(it):
                    if i >= sample:
                        break
                    if e.stat(follow_symlinks=False).st_uid != uid:
                        return True
        except OSError:
            continue
    return False


def chown_script(outdir: str, user: str) -> str:
    """Скрипт (от root) возвращает пользователю только папки recup_dir.* и photorec.log внутри outdir. Ссылки не разыменовываются."""
    import re
    import shlex
    if not re.match(r"^[a-z_][a-z0-9_-]{0,31}$", user or ""):
        raise ValueError("Недопустимое имя пользователя")
    if not outdir.startswith("/") or "\n" in outdir or ".." in outdir.split("/") or len([x for x in outdir.split("/") if x]) < 2:
        raise ValueError("Недопустимая папка")
    q, u = shlex.quote(outdir.rstrip("/")), shlex.quote(user)
    return (f"find -P {q} -maxdepth 1 \\( -name 'recup_dir.*' -o -name photorec.log \\) "
            f"-exec chown -R -h {u}:{u} {{}} +; echo done")


def clean_leftovers(outdir: str) -> int:
    """Удаляет папки recup_dir.* (только внутри outdir). Возвращает число удалённых файлов."""
    n = 0
    try:
        names = [d for d in os.listdir(outdir) if d.startswith("recup_dir")]
    except OSError:
        return 0
    for d in names:
        p = os.path.join(outdir, d)
        if os.path.isdir(p) and not os.path.islink(p):
            for _r, _d, files in os.walk(p):
                n += len(files)
            shutil.rmtree(p, ignore_errors=True)
    return n


def is_image(r: Rec) -> bool:
    return r.ext in IMAGE_EXT


_ = Optional
