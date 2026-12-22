# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Анализатор дисков без GTK: список смонтированных дисков, размеры папок, хлебные крошки, проверка удаления."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .fsinfo import APFS_FS, MAC_FS, is_readonly_fs

REAL_FS = {"fuse.apfs-fuse", "fuse.apfs", "fuse.hfsfuse", "fuse.fsapfsmount", "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "jfs", "reiserfs", "ntfs", "ntfs3", "fuseblk", "vfat",
           "exfat", "hfsplus", "apfs", "zfs"}
HIDE_TARGETS = ("/boot", "/boot/efi", "/snap", "/var/snap", "/var/lib/snapd", "/var/lib/docker")
FORBIDDEN = ("/proc", "/sys", "/dev", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/var", "/opt",
             "/root", "/snap", "/srv", "/run/user", "/run/systemd", "/run/snapd")


@dataclass
class Mount:
    source: str
    target: str
    fstype: str
    options: str = ""


@dataclass
class Disk:
    source: str
    target: str
    fstype: str
    label: str
    total: int
    used: int
    free: int
    system: bool       # корень системы "/"
    model: str = ""    # модель физического диска, например "Samsung SSD 870"
    media: str = ""    # SSD / HDD / USB / ""
    dev: str = ""      # короткое имя раздела, например "sda2"
    disk_size: int = 0
    readonly: bool = False  # подключён только для чтения
    parent: str = ""   # физический диск, например /dev/sda

    @property
    def macos(self) -> bool:
        return self.fstype in MAC_FS

    @property
    def percent(self) -> float:
        return 100.0 * self.used / self.total if self.total else 0.0


@dataclass
class Entry:
    name: str
    path: str
    is_dir: bool
    size: int = 0
    link: bool = False


def _unescape(s: str) -> str:
    return s.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def parse_mounts(text: str) -> List[Mount]:
    out = []
    for ln in text.splitlines():
        p = ln.split()
        if len(p) >= 3:
            target = _unescape(p[1])
            fs = p[2]
            if fs.startswith("fuse") and "/apfs-" in target + "/" and not fs.endswith("apfs-fuse"):
                fs = "fuse.apfs-fuse"            # apfs-fuse не всегда сообщает свой тип: узнаём по нашей папке подключения
            out.append(Mount(_unescape(p[0]), target, fs, p[3] if len(p) > 3 else ""))
    return out


def parse_labels(text: str) -> Dict[str, str]:
    """Вывод `lsblk -rno PATH,LABEL` -> {путь устройства: метка}."""
    out = {}
    for ln in text.splitlines():
        p = ln.rstrip("\n").split(" ", 1)
        if len(p) == 2 and p[1].strip():
            out[p[0]] = p[1].replace("\\x20", " ").strip()
    return out


_NOISE = re.compile(r"^[0-9A-Fa-f]{8,}([-0-9A-Fa-f]*)$")


def is_noise_label(s: str) -> bool:
    """Серийный номер тома вроде 42E8AFE2E8AFD309 человеку ничего не говорит."""
    return bool(_NOISE.match(s.strip())) if s else True


def parse_lsblk(text: str) -> Dict[str, dict]:
    """Вывод `lsblk -Jlb -o NAME,PATH,PKNAME,TYPE,MODEL,VENDOR,SIZE,TRAN,ROTA,LABEL` ->
    {путь раздела: {label, model, media, dev, disk_size}}, модель берётся у родительского диска."""
    try:
        rows = json.loads(text).get("blockdevices", [])
    except (ValueError, AttributeError):
        return {}
    by_name = {r.get("name"): r for r in rows}
    out = {}
    for r in rows:
        path = r.get("path")
        if not path:
            continue
        par = by_name.get(r.get("pkname")) or r
        model = " ".join(x for x in ((par.get("vendor") or "").strip(), (par.get("model") or "").strip()) if x)
        tran = (par.get("tran") or "").lower()
        rota = par.get("rota")
        media = "USB" if tran == "usb" else ("HDD" if rota in (True, 1, "1") else ("SSD" if rota in (False, 0, "0") else ""))
        try:
            dsz = int(par.get("size") or 0)
        except (TypeError, ValueError):
            dsz = 0
        pk = r.get("pkname")
        out[path] = {"label": (r.get("label") or "").strip(), "model": model, "media": media,
                     "dev": r.get("name") or os.path.basename(path), "disk_size": dsz,
                     "parent": ("/dev/" + pk) if pk else path}
    return out


LSBLK_UNMOUNTED = "NAME,PATH,PKNAME,TYPE,MODEL,VENDOR,SIZE,TRAN,ROTA,LABEL,FSTYPE,MOUNTPOINTS"
BROWSABLE_FS = {"ntfs", "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "jfs", "reiserfs", "vfat", "exfat", "hfsplus", "apfs"}


@dataclass
class Unmounted:
    path: str
    dev: str
    fstype: str
    label: str
    size: int
    model: str = ""
    media: str = ""
    disk_size: int = 0
    parent: str = ""

    @property
    def macos(self) -> bool:
        return self.fstype in ("apfs", "hfsplus")


def parse_unmounted(text: str, min_size: int = 256 * 1024 * 1024) -> List[Unmounted]:
    """Разделы с файловой системой, которые сейчас не подключены (их содержимое тоже хочется посмотреть)."""
    try:
        rows = json.loads(text).get("blockdevices", [])
    except (ValueError, AttributeError):
        return []
    info = parse_lsblk(text)
    out = []
    for r in rows:
        if r.get("type") != "part" or (r.get("fstype") or "") not in BROWSABLE_FS:
            continue
        if any(m for m in (r.get("mountpoints") or [r.get("mountpoint")]) if m):
            continue
        try:
            size = int(r.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size < min_size:
            continue                      # EFI и служебные разделы не показываем
        path = r.get("path") or ""
        i = info.get(path, {})
        out.append(Unmounted(path, r.get("name") or os.path.basename(path), r["fstype"], i.get("label", ""), size,
                             i.get("model", ""), i.get("media", ""), i.get("disk_size", 0), i.get("parent", "")))
    out.sort(key=lambda u: u.path)
    return out


@dataclass
class PartItem:
    dev: str
    path: str
    fstype: str
    label: str
    size: int
    target: str = ""            # куда подключён ("" - не подключён)
    readonly: bool = False
    system: bool = False
    macos: bool = False
    percent: float = 0.0
    disk: Optional["Disk"] = None
    unm: Optional["Unmounted"] = None

    @property
    def mounted(self) -> bool:
        return bool(self.target)


@dataclass
class DiskGroup:
    path: str
    title: str
    media: str
    disk_size: int
    items: List[PartItem]

    @property
    def system(self) -> bool:
        return any(i.system for i in self.items)


def group_by_disk(disks: List["Disk"], unmounted: List["Unmounted"], show_loop: bool = False) -> List[DiskGroup]:
    """Карточки физических дисков: в каждом - его разделы (подключённые и нет). Loop-устройства (snap, тестовые) скрыты."""
    groups: Dict[str, DiskGroup] = {}

    def grp(parent, model, media, size):
        parent = parent or "other"
        if parent.startswith("/dev/loop") and not show_loop:
            return None
        g = groups.get(parent)
        if g is None:
            g = groups[parent] = DiskGroup(parent, model or os.path.basename(parent), media, size, [])
        elif not g.title or g.title == os.path.basename(parent):
            g.title = model or g.title
        return g

    for d in disks:
        g = grp(d.parent, d.model, d.media, d.disk_size)
        if g is not None:
            g.items.append(PartItem(d.dev, d.source, d.fstype, d.label, d.total, d.target, d.readonly, d.system,
                                    d.macos, d.percent, d, None))
    for u in unmounted:
        g = grp(u.parent, u.model, u.media, u.disk_size)
        if g is not None and not any(i.path == u.path for i in g.items):
            g.items.append(PartItem(u.dev, u.path, u.fstype, u.label, u.size, "", False, False, u.macos, 0.0, None, u))
    out = list(groups.values())
    for g in out:
        g.items.sort(key=lambda i: i.path)
    out.sort(key=lambda g: (not g.system, g.path))
    return out


def list_disks(mounts_text: str, labels: Optional[Dict[str, str]] = None,
               usage: Callable = shutil.disk_usage, info: Optional[Dict[str, dict]] = None) -> List[Disk]:
    labels = dict(labels or {})
    info = info or {}
    for path, d in info.items():
        if d.get("label") and path not in labels:
            labels[path] = d["label"]
    best: Dict[str, Mount] = {}
    for m in parse_mounts(mounts_text):
        if m.fstype not in REAL_FS or not (m.source.startswith("/dev/") or m.fstype in MAC_FS):
            continue
        if any(m.target == h or m.target.startswith(h + "/") for h in HIDE_TARGETS):
            continue
        key = m.source if m.source.startswith("/dev/") else f"{m.source}@{m.target}"
        cur = best.get(key)
        if cur is None or len(m.target) < len(cur.target):
            best[key] = m
    res = []
    for src, m in best.items():
        try:
            u = usage(m.target)
        except OSError:
            continue
        if m.fstype.endswith("apfs-fuse") and os.path.isdir(os.path.join(m.target, "root")):
            m = Mount(m.source, os.path.join(m.target, "root"), m.fstype, m.options)   # apfs-fuse: файлы тома лежат в папке root
        if u.total <= 0 and m.fstype not in MAC_FS:
            continue                     # у «виртуальных» дисков macOS размер FUSE может быть неизвестен - их оставляем
        dev_key = src
        base = next((x for x in m.target.split("/") if x.startswith("apfs-")), "")
        if not src.startswith("/dev/") and base:
            dev_key = "/dev/" + base[5:]                 # APFS, открытый через fsapfsmount: берём сведения о разделе
        i = info.get(dev_key, {})
        lab = labels.get(dev_key, "")
        res.append(Disk(src, m.target, m.fstype, "" if is_noise_label(lab) else lab, u.total, u.used, u.free,
                        m.target == "/", i.get("model", ""), i.get("media", ""),
                        i.get("dev") or os.path.basename(dev_key), i.get("disk_size", 0),
                        "ro" in m.options.split(",") or m.fstype in APFS_FS, i.get("parent", "")))
    res.sort(key=lambda d: (not d.system, d.target))
    return res


def crumbs(path: str, base: str) -> List[tuple]:
    """[(имя, полный путь)] от корня диска `base` до `path`."""
    base = os.path.normpath(base)
    path = os.path.normpath(path)
    if path != base and not path.startswith(base.rstrip("/") + "/"):
        return [(base, base)]
    out = [(base, base)]
    rel = os.path.relpath(path, base)
    cur = base
    if rel != ".":
        for part in rel.split(os.sep):
            cur = os.path.join(cur, part)
            out.append((part, cur))
    return out


def parent_within(path: str, base: str) -> Optional[str]:
    path, base = os.path.normpath(path), os.path.normpath(base)
    if path == base:
        return None
    par = os.path.dirname(path)
    return par if par == base or par.startswith(base.rstrip("/") + "/") else None


def _walk_size(path: str, dev: int, stop: Optional[Callable[[], bool]]) -> int:
    total = 0
    stack = [path]
    while stack:
        if stop and stop():
            break
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                    if e.is_dir(follow_symlinks=False):
                        if st.st_dev == dev:
                            stack.append(e.path)
                        continue
                    total += (st.st_blocks * 512 if hasattr(st, "st_blocks") else 0) or st.st_size    # у FUSE (APFS) блоков может не быть
                except OSError:
                    continue
    return total


def tree_size(path: str, stop: Optional[Callable[[], bool]] = None, use_du: bool = True) -> int:
    """Занятое место папкой (как `du`), не выходя за пределы её диска и не следуя по ссылкам."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not os.path.isdir(path) or os.path.islink(path):
        return getattr(st, "st_blocks", 0) * 512 or st.st_size
    if use_du and shutil.which("du"):
        try:
            cmd = ["du", "-sx", "-B1"] + (["--apparent-size"] if "/apfs-" in path else []) + ["--", path]   # APFS через FUSE не сообщает занятые блоки
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            for ln in reversed(r.stdout.splitlines()):
                tok = ln.split("\t", 1)[0]
                if tok.isdigit():
                    return int(tok)
        except (OSError, subprocess.SubprocessError):
            pass
    return _walk_size(path, st.st_dev, stop) + getattr(st, "st_blocks", 0) * 512


def list_entries(path: str) -> List[Entry]:
    """Содержимое папки без размеров (их считают отдельно, по одному)."""
    out = []
    try:
        it = os.scandir(path)
    except OSError:
        return out
    with it:
        for e in it:
            try:
                link = e.is_symlink()
                out.append(Entry(e.name, e.path, (not link) and e.is_dir(follow_symlinks=False), 0, link))
            except OSError:
                continue
    return out


def delete_refusal(path: str, home: Optional[str] = None) -> Optional[str]:
    """None, если объект можно отправить в Корзину; иначе причина (ключ)."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    if os.path.islink(path):
        return "link"
    if not os.path.lexists(path):
        return "missing"
    real = os.path.realpath(path)
    if real == "/" or any(real == f or real.startswith(f + "/") for f in FORBIDDEN):
        return "system"
    if os.path.dirname(real) == "/":                 # любая вещь на верхнем уровне диска «/» (swap.img, lost+found...)
        return "system"
    if real == home or home.startswith(real + "/"):
        return "home"
    if os.path.ismount(real):
        return "mount"
    if is_readonly_fs(real):
        return "rofs"
    if not os.access(os.path.dirname(real), os.W_OK):
        return "readonly"
    return None


def load_disks() -> List[Disk]:
    """Смонтированные диски с названиями и моделями (читает /proc/self/mounts и lsblk)."""
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as fh:
            mounts = fh.read()
    except OSError:
        mounts = ""
    info: Dict[str, dict] = {}
    try:
        r = subprocess.run(["lsblk", "-Jlb", "-o", "NAME,PATH,PKNAME,TYPE,MODEL,VENDOR,SIZE,TRAN,ROTA,LABEL"],
                           capture_output=True, text=True, timeout=10)
        info = parse_lsblk(r.stdout)
    except (OSError, subprocess.SubprocessError):
        pass
    return list_disks(mounts, None, info=info)


def locate(path: str, disks: List[Disk], home: Optional[str] = None) -> dict:
    """Где лежит путь по-человечески: {'kind': home|disk|other, 'disk': Disk|None, 'rest': путь внутри}."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    p = os.path.normpath(path)
    if p == home or p.startswith(home + "/"):
        return {"kind": "home", "disk": None, "rest": os.path.relpath(p, home) if p != home else ""}
    best = None
    for d in disks:
        t = d.target.rstrip("/") or "/"
        if t == "/":
            continue
        if (p == t or p.startswith(t + "/")) and (best is None or len(t) > len(best.target)):
            best = d
    if best is not None:
        return {"kind": "disk", "disk": best, "rest": os.path.relpath(p, best.target) if p != best.target else ""}
    return {"kind": "other", "disk": None, "rest": p}
