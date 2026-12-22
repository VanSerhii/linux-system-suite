# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Здоровье дисков и заполненность томов БЕЗ прав администратора.
SMART берётся из службы udisks2 (она опрашивает диски сама и отдаёт данные обычному пользователю по D-Bus; busctl есть в systemd).
Если данных нет - честно «нет данных», а не «всё хорошо». Диски не будятся: опрос идёт с флагом nowakeup."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from typing import Callable, Dict, List, Optional

UD = "org.freedesktop.UDisks2"
ROOT_PATH = "/org/freedesktop/UDisks2"
SKIP_FS = {"squashfs", "iso9660", "udf", "tmpfs", "devtmpfs", "overlay", "efivarfs", "proc", "sysfs", "cgroup2", "ramfs",
           "fuse.portal", "fuse.gvfsd-fuse", "fuse.snapfuse"}
SKIP_MOUNT = ("/snap", "/var/snap", "/var/lib/snapd", "/boot/efi", "/run", "/sys", "/proc", "/dev")
HOT = {"hdd": 55, "ssd": 70, "nvme": 75, "usb": 60}
STALE_SECONDS = 6 * 3600


def _run(argv: List[str], timeout: float = 15) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def managed_objects(run: Callable[[List[str]], str] = _run) -> Dict[str, Dict[str, Dict[str, object]]]:
    """{путь объекта: {интерфейс: {свойство: значение}}} из udisks2; пусто, если службы нет."""
    if run is _run and not shutil.which("busctl"):
        return {}
    text = run(["busctl", "--system", "--json=short", "call", UD, ROOT_PATH,
                "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"])
    try:
        data = json.loads(text)["data"]
        data = data[0] if isinstance(data, list) else data
    except (ValueError, KeyError, IndexError, TypeError):
        return {}
    out: Dict[str, Dict[str, Dict[str, object]]] = {}
    for path, ifaces in (data or {}).items():
        out[path] = {i: {k: (v.get("data") if isinstance(v, dict) else v) for k, v in props.items()}
                     for i, props in ifaces.items()}
    return out


def _s(x: object) -> str:
    if isinstance(x, list):                                 # массив байтов (имя устройства) с нулём на конце
        try:
            return bytes(x).split(b"\0")[0].decode("utf-8", "replace")
        except (TypeError, ValueError):
            return ""
    return str(x or "")


def _kelvin_to_c(k: object) -> Optional[float]:
    try:
        v = float(k)
    except (TypeError, ValueError):
        return None
    return round(v - 273.15, 1) if v > 200 else None


def assess(ata: Dict[str, object], nvme: Dict[str, object], kind: str) -> Dict[str, object]:
    """Состояние диска по данным SMART: health = ok / warn / bad / unknown, причины списком ключей."""
    res: Dict[str, object] = {"health": "unknown", "why": [], "temp": None, "hours": None, "updated": 0}
    if nvme:
        res["updated"] = int(nvme.get("SmartUpdated") or 0)
        res["temp"] = _kelvin_to_c(nvme.get("SmartTemperature"))
        if nvme.get("SmartPowerOnHours"):
            res["hours"] = int(nvme["SmartPowerOnHours"])
        if not res["updated"]:
            return res
        crit = [c for c in (nvme.get("SmartCriticalWarning") or []) if c]
        res["health"] = "bad" if crit else "ok"
        res["why"] = ["smart_critical"] if crit else []
    elif ata:
        res["updated"] = int(ata.get("SmartUpdated") or 0)
        res["temp"] = _kelvin_to_c(ata.get("SmartTemperature"))
        if ata.get("SmartPowerOnSeconds"):
            res["hours"] = int(ata["SmartPowerOnSeconds"]) // 3600
        if not ata.get("SmartSupported") or not ata.get("SmartEnabled") or not res["updated"]:
            return res
        why: List[str] = []
        level = "ok"
        if ata.get("SmartFailing") or int(ata.get("SmartNumAttributesFailing") or 0) > 0:
            level = "bad"
            why.append("smart_failing")
        elif int(ata.get("SmartNumAttributesFailedInThePast") or 0) > 0 or int(ata.get("SmartNumBadSectors") or 0) > 0:
            level = "warn"
            why.append("smart_past")
        res["health"], res["why"] = level, why
    else:
        return res
    t = res["temp"]
    if t is not None and t >= HOT.get(kind, 60):
        res["why"] = list(res["why"]) + ["hot"]
        if res["health"] == "ok":
            res["health"] = "warn"
    return res


def drives(objs: Dict[str, Dict[str, Dict[str, object]]]) -> List[Dict[str, object]]:
    """Физические диски: имя, тип, размер, состояние и список их устройств /dev/..., включая разделы."""
    devs: Dict[str, List[str]] = {}
    for path, ifs in objs.items():
        blk = ifs.get(UD + ".Block")
        if blk and blk.get("Drive") not in (None, "/"):
            d = _s(blk.get("Device"))
            if d:
                devs.setdefault(str(blk["Drive"]), []).append(d)
    out = []
    for path, ifs in objs.items():
        dr = ifs.get(UD + ".Drive")
        if not dr:
            continue
        if dr.get("Optical") or not devs.get(path):
            continue
        names = sorted(devs[path])
        nvme = ifs.get(UD + ".NVMe.Controller") or {}
        is_nvme = bool(nvme) or any(n.startswith("/dev/nvme") for n in names)
        rot = dr.get("RotationRate")
        kind = ("nvme" if is_nvme else "usb" if dr.get("ConnectionBus") == "usb" else
                "ssd" if rot == -1 else "hdd" if isinstance(rot, int) and rot >= 0 else "disk")
        a = assess(ifs.get(UD + ".Drive.Ata") or {}, nvme, kind)
        name = " ".join(x for x in (str(dr.get("Vendor") or "").strip(), str(dr.get("Model") or "").strip()) if x) or names[0]
        out.append({"path": path, "name": name, "kind": kind, "size": int(dr.get("Size") or 0),
                    "removable": bool(dr.get("Removable")), "devices": names, **a})
    out.sort(key=lambda d: (d["removable"], d["devices"][0]))
    return out


def labels(objs: Dict[str, Dict[str, Dict[str, object]]]) -> Dict[str, str]:
    """{/dev/xxx: метка тома}."""
    out = {}
    for ifs in objs.values():
        blk = ifs.get(UD + ".Block")
        if blk and blk.get("IdLabel"):
            out[_s(blk.get("Device"))] = str(blk["IdLabel"])
    return out


def volumes(mounts_text: str, usage: Callable[[str], object] = shutil.disk_usage) -> List[Dict[str, object]]:
    """Смонтированные тома с заполненностью: [{dev, mount, fs, total, used, free, pct}]. Служебные и снимки пропускаются."""
    out, seen = [], set()
    for ln in mounts_text.splitlines():
        p = ln.split()
        if len(p) < 3 or not p[0].startswith("/dev/") or p[0].startswith(("/dev/loop", "/dev/zram", "/dev/ram")):
            continue
        mp = p[1].replace("\\040", " ")
        if p[2] in SKIP_FS or (mp.startswith(SKIP_MOUNT) and mp != "/") or p[0] in seen:
            continue
        try:
            du = usage(mp)
        except OSError:
            continue
        total = int(getattr(du, "total", 0))
        if total <= 0:
            continue
        seen.add(p[0])
        used = int(getattr(du, "used", 0))
        out.append({"dev": p[0], "mount": mp, "fs": p[2], "total": total, "used": used,
                    "free": int(getattr(du, "free", total - used)), "pct": round(used * 100 / total)})
    out.sort(key=lambda v: (v["mount"] != "/", v["mount"]))
    return out


def group(drv: List[Dict[str, object]], vols: List[Dict[str, object]], lbl: Optional[Dict[str, str]] = None
          ) -> List[Dict[str, object]]:
    """Тома раскладываются по физическим дискам; тома без диска (шифрованные, сетевые, LVM) - в отдельную группу с name=''."""
    lbl = lbl or {}
    res = [dict(d, volumes=[]) for d in drv]
    other = {"name": "", "kind": "other", "health": "unknown", "why": [], "temp": None, "size": 0, "removable": False,
             "devices": [], "volumes": []}
    for v in vols:
        v = dict(v, label=lbl.get(v["dev"], ""))
        for d in res:
            if v["dev"] in d["devices"]:
                d["volumes"].append(v)
                break
        else:
            other["volumes"].append(v)
    if other["volumes"]:
        res.append(other)
    return res


def volume_level(pct: float) -> str:
    return "bad" if pct >= 95 else "warn" if pct >= 85 else "ok"


def overall(groups: List[Dict[str, object]]) -> str:
    """Худшее состояние: bad > warn > ok. «Нет данных» само по себе тревогой не считается."""
    worst = "ok"
    for g in groups:
        for lv in [g["health"]] + [volume_level(v["pct"]) for v in g["volumes"]]:
            if lv == "bad":
                return "bad"
            if lv == "warn":
                worst = "warn"
    return worst


# ---------- осторожный запрос свежих данных SMART (раз в несколько часов, диск не будим) ----------
def refresh_due(drv: List[Dict[str, object]], state: Dict[str, float], now: Optional[float] = None) -> List[Dict[str, object]]:
    """Диски, у которых данные SMART устарели (или их нет) и которые мы не опрашивали последние 6 часов."""
    now = now or time.time()
    return [d for d in drv if now - float(state.get(d["path"], 0)) > STALE_SECONDS
            and (not d["updated"] or now - float(d["updated"]) > STALE_SECONDS) and d["kind"] != "other"]


def refresh_cmd(path: str, nvme: bool) -> List[str]:
    iface = UD + (".NVMe.Controller" if nvme else ".Drive.Ata")
    return ["busctl", "--system", "--timeout=20", "call", UD, path, iface, "SmartUpdate", "a{sv}", "1", "nowakeup", "b", "true"]


def refresh(due: List[Dict[str, object]], state_file: str, popen: Callable = subprocess.Popen,
            now: Optional[float] = None) -> None:
    """Запускает SmartUpdate в фоне (не ждём ответа) и запоминает время попытки, чтобы не дёргать диск чаще раза в 6 часов."""
    if not due:
        return
    now = now or time.time()
    try:
        with open(state_file, encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        st = {}
    for d in due[:2]:
        try:
            popen(refresh_cmd(d["path"], d["kind"] == "nvme"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  start_new_session=True)
        except OSError:
            pass
        st[d["path"]] = now
    try:
        os.makedirs(os.path.dirname(state_file), exist_ok=True)
        with open(state_file, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
    except OSError:
        pass
