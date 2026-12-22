# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сведения о компьютере для карточки «О системе» и виджета: только чтение /proc, /sys и нескольких команд.
Все пути берутся от root, команды передаются снаружи - поэтому всё проверяется в тестах без настоящего железа."""
from __future__ import annotations

import glob
import os
import re
import shutil
import socket
import subprocess
from typing import Callable, Dict, List, Optional

JUNK = {"", "to be filled by o.e.m.", "system product name", "system manufacturer", "default string", "not specified",
        "none", "n/a", "unknown", "o.e.m.", "type1productconfigid", "not applicable"}
CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz", "cpu-thermal")
VENDORS = {"0x8086": "Intel", "0x10de": "NVIDIA", "0x1002": "AMD", "0x1022": "AMD", "0x1414": "Microsoft",
           "0x15ad": "VMware", "0x1af4": "Red Hat (virtio)", "0x80ee": "VirtualBox"}


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _clean(s: str) -> str:
    s = " ".join(s.split())
    return "" if s.lower() in JUNK else s


def _run(argv: List[str], timeout: float = 5) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def os_name(root: str = "/") -> str:
    text = _read(os.path.join(root, "etc/os-release")) or _read(os.path.join(root, "usr/lib/os-release"))
    for line in text.splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return ""


def machine_model(root: str = "/") -> str:
    d = os.path.join(root, "sys/class/dmi/id")
    vendor, name, ver = (_clean(_read(os.path.join(d, f))) for f in ("sys_vendor", "product_name", "product_version"))
    parts = [vendor] if vendor and vendor.lower() not in name.lower() else []
    parts.append(name)
    if ver and ver.lower() not in name.lower():
        parts.append(ver)
    return " ".join(p for p in parts if p)


def bios(root: str = "/") -> str:
    d = os.path.join(root, "sys/class/dmi/id")
    ver, date = _clean(_read(os.path.join(d, "bios_version"))), _clean(_read(os.path.join(d, "bios_date")))
    return f"{ver} ({date})" if ver and date else ver or date


def cpu_info(root: str = "/") -> Dict[str, object]:
    """Модель, число физических ядер и потоков, максимальная частота (МГц)."""
    text = _read(os.path.join(root, "proc/cpuinfo"))
    model, threads, cores = "", 0, set()
    phys = core = None
    for line in text.splitlines() + [""]:
        if ":" not in line:
            if line == "" and phys is not None and core is not None:
                cores.add((phys, core))
            if line == "":
                phys = core = None
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        if k == "model name" and not model:
            model = re.sub(r"\s+", " ", v)
        elif k == "processor":
            threads += 1
        elif k == "physical id":
            phys = v
        elif k == "core id":
            core = v
        elif k == "Hardware" and not model:                     # ARM
            model = v
    mhz = 0
    raw = _read(os.path.join(root, "sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq"))
    if raw.isdigit():
        mhz = int(raw) // 1000
    return {"model": model, "threads": threads, "cores": len(cores) or threads, "mhz_max": mhz}


def memory(root: str = "/") -> Dict[str, int]:
    info = {}
    for line in _read(os.path.join(root, "proc/meminfo")).splitlines():
        m = re.match(r"(\w+):\s+(\d+)", line)
        if m:
            info[m.group(1)] = int(m.group(2)) * 1024
    return {"ram": info.get("MemTotal", 0), "swap": info.get("SwapTotal", 0)}


def gpus(lspci_text: str) -> List[str]:
    """Видеокарты из вывода `lspci -mm`."""
    out = []
    for line in lspci_text.splitlines():
        parts = re.findall(r'"([^"]*)"|(\S+)', line)
        f = [a or b for a, b in parts]
        if len(f) >= 4 and re.search(r"VGA|3D controller|Display controller", f[1]):
            name = f"{f[2]} {f[3]}".replace("Corporation", "").replace("[AMD/ATI]", "AMD")
            out.append(" ".join(name.split()))
    return out


def gpus_from_sys(root: str = "/") -> List[str]:
    out = []
    for d in sorted(glob.glob(os.path.join(root, "sys/class/drm/card[0-9]/device"))):
        v = VENDORS.get(_read(os.path.join(d, "vendor")).lower())
        if v:
            out.append(f"{v} ({_read(os.path.join(d, 'device')) or '?'})")
    return out


def cpu_temp(root: str = "/") -> Optional[float]:
    """Температура процессора, °C: по датчикам hwmon (coretemp, k10temp...)."""
    best = None
    for h in sorted(glob.glob(os.path.join(root, "sys/class/hwmon/hwmon*"))):
        name = _read(os.path.join(h, "name"))
        if name not in CPU_SENSORS:
            continue
        vals = []
        for f in sorted(glob.glob(os.path.join(h, "temp*_input"))):
            raw = _read(f)
            label = _read(f.replace("_input", "_label"))
            if raw.lstrip("-").isdigit() and 0 < int(raw) < 150000:
                vals.append((0 if ("Package" in label or "Tctl" in label or "Tdie" in label) else 1, int(raw) / 1000))
        if vals:
            vals.sort()
            cand = (CPU_SENSORS.index(name), vals[0][1])
            if best is None or cand < best:
                best = cand
    return None if best is None else round(best[1], 1)


def batteries(root: str = "/") -> List[Dict[str, object]]:
    out = []
    for d in sorted(glob.glob(os.path.join(root, "sys/class/power_supply/BAT*"))):
        cap = _read(os.path.join(d, "capacity"))
        if not cap.isdigit():
            continue
        full = _read(os.path.join(d, "energy_full")) or _read(os.path.join(d, "charge_full"))
        design = _read(os.path.join(d, "energy_full_design")) or _read(os.path.join(d, "charge_full_design"))
        wear = None
        if full.isdigit() and design.isdigit() and int(design) > 0:
            wear = min(100, round(int(full) * 100 / int(design)))
        cyc = _read(os.path.join(d, "cycle_count"))
        out.append({"pct": int(cap), "status": _read(os.path.join(d, "status")), "health": wear,
                    "cycles": int(cyc) if cyc.isdigit() and int(cyc) > 0 else None})
    return out


def _num(path: str) -> Optional[float]:
    t = _read(path)
    try:
        return float(t)
    except ValueError:
        return None


def ac_online(root: str = "/") -> Optional[bool]:
    """Подключён ли блок питания (None - не видно)."""
    for d in sorted(glob.glob(os.path.join(root, "sys/class/power_supply/*"))):
        if _read(os.path.join(d, "type")) == "Mains":
            v = _read(os.path.join(d, "online"))
            if v in ("0", "1"):
                return v == "1"
    return None


def battery_details(root: str = "/") -> List[Dict[str, object]]:
    """Всё, что батарея сообщает системе: напряжение, мощность и ток заряда, ёмкости, температура, модель, лимит заряда.
    Значения, которых нет, не включаются. Напряжение отдельных ячеек Linux не показывает - только общее."""
    out: List[Dict[str, object]] = []
    for d in sorted(glob.glob(os.path.join(root, "sys/class/power_supply/BAT*"))):
        if not _read(os.path.join(d, "capacity")).isdigit():
            continue

        def g(name: str) -> Optional[float]:
            return _num(os.path.join(d, name))
        b: Dict[str, object] = {"status": _read(os.path.join(d, "status")), "level": _read(os.path.join(d, "capacity_level"))}
        v, vmin, vmax = g("voltage_now"), g("voltage_min_design"), g("voltage_max_design")
        if v:
            b["volt"] = round(v / 1e6, 2)
        if vmin:
            b["volt_min"] = round(vmin / 1e6, 2)
        if vmax:
            b["volt_max"] = round(vmax / 1e6, 2)
        cur = g("current_now")
        if cur:
            b["amp"] = round(abs(cur) / 1e6, 2)
        pw = g("power_now")
        if pw:
            b["watt"] = round(abs(pw) / 1e6, 1)
        elif cur and v:
            b["watt"] = round(abs(cur) * v / 1e12, 1)
        for key, names in (("now", ("energy_now", "charge_now")), ("full", ("energy_full", "charge_full")),
                           ("design", ("energy_full_design", "charge_full_design"))):
            for nm in names:
                x = g(nm)
                if x:
                    b[key] = round(x / 1e6, 2)
                    b["cap_unit"] = "wh" if nm.startswith("energy") else "ah"
                    break
        t = g("temp")
        if t:
            b["temp"] = round(t / 10, 1)
        lim = g("charge_control_end_threshold")
        if lim and 0 < lim < 100:
            b["limit"] = int(lim)
        for key, nm in (("tech", "technology"), ("maker", "manufacturer"), ("model", "model_name")):
            x = _read(os.path.join(d, nm))
            if x and x.lower() != "unknown":
                b[key] = x
        # оценка времени: до полной зарядки (без учёта замедления в конце) или до разрядки
        if b.get("watt") and b.get("cap_unit") == "wh" and b.get("now") and b.get("full"):
            if b["status"] == "Charging":
                b["eta"] = int((float(b["full"]) - float(b["now"])) / float(b["watt"]) * 3600)
            elif b["status"] == "Discharging":
                b["eta"] = int(float(b["now"]) / float(b["watt"]) * 3600)
        out.append(b)
    return out


def secure_boot(root: str = "/") -> Optional[bool]:
    """Secure Boot включён? None - узнать нельзя (старый режим загрузки или нет доступа)."""
    d = os.path.join(root, "sys/firmware/efi/efivars")
    try:
        for n in os.listdir(d):
            if n.startswith("SecureBoot-"):
                with open(os.path.join(d, n), "rb") as fh:
                    data = fh.read()
                return bool(data) and data[-1] == 1
    except OSError:
        pass
    return None


def packages(root: str = "/") -> int:
    """Сколько пакетов установлено (по базе dpkg; быстро и без запуска программ)."""
    n = 0
    try:
        with open(os.path.join(root, "var/lib/dpkg/status"), encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                if ln.startswith("Status:") and ln.rstrip().endswith(" installed"):
                    n += 1
    except OSError:
        pass
    return n


def timezone(root: str = "/") -> str:
    try:
        with open(os.path.join(root, "etc/timezone"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def local_ip() -> str:
    """Адрес в локальной сети (ничего не отправляет: UDP-«соединение» только выбирает маршрут)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
            so.settimeout(0.2)
            so.connect(("10.255.255.255", 1))
            ip = so.getsockname()[0]
        return "" if ip.startswith("127.") or ip == "0.0.0.0" else ip
    except OSError:
        return ""


def collect(root: str = "/", run: Callable[[List[str]], str] = _run, env: Optional[Dict[str, str]] = None,
            host: Optional[str] = None) -> Dict[str, object]:
    """Всё о системе одним словарём (пустые значения - '' / 0 / None / [])."""
    env = os.environ if env is None else env
    uname = os.uname()
    ci = cpu_info(root)
    mem = memory(root)
    gl = gpus(run(["lspci", "-mm"])) if shutil.which("lspci") or root != "/" else []
    shell = ""
    if shutil.which("gnome-shell") or root != "/":
        m = re.search(r"GNOME Shell\s+(\S+)", run(["gnome-shell", "--version"]))
        shell = m.group(1) if m else ""
    return {
        "os": os_name(root), "kernel": uname.release, "arch": uname.machine,
        "host": host if host is not None else socket.gethostname(),
        "model": machine_model(root), "bios": bios(root),
        "uefi": os.path.exists(os.path.join(root, "sys/firmware/efi")),
        "cpu": ci["model"], "cores": ci["cores"], "threads": ci["threads"], "mhz_max": ci["mhz_max"],
        "ram": mem["ram"], "swap": mem["swap"],
        "gpu": gl or gpus_from_sys(root),
        "desktop": env.get("XDG_CURRENT_DESKTOP", ""), "session": env.get("XDG_SESSION_TYPE", ""),
        "gnome_shell": shell,
        "battery": batteries(root), "battery_x": battery_details(root), "ac": ac_online(root), "temp": cpu_temp(root),
        "secure": secure_boot(root), "pkgs": packages(root), "tz": timezone(root),
        "ip": local_ip() if root == "/" else "",
        **extras(root, run, env),
    }


def cpu_extra(root: str = "/") -> Dict[str, object]:
    """Кэш процессора и поддержка виртуализации."""
    text = _read(os.path.join(root, "proc/cpuinfo"))
    cache = ""
    flags = ""
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        if k == "cache size" and not cache:
            cache = v
        elif k == "flags" and not flags:
            flags = v
    fl = set(flags.split())
    return {"cache": cache, "virt": bool(fl & {"vmx", "svm"}) if flags else None}


def gpu_drivers(lspci_k: str) -> List[tuple]:
    """[(видеокарта, драйвер)] из вывода `lspci -k`."""
    out: List[tuple] = []
    cur = ""
    for ln in lspci_k.splitlines():
        if re.match(r"^\S+\s+(VGA compatible controller|3D controller|Display controller)", ln):
            cur = re.sub(r"^\S+\s+[^:]+:\s*", "", ln).strip()
            out.append((cur, ""))
        elif cur and "Kernel driver in use:" in ln:
            out[-1] = (cur, ln.split(":", 1)[1].strip())
            cur = ""
        elif ln and not ln[0].isspace():
            cur = ""
    return out


def ip_addresses(ip_text: str) -> Dict[str, str]:
    """{интерфейс: IPv4} из `ip -o -4 addr show`."""
    out: Dict[str, str] = {}
    for ln in ip_text.splitlines():
        m = re.match(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)", ln)
        if m:
            out.setdefault(m.group(1), m.group(2))
    return out


def networks(root: str = "/", ips: Optional[Dict[str, str]] = None) -> List[Dict[str, object]]:
    """Сетевые адаптеры (без loopback и виртуальных docker/veth)."""
    base = os.path.join(root, "sys/class/net")
    out = []
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for n in names:
        if n == "lo" or n.startswith(("veth", "docker", "br-", "virbr", "vnet", "tun", "tap")):
            continue
        d = os.path.join(base, n)
        speed = _read(os.path.join(d, "speed")).strip()
        out.append({"name": n, "kind": "wifi" if os.path.isdir(os.path.join(d, "wireless")) else
                    "eth" if os.path.isdir(os.path.join(d, "device")) else "other",
                    "up": _read(os.path.join(d, "operstate")).strip() == "up", "mac": _read(os.path.join(d, "address")).strip(),
                    "speed": int(speed) if speed.lstrip("-").isdigit() and int(speed) > 0 else 0, "ip": (ips or {}).get(n, "")})
    return out


def _count_dirs(path: str) -> int:
    try:
        return sum(1 for n in os.listdir(path) if os.path.isdir(os.path.join(path, n)))
    except OSError:
        return 0


def extras(root: str, run: Callable[[List[str]], str], env: Dict[str, str]) -> Dict[str, object]:
    ips = ip_addresses(run(["ip", "-o", "-4", "addr", "show"])) if shutil.which("ip") or root != "/" else {}
    mi = {}
    for ln in _read(os.path.join(root, "proc/meminfo")).splitlines():
        m = re.match(r"^(\w+):\s+(\d+)", ln)
        if m:
            mi[m.group(1)] = int(m.group(2)) * 1024
    up = _read(os.path.join(root, "proc/uptime")).split()
    snap = max(0, _count_dirs(os.path.join(root, "snap")) - 1) if os.path.isdir(os.path.join(root, "snap")) else 0
    drv = gpu_drivers(run(["lspci", "-k"])) if shutil.which("lspci") or root != "/" else []
    return {"cpu_x": cpu_extra(root), "gpu_drv": drv, "nets": networks(root, ips), "meminfo": mi,
            "uptime": int(float(up[0])) if up else 0, "flatpak": _count_dirs(os.path.join(root, "var/lib/flatpak/app")),
            "snap": snap, "lang": env.get("LANG", ""), "user": env.get("USER", "")}


BAT_STATES = {"Charging": "charging", "Discharging": "discharging", "Full": "full", "Not charging": "idle"}


def rows(info: Dict[str, object], tr: Callable[..., str], human: Callable[[int], str]) -> List[tuple]:
    """[(ключ, текст)] для карточки «О системе»; пустое не показываем. Слова берутся из переводов (tr)."""
    out: List[tuple] = []

    def add(k: str, v: str) -> None:
        if v:
            out.append((k, v))
    add("os", str(info.get("os") or ""))
    add("host", str(info.get("host") or ""))
    add("model", str(info.get("model") or ""))
    add("bios", str(info.get("bios") or ""))
    if info.get("os") or info.get("cpu"):
        boot = tr("si_uefi") if info.get("uefi") else tr("si_legacy")
        if info.get("secure") is not None:
            boot += "  ·  " + (tr("si_sb_on") if info["secure"] else tr("si_sb_off"))
        add("boot", boot)
    add("cpu", str(info.get("cpu") or ""))
    if info.get("threads"):
        ghz = f"{int(info.get('mhz_max') or 0) / 1000:.1f}" if info.get("mhz_max") else ""
        add("cores", cores_text(info.get("cores") or info["threads"], info["threads"], tr)
            + (tr("si_ghz", f=ghz) if ghz else ""))
    if info.get("ram"):
        add("ram", tr("si_ram_v", ram=human(int(info["ram"])), swap=human(int(info.get("swap") or 0))))
    add("gpu", "\n".join(info.get("gpu") or []))
    desk = ", ".join(str(x) for x in (info.get("desktop"), info.get("session")) if x)
    if info.get("gnome_shell"):
        desk += (", " if desk else "") + "Shell " + str(info["gnome_shell"])
    add("desktop", desk)
    if info.get("kernel"):
        add("kernel", f"{info['kernel']} ({info.get('arch', '')})")
    if info.get("pkgs"):
        add("pkgs", str(info["pkgs"]))
    add("tz", str(info.get("tz") or ""))
    add("ip", str(info.get("ip") or ""))
    for b in info.get("battery") or []:
        st = BAT_STATES.get(str(b.get("status")))
        txt = f"{b['pct']}%" + (", " + tr("si_st_" + st) if st else "")
        if b.get("health") is not None:
            txt += tr("si_bat_wear", h=b["health"])
        if b.get("cycles"):
            txt += tr("si_bat_cyc", n=b["cycles"])
        add("battery", txt)
    return out


ICONS = {"pc": ("computer-symbolic", "preferences-desktop-symbolic"),
         "cpu": ("cpu-symbolic", "processor-symbolic", "application-x-executable-symbolic"),
         "mem": ("memory-symbolic", "media-flash-symbolic", "drive-harddisk-symbolic"),
         "gpu": ("video-display-symbolic", "display-symbolic"),
         "disks": ("drive-harddisk-symbolic",),
         "net": ("network-wired-symbolic", "network-workgroup-symbolic"),
         "sys": ("emblem-system-symbolic", "applications-system-symbolic"),
         "power": ("battery-symbolic", "battery-full-symbolic")}
KIND_NAMES = {"nvme": "NVMe", "ssd": "SSD", "hdd": "HDD", "usb": "USB", "disk": ""}


def _fmt_dur(secs: int, tr: Callable[..., str]) -> str:
    d, rem = divmod(int(secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return tr("sx_dur_d", d=d, h=h) if d else (tr("sx_dur_h", h=h, m=m) if h else tr("sx_dur_m", m=m))


def _gkey(name: str) -> str:
    """Ключ для сопоставления названий видеокарты из разных команд: текст в последних квадратных скобках."""
    m = re.findall(r"\[([^\]]+)\]", name)
    return (m[-1] if m else name).strip().lower()


def plural_form(n: int, rule: str) -> int:
    """Какая форма слова нужна для числа: 1 (одно), 2 (несколько) или 5 (много); rule - slavic / polish / fr / en / none."""
    n = abs(int(n))
    if rule == "slavic":
        if n % 10 == 1 and n % 100 != 11:
            return 1
        return 2 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 5
    if rule == "polish":
        if n == 1:
            return 1
        return 2 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 5
    if rule == "none":
        return 5
    return 1 if (n in (0, 1) if rule == "fr" else n == 1) else 5


def cores_text(c: int, t: int, tr: Callable[..., str]) -> str:
    """«2 ядра, 4 потока» / «16 ядер, 18 потоков» - с правильными формами слов."""
    rule = tr("sx_plural")
    return tr("si_cores_v", c=c, t=t, cw=tr(f"sx_cw_{plural_form(c, rule)}"), tw=tr(f"sx_tw_{plural_form(t, rule)}"))


def battery_rows(info: Dict[str, object], tr: Callable[..., str]) -> List[tuple]:
    """Подробные строки карточки «Питание»: по каждой батарее - заряд, состояние, ёмкость, напряжение, мощность, время, ячейки."""
    bats, extra = info.get("battery") or [], info.get("battery_x") or []
    out: List[tuple] = []
    for i, b in enumerate(bats):
        x = extra[i] if i < len(extra) else {}
        suf = f" {i + 1}" if len(bats) > 1 else ""

        def add(key: str, val: str, first: bool = False) -> None:
            if val:
                out.append((tr(key) + (suf if first or len(bats) > 1 else ""), val))
        st = BAT_STATES.get(str(b.get("status")))
        txt = f"{b['pct']}%" + (", " + tr("si_st_" + st) if st else "")
        if x.get("level") in ("Low", "Critical"):
            txt += ", " + tr("sx_lvl_" + str(x["level"]).lower())
        if b.get("health") is not None and int(b["health"]) < 100:
            txt += tr("sx_bv_abs", p=round(int(b["pct"]) * int(b["health"]) / 100))
        add("si_battery", txt, True)
        if x.get("maker") or x.get("model") or x.get("tech"):
            add("sx_b_model", " · ".join(str(x[k]) for k in ("tech", "maker", "model") if x.get(k)))
        if b.get("health") is not None:
            add("sx_b_health", tr("sx_bv_health", h=b["health"], w=100 - int(b["health"])))
        unit = "sx_u_wh" if x.get("cap_unit") == "wh" else "sx_u_ah"

        def q(v: float) -> str:
            return tr(unit, v=f"{v:g}")
        if x.get("now") and x.get("full"):
            t = tr("sx_bv_cap", now=q(float(x["now"])), full=q(float(x["full"])))
            if x.get("design"):
                t += tr("sx_bv_design", d=q(float(x["design"])))
            add("sx_b_cap", t)
        if x.get("volt"):
            t = tr("sx_u_v", v=f"{x['volt']:.2f}")
            lo, hi = x.get("volt_min"), x.get("volt_max")
            if lo and hi and hi != lo:
                t += tr("sx_bv_vrange", lo=f"{lo:.1f}", hi=f"{hi:.1f}")
            elif lo:
                t += tr("sx_bv_vnom", lo=f"{lo:.1f}")
            add("sx_b_volt", t)
        if x.get("watt") and st in ("charging", "discharging"):
            t = tr("sx_bv_chg" if st == "charging" else "sx_bv_dis", w=tr("sx_u_w", v=f"{x['watt']:g}"))
            if x.get("amp"):
                t += tr("sx_bv_amp", a=tr("sx_u_a", v=f"{x['amp']:.2f}"))
            add("sx_b_flow", t)
        elif st in ("idle", "full"):
            add("sx_b_flow", tr("sx_bv_idle"))
        if x.get("eta"):
            add("sx_b_time", tr("sx_bv_full" if st == "charging" else "sx_bv_empty", t=_fmt_dur(int(x["eta"]), tr)))
        if x.get("temp"):
            add("sx_b_temp", f"{x['temp']:g}°C")
        if b.get("cycles"):
            add("sx_b_cycles", str(b["cycles"]))
        if x.get("limit"):
            add("sx_b_limit", tr("sx_bv_limit", p=x["limit"]))
        if x.get("volt") and (x.get("volt_min") or x.get("volt_max")):
            ref = float(x.get("volt_min") or x.get("volt_max"))
            n = max(1, round(ref / 3.7))
            add("sx_b_cells", tr("sx_bv_cells", n=n, v=f"{float(x['volt']) / n:.2f}") + "\n" + tr("sx_bv_cells_note"))
    ac = info.get("ac")
    if ac is not None and bats:
        out.append((tr("sx_b_ac"), tr("sx_bv_ac_on" if ac else "sx_bv_ac_off")))
    return out


def sections(info: Dict[str, object], tr: Callable[..., str], human: Callable[[int], str], drives: Optional[list] = None,
             displays: Optional[List[str]] = None, health_text: Optional[Callable[[str], str]] = None) -> List[Dict[str, object]]:
    """Подробный отчёт для вкладки «О системе»: список разделов {id, icon, title, rows:[(подпись, значение)]}. Пустое не показываем."""
    basic = dict(rows(info, tr, human))
    out: List[Dict[str, object]] = []

    def sec(sid: str, rws: List[tuple]) -> None:
        rws = [(a, b) for a, b in rws if b]
        if rws:
            out.append({"id": sid, "icon": ICONS[sid], "title": tr("sx_t_" + sid), "rows": rws})

    sec("pc", [(tr("si_model"), basic.get("model", "")), (tr("si_host"), basic.get("host", "")),
               (tr("si_bios"), basic.get("bios", "")), (tr("si_boot"), basic.get("boot", ""))])
    cx = info.get("cpu_x") or {}
    virt = cx.get("virt")
    temp = info.get("temp")
    sec("cpu", [(tr("si_cpu"), str(info.get("cpu") or "")), (tr("si_cores"), basic.get("cores", "")),
                (tr("sx_arch"), str(info.get("arch") or "")), (tr("sx_cache"), str(cx.get("cache") or "")),
                (tr("sx_virt"), "" if virt is None else tr("sx_virt_on" if virt else "sx_virt_off")),
                (tr("sx_temp"), f"{temp:.0f} °C" if isinstance(temp, (int, float)) else "")])
    mi = info.get("meminfo") or {}
    mrows = [(tr("si_ram"), human(int(info["ram"])) if info.get("ram") else "")]
    if mi.get("MemTotal"):
        used = mi["MemTotal"] - mi.get("MemAvailable", 0)
        mrows += [(tr("sx_mem_used"), human(used)), (tr("sx_mem_free"), human(mi.get("MemAvailable", 0))),
                  (tr("sx_mem_cache"), human(mi.get("Cached", 0) + mi.get("Buffers", 0)))]
    if info.get("swap"):
        mrows.append((tr("sx_swap"), human(int(info["swap"]))))
    sec("mem", mrows)
    grows = []
    drv = dict(info.get("gpu_drv") or [])
    for g in info.get("gpu") or []:
        d = next((v for k, v in drv.items() if _gkey(k) and _gkey(k) == _gkey(g)), "")
        if not d and len(drv) == 1 and len(info.get("gpu") or []) == 1:
            d = next(iter(drv.values()))
        grows.append((tr("si_gpu"), g + (f"  ·  {tr('sx_driver')}: {d}" if d else "")))
    for n, dsp in enumerate(displays or []):
        grows.append((tr("sx_screen") + (f" {n + 1}" if len(displays or []) > 1 else ""), dsp))
    sec("gpu", grows)
    drows = []
    for d in drives or []:
        bits = [human(int(d["size"])) if d.get("size") else "", KIND_NAMES.get(str(d.get("kind")), "")]
        if health_text and d.get("health"):
            bits.append(health_text(str(d["health"])))
        if d.get("temp") is not None:
            bits.append(f"{d['temp']:.0f} °C")
        if d.get("hours"):
            bits.append(tr("sx_hours", h=d["hours"]))
        drows.append((str(d.get("name") or d["devices"][0]), "  ·  ".join(x for x in bits if x)))
    sec("disks", drows)
    nrows = []
    for n in info.get("nets") or []:
        kind = tr("sx_net_" + str(n["kind"]))
        bits = [tr("sx_link_up") if n["up"] else tr("sx_link_down")]
        if n.get("ip"):
            bits.append(str(n["ip"]))
        if n.get("speed"):
            bits.append(f"{n['speed']} Mbit/s")
        if n.get("mac"):
            bits.append(str(n["mac"]))
        nrows.append((f"{kind} ({n['name']})", "  ·  ".join(bits)))
    sec("net", nrows)
    srows = [(tr("si_os"), basic.get("os", "")), (tr("si_kernel"), basic.get("kernel", "")), (tr("si_desktop"), basic.get("desktop", "")),
             (tr("sx_user"), str(info.get("user") or "")), (tr("sx_lang"), str(info.get("lang") or "")), (tr("si_tz"), basic.get("tz", "")),
             (tr("sx_uptime"), _fmt_dur(int(info["uptime"]), tr) if info.get("uptime") else ""), (tr("si_pkgs"), basic.get("pkgs", ""))]
    if info.get("flatpak"):
        srows.append(("Flatpak", str(info["flatpak"])))
    if info.get("snap"):
        srows.append(("Snap", str(info["snap"])))
    sec("sys", srows)
    sec("power", battery_rows(info, tr))
    return out


def report_text(secs: List[Dict[str, object]]) -> str:
    """Те же сведения простым текстом (для кнопки «скопировать»)."""
    lines: List[str] = []
    for s in secs:
        lines.append(f"## {s['title']}")
        lines += [f"{a}: {b}" for a, b in s["rows"]]
        lines.append("")
    return "\n".join(lines).strip() + "\n"
