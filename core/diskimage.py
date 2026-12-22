# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Образы дисков и разделов: создание (с несжатием/сжатием), восстановление на выбранный диск, клонирование.

Всё тяжёлое делает один Python-скрипт PROGRAM (запускается от root). Правила безопасности записи:
  * цель записи - только блочное устройство (файл допускается лишь в тестах, allow_file);
  * на цели и её разделах ничего не подключено и нет подкачки (иначе RC=3; так же отсекается диск с системой);
  * цель не меньше данных; источник и цель - разные устройства;
  * образ сначала проверяется целиком (контрольная сумма) и только потом начинается запись;
  * после записи цель читается обратно и сверяется по контрольной сумме (иначе RC=7).
Строки вывода: PHASE <имя>, PROGRESS <0-100>, SPEED <МБ/с>, SHA <hex>, VERIFY_OK, RC=<код>.
Коды: 0 успех, 2 неверные параметры, 3 подключено/нельзя, 4 мало места, 5 ошибка чтения, 6 образ повреждён, 7 проверка записи не прошла.
"""
from __future__ import annotations

import json
import os
import re
import shlex
from typing import Dict, List, Optional, Tuple

MODES = ("backup", "restore", "clone")
_DEV = re.compile(r"^/dev/[A-Za-z0-9_./-]+$")
META_SUFFIX = ".imginfo.json"

PROGRAM = r'''
import gzip, hashlib, json, os, stat, subprocess, sys, time
mode = os.environ["MODE"]; src = os.environ["SRC"]; dst = os.environ.get("DST", "")
allow_file = os.environ.get("ALLOW_FILE") == "1"
as_block = os.environ.get("TEST_BLOCK") == "1"      # только для тестов: файл считать блочным устройством (проверки lsblk выполняются)
compress = os.environ.get("COMPRESS") == "1"
CH = 4 * 1024 * 1024
def out(s): print(s, flush=True)
def die(code, msg):
    out(msg); out("RC=%d" % code); sys.exit(code)
def is_block(p):
    try:
        return stat.S_ISBLK(os.stat(p).st_mode) or as_block
    except OSError:
        return False
def dev_size(p):
    fd = os.open(p, os.O_RDONLY)
    try:
        return os.lseek(fd, 0, os.SEEK_END)
    finally:
        os.close(fd)
def mounted(p):
    try:
        r = subprocess.run(["lsblk", "-nr", "-o", "MOUNTPOINTS", p], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return True                                  # не смогли проверить - считаем занятым
    return bool(r.stdout.strip())
def quiet(cmd):
    try:
        subprocess.run(cmd, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
def need_dev(p, what):
    if is_block(p):
        if mounted(p):
            die(3, "%s: на устройстве есть подключённые разделы или подкачка (в том числе диск с системой) - отключите их" % what)
    elif not allow_file:
        die(2, "%s: это не диск и не раздел" % what)
class Prog:
    def __init__(self, total, phase):
        self.total = max(1, total); self.done = 0; self.t = time.monotonic(); self.last = 0; self.lb = 0
        out("PHASE " + phase); out("PROGRESS 0")
    def add(self, n):
        self.done += n
        now = time.monotonic()
        if now - self.last >= 1.0:
            out("PROGRESS %d" % min(100, self.done * 100 // self.total))
            out("SPEED %.1f" % ((self.done - self.lb) / (now - self.last) / 1048576 if self.last else 0.0))
            self.last = now; self.lb = self.done
    def end(self):
        out("PROGRESS 100")
def read_chunks(f, total=None):
    left = total
    while True:
        n = CH if left is None else min(CH, left)
        if n <= 0:
            return
        try:
            b = f.read(n)
        except OSError as e:
            die(5, "ошибка чтения: %s (для сбойного диска сделайте «Спасательную копию»)" % e)
        if not b:
            return
        if left is not None:
            left -= len(b)
        yield b
def write_all(fd, off_chunks):
    for b in off_chunks:
        mv = memoryview(b)
        while mv:
            k = os.write(fd, mv); mv = mv[k:]
        yield len(b)
def verify_dev(path, size, want):
    h = hashlib.sha256(); pr = Prog(size, "verify")
    with open(path, "rb", buffering=0) as f:
        for b in read_chunks(f, size):
            h.update(b); pr.add(len(b))
    pr.end()
    if h.hexdigest() != want:
        die(7, "проверка после записи НЕ прошла: данные на диске не совпадают")
    out("VERIFY_OK")
def open_image(p):
    return gzip.open(p, "rb") if p.endswith(".gz") else open(p, "rb", buffering=0)
def image_meta(p):
    try:
        return json.load(open(p + ".imginfo.json", encoding="utf-8"))
    except (OSError, ValueError):
        return {}
def stream_copy(rd, fd, total, phase):
    h = hashlib.sha256(); pr = Prog(total, phase); n = 0
    for b in read_chunks(rd, total):
        h.update(b)
        mv = memoryview(b)
        while mv:
            k = os.write(fd, mv); mv = mv[k:]
        n += len(b); pr.add(len(b))
    pr.end()
    return h.hexdigest(), n

if mode == "backup":
    out_path = os.environ["OUT"]
    need_dev(src, "источник")
    size = dev_size(src)
    if os.path.exists(out_path):
        die(2, "файл образа уже существует - выберите другое имя (существующие файлы не перезаписываются)")
    d = os.path.dirname(out_path) or "."
    if not os.path.isdir(d):
        die(2, "папка для образа не найдена")
    sv = os.statvfs(d)
    if not compress and sv.f_bavail * sv.f_frsize < size:
        die(4, "в папке мало места: нужно %d МБ, есть %d МБ (включите сжатие или выберите другой диск)" % (size >> 20, sv.f_bavail * sv.f_frsize >> 20))
    if os.path.realpath(out_path).startswith(os.path.realpath(src) + "/"):
        die(2, "образ нельзя сохранять на сам копируемый диск")
    part = out_path + ".part"
    h = hashlib.sha256(); pr = Prog(size, "backup")
    try:
        with open(src, "rb", buffering=0) as f:
            raw = open(part, "wb", buffering=0)
            w = gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=1, mtime=0) if compress else raw
            for b in read_chunks(f, size):
                h.update(b); w.write(b); pr.add(len(b))
            if compress:
                w.close()
            raw.flush(); os.fsync(raw.fileno()); raw.close()
    except OSError as e:
        try: os.unlink(part)
        except OSError: pass
        die(4 if getattr(e, "errno", 0) == 28 else 5, "не удалось записать образ: %s" % e)
    except SystemExit:
        try: os.unlink(part)
        except OSError: pass
        raise
    os.rename(part, out_path)
    meta = {"size": size, "sha256": h.hexdigest(), "compressed": compress, "source": src,
            "model": os.environ.get("MODEL", ""), "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    with open(out_path + ".imginfo.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
    pr.end(); out("SHA " + h.hexdigest()); out("RC=0"); sys.exit(0)

if mode == "restore":
    if not os.path.isfile(src):
        die(2, "файл образа не найден")
    meta = image_meta(src)
    # 1) образ проверяется целиком ДО любой записи
    h = hashlib.sha256(); total = 0
    est = meta.get("size") or (os.path.getsize(src) if not src.endswith(".gz") else 0)
    pr = Prog(est or os.path.getsize(src), "check_image")
    try:
        with open_image(src) as f:
            for b in read_chunks(f):
                h.update(b); total += len(b)
                pr.add(len(b))
    except (OSError, EOFError) as e:
        die(6, "образ повреждён или не читается: %s" % e)
    pr.end()
    want = h.hexdigest()
    if meta.get("sha256") and meta["sha256"] != want:
        die(6, "образ повреждён: контрольная сумма не совпала - на диск ничего не записано")
    out("IMAGE_OK %d" % total)
    # 2) проверки цели
    if os.path.realpath(dst) == os.path.realpath(src):
        die(2, "цель совпадает с файлом образа")
    need_dev(dst, "цель")
    if dev_size(dst) < total:
        die(4, "цель меньше образа: нужно %d МБ, есть %d МБ" % (total >> 20, dev_size(dst) >> 20))
    # 3) запись и проверка
    fd = os.open(dst, os.O_WRONLY)
    try:
        with open_image(src) as f:
            got, n = stream_copy(f, fd, total, "write")
        os.fsync(fd)
    finally:
        os.close(fd)
    if got != want:
        die(7, "образ изменился во время записи")
    verify_dev(dst, total, want)
    quiet(["blockdev", "--rereadpt", dst]); quiet(["udevadm", "settle", "-t", "10"])
    out("RC=0"); sys.exit(0)

if mode == "clone":
    if os.path.realpath(dst) == os.path.realpath(src):
        die(2, "источник и цель - одно и то же устройство")
    need_dev(src, "источник"); need_dev(dst, "цель")
    size = dev_size(src)
    if dev_size(dst) < size:
        die(4, "цель меньше источника: нужно %d МБ, есть %d МБ" % (size >> 20, dev_size(dst) >> 20))
    fd = os.open(dst, os.O_WRONLY)
    try:
        with open(src, "rb", buffering=0) as f:
            got, n = stream_copy(f, fd, size, "clone")
        os.fsync(fd)
    finally:
        os.close(fd)
    verify_dev(dst, n, got)
    quiet(["blockdev", "--rereadpt", dst]); quiet(["udevadm", "settle", "-t", "10"])
    out("SHA " + got); out("RC=0"); sys.exit(0)
die(2, "неизвестный режим")
'''


def _q(s: str) -> str:
    return shlex.quote(s)


def _check_dev(dev: str, allow_file: bool) -> None:
    if ".." in dev.split("/") or "\n" in dev or not (_DEV.match(dev) or (allow_file and dev.startswith("/"))):
        raise ValueError("Недопустимое устройство")


def script(mode: str, src: str, dst: str = "", out: str = "", compress: bool = False, model: str = "",
           allow_file: bool = False, test_block: bool = False) -> str:
    """Готовый bash-скрипт (запуск от root). Проверяет все параметры до формирования команды."""
    if mode not in MODES:
        raise ValueError("Недопустимый режим")
    if mode == "restore":
        if not src.startswith("/") or "\n" in src or ".." in src.split("/"):
            raise ValueError("Недопустимый файл образа")
        _check_dev(dst, allow_file)
    else:
        _check_dev(src, allow_file)
        if mode == "clone":
            _check_dev(dst, allow_file)
    if mode == "backup":
        if not out.startswith("/") or "\n" in out or ".." in out.split("/") or not out:
            raise ValueError("Недопустимый путь образа")
    if test_block and not allow_file:
        raise ValueError("Недопустимый тестовый режим")
    env = (f"MODE={mode} SRC={_q(src)}" + (f" DST={_q(dst)}" if dst else "") + (f" OUT={_q(out)}" if out else "")
           + (" COMPRESS=1" if compress else "") + (f" MODEL={_q(model)}" if model else "")
           + (" ALLOW_FILE=1" if allow_file else "") + (" TEST_BLOCK=1" if test_block else ""))
    return ("export LC_ALL=C; command -v python3 >/dev/null || { echo 'Нужен python3'; echo RC=1; exit 1; }; "
            f"export {env}; python3 -I - <<'DISKIMAGE_PY'\n" + PROGRAM + "\nDISKIMAGE_PY\n")


# ---------- разбор вывода ----------
def parse_line(line: str) -> Tuple[str, str]:
    """('progress','37') / ('phase','write') / ('speed','55.2') / ('rc','0') / ('sha',hex) / ('ok','') / ('text', строка)."""
    s = line.strip()
    for key, pre in (("progress", "PROGRESS "), ("phase", "PHASE "), ("speed", "SPEED "), ("sha", "SHA "),
                     ("image_ok", "IMAGE_OK ")):
        if s.startswith(pre):
            return key, s[len(pre):]
    if s.startswith("RC="):
        return "rc", s[3:]
    if s == "VERIFY_OK":
        return "ok", ""
    return "text", s


def result_key(rc: Optional[int]) -> str:
    return {0: "ok", 2: "params", 3: "busy", 4: "space", 5: "read", 6: "image", 7: "verify"}.get(rc, "fail")


def default_name(model: str, size: int, date: str, compress: bool) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", model.strip()).strip("_") or "disk"
    return f"{base}_{size >> 30}GB_{date}.img" + (".gz" if compress else "")


def read_meta(path: str) -> Dict:
    try:
        with open(path + META_SUFFIX, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def plan_restore(img_size: int, dst_size: int, dst_mounted: bool, dst_is_image_disk: bool = False) -> Optional[str]:
    """Предварительная проверка в окне (скрипт повторяет её сам): ключ причины отказа или None."""
    if dst_mounted:
        return "busy"
    if dst_is_image_disk:
        return "same"
    if img_size and dst_size < img_size:
        return "small"
    return None


def list_images(folder: str) -> List[str]:
    out = []
    try:
        for n in sorted(os.listdir(folder)):
            if n.endswith((".img", ".img.gz", ".iso")):
                out.append(os.path.join(folder, n))
    except OSError:
        pass
    return out
