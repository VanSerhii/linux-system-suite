import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import sysinfo as S  # noqa: E402


def w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


def fake(tmp_path):
    r = str(tmp_path)
    w(r, "etc/os-release", 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 26.04 LTS"\n')
    d = "sys/class/dmi/id/"
    w(r, d + "sys_vendor", "HP\n")
    w(r, d + "product_name", "HP Laptop 15-dw2xxx\n")
    w(r, d + "product_version", "Type1ProductConfigId\n")
    w(r, d + "bios_version", "F.40\n")
    w(r, d + "bios_date", "04/12/2023\n")
    cpu = ""
    for i in range(8):
        cpu += f"processor\t: {i}\nmodel name\t: Intel(R) Core(TM)  i5-1035G1 CPU @ 1.00GHz\nphysical id\t: 0\ncore id\t: {i % 4}\n\n"
    w(r, "proc/cpuinfo", cpu)
    w(r, "sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", "3600000\n")
    w(r, "proc/meminfo", "MemTotal:       24000000 kB\nSwapTotal:       2097148 kB\n")
    w(r, "sys/class/hwmon/hwmon3/name", "coretemp\n")
    w(r, "sys/class/hwmon/hwmon3/temp1_input", "48000\n")
    w(r, "sys/class/hwmon/hwmon3/temp1_label", "Package id 0\n")
    w(r, "sys/class/hwmon/hwmon3/temp2_input", "52000\n")
    w(r, "sys/class/hwmon/hwmon1/name", "nvme\n")
    w(r, "sys/class/hwmon/hwmon1/temp1_input", "30000\n")
    b = "sys/class/power_supply/BAT0/"
    w(r, b + "capacity", "87\n")
    w(r, b + "status", "Charging\n")
    w(r, b + "energy_full", "36000000\n")
    w(r, b + "energy_full_design", "41000000\n")
    w(r, b + "cycle_count", "210\n")
    w(r, "sys/firmware/efi/.keep", "")
    return r


LSPCI = ('00:02.0 "VGA compatible controller" "Intel Corporation" "UHD Graphics G1 (Ice Lake)" -r07 "HP" "8593"\n'
         '01:00.0 "3D controller" "NVIDIA Corporation" "GP108M [GeForce MX130]" -ra1 "HP" "8593"\n'
         '00:1f.3 "Audio device" "Intel Corporation" "Smart Sound" -r30 "HP" "8593"\n')


def test_collect_from_fake_system(tmp_path):
    r = fake(tmp_path)
    info = S.collect(r, run=lambda a: LSPCI if a[0] == "lspci" else "GNOME Shell 50.1\n",
                     env={"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "XDG_SESSION_TYPE": "wayland"}, host="laptop")
    assert info["os"] == "Ubuntu 26.04 LTS" and info["host"] == "laptop"
    assert info["model"] == "HP HP Laptop 15-dw2xxx".replace("HP HP", "HP") or info["model"] == "HP Laptop 15-dw2xxx"
    assert info["bios"] == "F.40 (04/12/2023)" and info["uefi"] is True
    assert info["cpu"] == "Intel(R) Core(TM) i5-1035G1 CPU @ 1.00GHz"
    assert (info["cores"], info["threads"], info["mhz_max"]) == (4, 8, 3600)
    assert info["ram"] == 24000000 * 1024 and info["swap"] == 2097148 * 1024
    assert info["gpu"] == ["Intel UHD Graphics G1 (Ice Lake)", "NVIDIA GP108M [GeForce MX130]"]
    assert info["temp"] == 48.0                                      # пакетный датчик важнее остальных, чужой hwmon игнорируется
    assert info["battery"] == [{"pct": 87, "status": "Charging", "health": 88, "cycles": 210}]
    assert info["desktop"] == "ubuntu:GNOME" and info["gnome_shell"] == "50.1"


def test_junk_values_and_empty_system(tmp_path):
    r = str(tmp_path)
    w(r, "sys/class/dmi/id/sys_vendor", "To Be Filled By O.E.M.\n")
    w(r, "sys/class/dmi/id/product_name", "System Product Name\n")
    assert S.machine_model(r) == ""
    info = S.collect(r, run=lambda a: "", env={}, host="x")
    assert info["os"] == "" and info["cpu"] == "" and info["battery"] == [] and info["temp"] is None
    assert info["gpu"] == [] and info["uefi"] is False and info["cores"] == 0


def test_gpu_fallback_from_sys(tmp_path):
    r = str(tmp_path)
    w(r, "sys/class/drm/card0/device/vendor", "0x1002\n")
    w(r, "sys/class/drm/card0/device/device", "0x73bf\n")
    assert S.gpus_from_sys(r) == ["AMD (0x73bf)"]


def test_plural_forms_are_exact():
    f = S.plural_form
    assert [f(n, "slavic") for n in (1, 2, 4, 5, 11, 12, 16, 21, 22, 24, 25)] == [1, 2, 2, 5, 5, 5, 5, 1, 2, 2, 5]
    assert [f(n, "polish") for n in (1, 2, 5, 12, 22)] == [1, 2, 5, 5, 2]
    assert f(1, "en") == 1 and f(2, "en") == 5 and f(0, "fr") == 1 and f(0, "en") == 5 and f(1, "none") == 5


def test_rows_for_card(tmp_path):
    r = fake(tmp_path)
    info = S.collect(r, run=lambda a: LSPCI if a[0] == "lspci" else "GNOME Shell 50.1\n",
                     env={"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "XDG_SESSION_TYPE": "wayland"}, host="laptop")
    tr = lambda k, **kw: k + "|" + ",".join(f"{a}={b}" for a, b in kw.items())  # noqa: E731
    rows = dict(S.rows(info, tr, lambda n: f"{n // 2**30}G"))
    assert rows["cores"] == "si_cores_v|c=4,t=8,cw=sx_cw_5|,tw=sx_tw_5|si_ghz|f=3.6"
    assert rows["ram"].startswith("si_ram_v|ram=22G")
    assert rows["boot"].startswith("si_uefi") and rows["desktop"] == "ubuntu:GNOME, wayland, Shell 50.1"
    assert rows["battery"] == "87%, si_st_charging|si_bat_wear|h=88si_bat_cyc|n=210"
    assert rows["gpu"].count("\n") == 1
    assert S.rows({}, tr, str) == []                                  # пустая система - пустая карточка


def test_extra_fields_secure_boot_packages_timezone(tmp_path):
    root = str(tmp_path)
    w(root, "sys/firmware/efi/efivars/SecureBoot-8be4df61", "\x06\x00\x00\x00\x01")
    w(root, "var/lib/dpkg/status", "Package: a\nStatus: install ok installed\n\nPackage: b\nStatus: deinstall ok config-files\n\nPackage: c\nStatus: install ok installed\n")
    w(root, "etc/timezone", "Europe/Warsaw\n")
    assert S.secure_boot(root) is True and S.packages(root) == 2 and S.timezone(root) == "Europe/Warsaw"
    assert S.secure_boot(str(tmp_path / "none")) is None and S.packages(str(tmp_path / "none")) == 0
    tr = lambda k, **a: k  # noqa: E731
    r = dict(S.rows({"os": "x", "uefi": True, "secure": False, "pkgs": 5, "tz": "UTC", "ip": "10.0.0.2"}, tr, str))
    assert r["boot"] == "si_uefi  ·  si_sb_off" and r["pkgs"] == "5" and r["ip"] == "10.0.0.2"


def test_gpu_drivers_ip_and_networks(tmp_path):
    text = ("01:00.0 VGA compatible controller: NVIDIA Corporation GP106 [GeForce GTX 1060 6GB] (rev a1)\n"
            "\tSubsystem: X\n\tKernel driver in use: nvidia\n\tKernel modules: nouveau\n"
            "00:1f.3 Audio device: Intel\n\tKernel driver in use: snd_hda_intel\n")
    assert S.gpu_drivers(text) == [("NVIDIA Corporation GP106 [GeForce GTX 1060 6GB] (rev a1)", "nvidia")]
    assert S.ip_addresses("1: lo    inet 127.0.0.1/8 scope host lo\n2: enp3s0    inet 192.168.1.105/24 brd x\n") == {"lo": "127.0.0.1", "enp3s0": "192.168.1.105"}
    root = str(tmp_path)
    w(root, "sys/class/net/enp3s0/operstate", "up\n")
    w(root, "sys/class/net/enp3s0/address", "aa:bb\n")
    w(root, "sys/class/net/enp3s0/speed", "1000\n")
    os.makedirs(os.path.join(root, "sys/class/net/enp3s0/device"))
    os.makedirs(os.path.join(root, "sys/class/net/wlan0/wireless"))
    w(root, "sys/class/net/lo/operstate", "up\n")
    w(root, "sys/class/net/docker0/operstate", "up\n")
    nets = S.networks(root, {"enp3s0": "192.168.1.5"})
    assert [n["name"] for n in nets] == ["enp3s0", "wlan0"] and nets[0]["kind"] == "eth" and nets[0]["speed"] == 1000 and nets[1]["kind"] == "wifi"


def test_sections_report_is_complete_and_skips_empty():
    info = {"os": "Ubuntu 26.04", "kernel": "7.0", "arch": "x86_64", "host": "pc", "model": "Gigabyte", "bios": "F14", "uefi": True,
            "secure": False, "cpu": "Intel i5", "cores": 4, "threads": 4, "mhz_max": 3500, "ram": 8 * 2**30, "swap": 2**30,
            "gpu": ["NVIDIA GP106 [GeForce GTX 1060 6GB]"], "gpu_drv": [("NVIDIA Corporation GP106 [GeForce GTX 1060 6GB] (rev a1)", "nvidia")],
            "cpu_x": {"cache": "6144 KB", "virt": True}, "meminfo": {"MemTotal": 8 * 2**30, "MemAvailable": 4 * 2**30, "Cached": 2**30},
            "nets": [{"name": "enp3s0", "kind": "eth", "up": True, "mac": "aa:bb", "speed": 1000, "ip": "10.0.0.2"}],
            "battery": [], "temp": 41.0, "uptime": 7500, "user": "serhii", "pkgs": 10, "desktop": "ubuntu:GNOME", "session": "wayland"}
    tr = lambda k, **a: k + (str(sorted(a.items())) if a else "")  # noqa: E731
    drives = [{"name": "Samsung SSD", "kind": "ssd", "size": 10**12, "health": "ok", "temp": 30.0, "hours": 5612, "devices": ["/dev/sda"]}]
    secs = S.sections(info, tr, str, drives, ["1920x1080"], lambda h: "H:" + h)
    ids = [s["id"] for s in secs]
    assert ids == ["pc", "cpu", "mem", "gpu", "disks", "net", "sys"]                  # батареи нет - раздела нет
    flat = {a: b for s in secs for a, b in s["rows"]}
    assert "nvidia" in flat["si_gpu"] and "H:ok" in flat["Samsung SSD"] and "10.0.0.2" in flat["sx_net_eth (enp3s0)"]
    assert flat["sx_screen"] == "1920x1080" and flat["sx_virt"] == "sx_virt_on" and "sx_dur_h" in flat["sx_uptime"]
    text = S.report_text(secs)
    assert text.startswith("## sx_t_pc") and "Intel i5" in text
