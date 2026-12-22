# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Резервные копии папок с версиями (как «Машина времени»): каждая копия - отдельная папка с датой, но файлы, которые
не менялись, не копируются заново, а связываются жёсткими ссылками с прошлой версией. Поэтому версий можно хранить много,
а места они занимают немногим больше одной копии.

Источник только читается. Копия собирается во временной папке и появляется под своим именем лишь целиком.
Ошибка чтения одного файла не прерывает копирование: она записывается в отчёт.
"""
from __future__ import annotations

import fnmatch
import gzip
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from . import backup_codec as C

DEFAULT_EXCLUDES = [".cache", "node_modules", "__pycache__", "Trash", ".Trash-*", "lost+found", "*.tmp", ".gvfs"]
MANIFEST = ".suite_manifest.json.gz"
MANIFEST_ENC = ".suite_manifest.enc"        # у зашифрованных версий список файлов тоже зашифрован
META = ".suite_meta.json"
_SNAP = re.compile(r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$")
CHUNK = 1024 * 1024


class Cancelled(Exception):
    pass


@dataclass
class Stats:
    path: str = ""
    files: int = 0
    total_bytes: int = 0
    new_bytes: int = 0
    linked: int = 0
    stored_bytes: int = 0       # сколько новые файлы реально заняли на диске (после сжатия)
    errors: List[str] = field(default_factory=list)


@dataclass
class Snapshot:
    name: str          # 2026-12-16_12-00-00
    path: str
    meta: Dict[str, object]


def excluded(name: str, patterns) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def _labels(sources: List[str]) -> List[Tuple[str, str]]:
    """[(метка, путь)] - метка = имя папки, повторы получают номер."""
    used: Dict[str, int] = {}
    out = []
    for s in sources:
        b = os.path.basename(s.rstrip("/")) or "root"
        n = used.get(b, 0) + 1
        used[b] = n
        out.append((b if n == 1 else f"{b}_{n}", s))
    return out


def walk(src: str, patterns):
    """Обход источника: (абсолютный путь, относительный путь, kind d/f/l, stat). Исключённые имена пропускаются."""
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        cur = os.path.join(src, rel_dir) if rel_dir else src
        try:
            it = sorted(os.scandir(cur), key=lambda e: e.name)
        except OSError as e:
            yield cur, rel_dir, "err", e
            continue
        for e in it:
            if excluded(e.name, patterns):
                continue
            rel = os.path.join(rel_dir, e.name) if rel_dir else e.name
            try:
                st = e.stat(follow_symlinks=False)
            except OSError as ex:
                yield e.path, rel, "err", ex
                continue
            if e.is_symlink():
                yield e.path, rel, "l", st
            elif e.is_dir(follow_symlinks=False):
                yield e.path, rel, "d", st
                stack.append(rel)
            elif e.is_file(follow_symlinks=False):
                yield e.path, rel, "f", st


def list_snapshots(base: str) -> List[Snapshot]:
    out = []
    try:
        names = sorted(os.listdir(base), reverse=True)
    except OSError:
        return []
    for n in names:
        p = os.path.join(base, n)
        if _SNAP.match(n) and os.path.isdir(p):
            try:
                with open(os.path.join(p, META), encoding="utf-8") as fh:
                    meta = json.load(fh)
            except (OSError, ValueError):
                meta = {}
            out.append(Snapshot(n, p, meta))
    return out


def load_manifest(snap: str, key: Optional[bytes] = None) -> Dict[str, list]:
    """Список файлов версии. У зашифрованной версии без ключа возвращает пустой словарь."""
    try:
        enc = os.path.join(snap, MANIFEST_ENC)
        if os.path.exists(enc):
            if not key:
                return {}
            return json.loads(C.decode_bytes(enc, key).decode("utf-8"))
        with gzip.open(os.path.join(snap, MANIFEST), "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def snap_meta(snap: str) -> Dict[str, object]:
    try:
        with open(os.path.join(snap, META), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def is_encrypted(snap: str) -> bool:
    return bool(snap_meta(snap).get("enc"))


def _codec(meta: Dict[str, object]) -> Tuple[str, bool]:
    return (str(meta.get("comp") or "none"), bool(meta.get("enc")))


def key_for(snap: str, password: Optional[str]) -> Optional[bytes]:
    """Ключ для зашифрованной версии (None для обычной). Неверный пароль - C.WrongPassword."""
    if not is_encrypted(snap):
        return None
    if not password:
        raise C.NeedPassword("Нужен пароль")
    return C.open_key(os.path.dirname(snap.rstrip("/")), password)


def _finish_file(dst: str, st) -> None:
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    try:
        os.chmod(dst, st.st_mode & 0o7777)
    except OSError:
        pass


def _copy_file(src: str, dst: str, st, cancel) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(src, "rb") as a, open(dst, "wb") as b:
        while True:
            if cancel and cancel():
                raise Cancelled()
            buf = a.read(CHUNK)
            if not buf:
                break
            h.update(buf)
            b.write(buf)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    try:
        os.chmod(dst, st.st_mode & 0o7777)
    except OSError:
        pass
    return h.hexdigest()


def run_backup(sources: List[str], dest: str, name: str, excludes=None, keep: int = 10,
               cb: Optional[Callable[[int, int, str], None]] = None, cancel: Optional[Callable[[], bool]] = None,
               now: Optional[float] = None, comp: str = "none", password: Optional[str] = None) -> Stats:
    excludes = DEFAULT_EXCLUDES if excludes is None else excludes
    if not sources or not dest or not name:
        raise ValueError("Не заданы папки, место или имя копии")
    for s in sources:
        if not os.path.isdir(s):
            raise ValueError(f"Папка не найдена: {s}")
    base = os.path.join(dest, name)
    for s in sources:
        if os.path.realpath(base).startswith(os.path.realpath(s).rstrip("/") + "/") or os.path.realpath(s) == os.path.realpath(base):
            raise ValueError("Копии нельзя сохранять внутрь копируемой папки")
    if comp not in C.COMP:
        raise ValueError("Неизвестный способ сжатия")
    os.makedirs(base, exist_ok=True)
    ekey = None
    if password:
        if not C.have_crypto():
            raise ValueError("Для шифрования нужен пакет python3-cryptography")
        ekey = C.open_key(base, password, create=True)
    transformed = comp != "none" or ekey is not None
    ts = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now if now is not None else time.time()))
    final, tmp = os.path.join(base, ts), os.path.join(base, ".partial-" + ts)
    if os.path.exists(final):
        raise ValueError("Копия с таким временем уже есть — подождите секунду")
    shutil.rmtree(tmp, ignore_errors=True)
    snaps = list_snapshots(base)
    prev = snaps[0].path if snaps else ""
    # жёсткие ссылки возможны, только если прошлая версия хранится в том же виде (то же сжатие и шифрование)
    if prev and _codec(snaps[0].meta) != (comp, ekey is not None):
        prev = ""
    prev_man = load_manifest(prev, ekey) if prev else {}
    labels = _labels(sources)
    stats = Stats(path=final)
    entries = []
    total = 0
    for label, src in labels:
        for ap, rel, kind, st in walk(src, excludes):
            if kind == "err":
                stats.errors.append(f"{ap}: {st}")
                continue
            entries.append((label, ap, rel, kind, st))
            if kind == "f":
                total += st.st_size
    stats.total_bytes = total
    manifest: Dict[str, list] = {}
    done = 0
    can_link = True
    try:
        os.makedirs(tmp)
        for label, src in labels:
            os.makedirs(os.path.join(tmp, label), exist_ok=True)
        for label, ap, rel, kind, st in entries:
            if cancel and cancel():
                raise Cancelled()
            key = f"{label}/{rel}"
            dst = os.path.join(tmp, key)
            try:
                if kind == "d":
                    os.makedirs(dst, exist_ok=True)
                elif kind == "l":
                    os.symlink(os.readlink(ap), dst)
                else:
                    rec = prev_man.get(key)
                    linked = False
                    if can_link and rec and rec[0] == st.st_size and rec[1] == st.st_mtime_ns:
                        try:
                            os.link(os.path.join(prev, key), dst)
                            manifest[key] = rec
                            stats.linked += 1
                            linked = True
                        except OSError:
                            if not os.path.exists(os.path.join(prev, key)):
                                pass            # файл в прошлой версии пропал - копируем заново
                            else:
                                can_link = False
                    if not linked:
                        if transformed:
                            digest, real = C.encode_file(ap, dst, C.comp_id(comp), ekey, cancel)
                            _finish_file(dst, st)
                            stats.stored_bytes += os.path.getsize(dst)
                            manifest[key] = [real, st.st_mtime_ns, digest]
                        else:
                            digest = _copy_file(ap, dst, st, cancel)
                            manifest[key] = [st.st_size, st.st_mtime_ns, digest]
                            stats.stored_bytes += st.st_size
                        stats.new_bytes += st.st_size
                    stats.files += 1
                    done += st.st_size
                    if cb:
                        cb(done, total, key)
            except Cancelled:
                raise
            except OSError as e:
                if getattr(e, "errno", 0) == 28:                    # ENOSPC: места нет - дальше смысла нет
                    raise
                stats.errors.append(f"{ap}: {e.strerror or e}")
                try:
                    if os.path.lexists(dst) and kind == "f":
                        os.unlink(dst)
                except OSError:
                    pass
        if ekey is not None:
            with open(os.path.join(tmp, MANIFEST_ENC), "wb") as fh:
                fh.write(C.encode_bytes(json.dumps(manifest).encode("utf-8"), 1, ekey))
        else:
            with gzip.open(os.path.join(tmp, MANIFEST), "wt", encoding="utf-8") as fh:
                json.dump(manifest, fh)
        meta = {"created": ts, "sources": sources, "files": stats.files, "bytes": total, "new_bytes": stats.new_bytes,
                "linked": stats.linked, "errors": len(stats.errors), "stored_bytes": stats.stored_bytes,
                "comp": comp, "enc": ekey is not None}
        with open(os.path.join(tmp, META), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False)
        os.rename(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    prune(base, keep)
    return stats


def prune(base: str, keep: int) -> List[str]:
    """Удаляет самые старые версии сверх лимита. Последнюю версию не удаляет никогда."""
    keep = max(1, int(keep))
    removed = []
    for s in list_snapshots(base)[keep:]:
        shutil.rmtree(s.path, ignore_errors=True)
        removed.append(s.name)
    return removed


def delete_snapshot(path: str) -> None:
    if not _SNAP.match(os.path.basename(path.rstrip("/"))) or not os.path.exists(os.path.join(path, META)):
        raise ValueError("Это не папка версии резервной копии")
    shutil.rmtree(path)


def verify(snap: str, deep: bool = True, cb=None, cancel=None, password: Optional[str] = None) -> Tuple[int, List[str]]:
    """Проверка копии: файлы на месте, размеры верны, при deep - ещё и содержимое по контрольным суммам.
    У зашифрованной версии нужен пароль; сжатая/зашифрованная проверяется распаковкой (это же проверяет целостность)."""
    key = key_for(snap, password)
    transformed = _codec(snap_meta(snap)) != ("none", False)
    man = load_manifest(snap, key)
    if not man:
        return 0, ["Не найден список файлов копии"]
    problems: List[str] = []
    done = 0
    total = sum(r[0] for r in man.values()) or 1
    for mkey, (size, _mt, digest) in man.items():
        if cancel and cancel():
            raise Cancelled()
        p = os.path.join(snap, mkey)
        try:
            if transformed:
                if not C.is_encoded(p):
                    problems.append(f"{mkey}: файл не найден или это не файл копии")
                elif deep:
                    h, n = C.decode_to(p, None, key, cancel)
                    if n != size:
                        problems.append(f"{mkey}: другой размер")
                    elif h != digest:
                        problems.append(f"{mkey}: содержимое повреждено")
            elif os.path.getsize(p) != size:
                problems.append(f"{mkey}: другой размер")
            elif deep:
                h = hashlib.blake2b(digest_size=16)
                with open(p, "rb") as fh:
                    while True:
                        b = fh.read(CHUNK)
                        if not b:
                            break
                        h.update(b)
                if h.hexdigest() != digest:
                    problems.append(f"{mkey}: содержимое повреждено")
        except C.BadFile as e:
            problems.append(f"{mkey}: {e}")
        except OSError as e:
            problems.append(f"{mkey}: {e.strerror or e}")
        done += size
        if cb:
            cb(done, total, mkey)
    return len(man), problems


def restore(snap: str, target: str, subpath: str = "", cb=None, cancel=None, stamp: str = "",
            password: Optional[str] = None) -> Stats:
    """Восстановление в папку target (создаётся). Существующие файлы не перезаписываются: восстановленный получает
    пометку в имени. Копия при этом не меняется. У зашифрованной версии нужен пароль."""
    key = key_for(snap, password)
    transformed = _codec(snap_meta(snap)) != ("none", False)
    man = load_manifest(snap, key) if transformed else {}
    stats = Stats(path=target)
    root = snap
    if subpath:
        if ".." in subpath.split("/") or subpath.startswith("/"):
            raise ValueError("Недопустимый путь")
        root = os.path.join(snap, subpath)
    if not os.path.exists(root):
        raise ValueError("В копии нет такого файла или папки")
    stamp = stamp or os.path.basename(snap.rstrip("/"))
    skip = (MANIFEST, MANIFEST_ENC, META)
    files = []
    total = 0

    def plain_size(path, st):
        rec = man.get(os.path.relpath(path, snap))
        return rec[0] if rec else st.st_size
    if os.path.isdir(root):
        for ap, rel, kind, st in walk(root, []):
            if kind in ("d", "l", "f") and not (rel in skip and root == snap):
                files.append((ap, rel, kind, st))
                if kind == "f":
                    total += plain_size(ap, st)
    else:
        st = os.lstat(root)
        files.append((root, os.path.basename(root), "f", st))
        total = plain_size(root, st)
    os.makedirs(target, exist_ok=True)
    done = 0
    for ap, rel, kind, st in files:
        if cancel and cancel():
            raise Cancelled()
        dst = os.path.join(target, rel)
        try:
            os.makedirs(os.path.dirname(dst) or target, exist_ok=True)
            if kind == "d":
                os.makedirs(dst, exist_ok=True)
                continue
            if os.path.lexists(dst):
                stem, ext = os.path.splitext(dst)
                dst = f"{stem} (из копии {stamp}){ext}"
            if kind == "l":
                os.symlink(os.readlink(ap), dst)
            else:
                if transformed:
                    try:
                        C.decode_to(ap, dst, key, cancel)
                    except C.BadFile as e:
                        try:
                            os.unlink(dst)
                        except OSError:
                            pass
                        raise OSError(0, str(e)) from e
                    _finish_file(dst, st)
                else:
                    _copy_file(ap, dst, st, cancel)
                n = plain_size(ap, st)
                stats.files += 1
                stats.new_bytes += n
                done += n
                if cb:
                    cb(done, total or 1, rel)
        except Cancelled:
            raise
        except OSError as e:
            stats.errors.append(f"{rel}: {e.strerror or e}")
    stats.total_bytes = total
    return stats


def snapshot_size(path: str, key: Optional[bytes] = None) -> int:
    """Размер версии «как отдельной копии» (по списку файлов; без ключа у зашифрованной - из сведений о версии)."""
    man = load_manifest(path, key)
    if man:
        return sum(r[0] for r in man.values())
    return int(snap_meta(path).get("bytes") or 0)


def tree(snap: str, rel: str = "", man: Optional[Dict[str, list]] = None) -> List[Tuple[str, bool, int]]:
    """Содержимое папки внутри версии: [(имя, это_папка, размер)]. Служебные файлы скрыты.
    Если дан список файлов (man), размеры берутся из него - это настоящие размеры, а не сжатые."""
    p = os.path.join(snap, rel) if rel else snap
    out = []
    try:
        for e in sorted(os.scandir(p), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower())):
            if rel == "" and e.name in (MANIFEST, MANIFEST_ENC, META):
                continue
            isdir = e.is_dir(follow_symlinks=False)
            rec = (man or {}).get(os.path.join(rel, e.name) if rel else e.name)
            out.append((e.name, isdir, 0 if isdir else (rec[0] if rec else e.stat(follow_symlinks=False).st_size)))
    except OSError:
        pass
    return out
