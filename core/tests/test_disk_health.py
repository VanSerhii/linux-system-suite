import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import disk_health as H  # noqa: E402

UD = "org.freedesktop.UDisks2"


def v(t, d):
    return {"type": t, "data": d}


def dev(name):
    return v("ay", list(name.encode()) + [0])


def fixture(ata_extra=None, nvme_updated=1_700_000_000):
    ata = {"SmartSupported": v("b", True), "SmartEnabled": v("b", True), "SmartUpdated": v("t", 1_700_000_000),
           "SmartFailing": v("b", False), "SmartTemperature": v("d", 309.15), "SmartPowerOnSeconds": v("t", 3600 * 5000),
           "SmartNumAttributesFailing": v("i", 0), "SmartNumAttributesFailedInThePast": v("i", 0), "SmartNumBadSectors": v("x", 0)}
    ata.update(ata_extra or {})
    data = {
        "/org/freedesktop/UDisks2/drives/Samsung_SSD": {
            UD + ".Drive": {"Vendor": v("s", "Samsung"), "Model": v("s", "SSD 870 EVO 1TB"), "Size": v("t", 10**12),
                            "RotationRate": v("i", -1), "ConnectionBus": v("s", "ata"), "Removable": v("b", False), "Optical": v("b", False)},
            UD + ".Drive.Ata": ata},
        "/org/freedesktop/UDisks2/drives/NVME": {
            UD + ".Drive": {"Vendor": v("s", ""), "Model": v("s", "KINGSTON NVMe"), "Size": v("t", 5 * 10**11),
                            "RotationRate": v("i", -1), "Removable": v("b", False)},
            UD + ".NVMe.Controller": {"SmartUpdated": v("t", nvme_updated), "SmartCriticalWarning": v("as", []),
                                     "SmartTemperature": v("q", 318), "SmartPowerOnHours": v("t", 100)}},
        "/org/freedesktop/UDisks2/drives/USB": {
            UD + ".Drive": {"Vendor": v("s", "SanDisk"), "Model": v("s", "Cruzer"), "Size": v("t", 16 * 10**9),
                            "ConnectionBus": v("s", "usb"), "Removable": v("b", True), "RotationRate": v("i", 0)}},
        "/org/freedesktop/UDisks2/drives/CD": {UD + ".Drive": {"Optical": v("b", True), "Model": v("s", "DVD")}},
        "/org/freedesktop/UDisks2/block_devices/sda7": {UD + ".Block": {
            "Device": dev("/dev/sda7"), "Drive": v("o", "/org/freedesktop/UDisks2/drives/Samsung_SSD"), "IdLabel": v("s", "Ubuntu")}},
        "/org/freedesktop/UDisks2/block_devices/nvme0n1p1": {UD + ".Block": {
            "Device": dev("/dev/nvme0n1p1"), "Drive": v("o", "/org/freedesktop/UDisks2/drives/NVME")}},
        "/org/freedesktop/UDisks2/block_devices/sdb1": {UD + ".Block": {
            "Device": dev("/dev/sdb1"), "Drive": v("o", "/org/freedesktop/UDisks2/drives/USB"), "IdLabel": v("s", "FLASH")}},
        "/org/freedesktop/UDisks2/block_devices/sr0": {UD + ".Block": {
            "Device": dev("/dev/sr0"), "Drive": v("o", "/org/freedesktop/UDisks2/drives/CD")}},
    }
    return json.dumps({"type": "a{oa{sa{sv}}}", "data": [{p: {i: {k: x for k, x in pr.items()} for i, pr in ifs.items()}
                                                        for p, ifs in data.items()}]})


def objs(**kw):
    return H.managed_objects(lambda a: fixture(**kw))


MOUNTS = """/dev/sda7 / ext4 rw 0 0
/dev/nvme0n1p1 /data ext4 rw 0 0
/dev/sdb1 /media/u/FLASH vfat rw 0 0
/dev/loop3 /snap/core/1 squashfs ro 0 0
/dev/sda1 /boot/efi vfat rw 0 0
tmpfs /run tmpfs rw 0 0
/dev/mapper/vg-root /mnt/crypt ext4 rw 0 0
"""


def usage(mp):
    if mp == "/mnt/crypt":
        return types.SimpleNamespace(total=100, used=97, free=3)
    return types.SimpleNamespace(total=1000, used=380, free=620)


def test_drives_kind_health_and_devices():
    ds = {d["name"]: d for d in H.drives(objs())}
    ssd = ds["Samsung SSD 870 EVO 1TB"]
    assert ssd["kind"] == "ssd" and ssd["health"] == "ok" and ssd["temp"] == 36.0 and ssd["hours"] == 5000
    assert ssd["devices"] == ["/dev/sda7"]
    nv = ds["KINGSTON NVMe"]
    assert nv["kind"] == "nvme" and nv["health"] == "ok" and abs(nv["temp"] - 44.85) < 0.1
    assert ds["SanDisk Cruzer"]["kind"] == "usb" and ds["SanDisk Cruzer"]["health"] == "unknown" and ds["SanDisk Cruzer"]["removable"]
    assert "DVD" not in ds                                       # оптические приводы не показываем
    assert [d["name"] for d in H.drives(objs())][-1] == "SanDisk Cruzer"     # съёмные - в конце


def test_health_levels():
    def one(**extra):
        return next(d for d in H.drives(objs(ata_extra=extra)) if d["kind"] == "ssd")
    assert one(SmartFailing=v("b", True))["health"] == "bad"
    assert one(SmartNumAttributesFailing=v("i", 2))["health"] == "bad"
    assert one(SmartNumBadSectors=v("x", 8))["health"] == "warn"
    assert one(SmartNumAttributesFailedInThePast=v("i", 1))["health"] == "warn"
    hot = one(SmartTemperature=v("d", 345.0))
    assert hot["health"] == "warn" and "hot" in hot["why"]
    assert one(SmartUpdated=v("t", 0))["health"] == "unknown"        # данных ещё нет - не «всё хорошо»
    assert one(SmartEnabled=v("b", False))["health"] == "unknown"
    nv = next(d for d in H.drives(objs(nvme_updated=0)) if d["kind"] == "nvme")
    assert nv["health"] == "unknown"


def test_volumes_and_grouping():
    vols = H.volumes(MOUNTS, usage)
    assert [x["mount"] for x in vols] == ["/", "/data", "/media/u/FLASH", "/mnt/crypt"]       # snap, EFI, tmpfs отброшены
    assert vols[0]["pct"] == 38 and vols[0]["free"] == 620
    g = H.group(H.drives(objs()), vols, H.labels(objs()))
    names = [x["name"] for x in g]
    assert names == ["KINGSTON NVMe", "Samsung SSD 870 EVO 1TB", "SanDisk Cruzer", ""]
    assert g[1]["volumes"][0]["label"] == "Ubuntu" and g[2]["volumes"][0]["label"] == "FLASH"
    assert [x["mount"] for x in g[3]["volumes"]] == ["/mnt/crypt"]                            # том без физического диска
    assert H.overall(g) == "bad"                                                               # 97 % занято
    assert H.overall([x for x in g if x["name"] != ""]) == "ok"
    assert H.volume_level(86) == "warn" and H.volume_level(50) == "ok"


def test_bad_or_missing_udisks():
    assert H.managed_objects(lambda a: "") == {} and H.managed_objects(lambda a: "not json") == {}
    assert H.drives({}) == []


def test_refresh_only_when_stale_and_without_waking(tmp_path):
    drv = H.drives(objs())
    now = 1_700_000_000 + 10 * 3600
    due = H.refresh_due(drv, {}, now)
    assert {d["kind"] for d in due} == {"ssd", "nvme", "usb"}            # у всех данные старше 6 часов или их нет
    calls = []
    sf = str(tmp_path / "state.json")
    H.refresh(due, sf, lambda argv, **kw: calls.append(argv), now)
    assert len(calls) == 2 and all("nowakeup" in c and "SmartUpdate" in c for c in calls)   # не больше двух за раз
    assert any(".NVMe.Controller" in " ".join(c) for c in calls) or any(".Drive.Ata" in " ".join(c) for c in calls)
    st = json.load(open(sf))
    assert H.refresh_due(drv, st, now + 60) == [d for d in due[2:]]       # опрошенные пока не трогаем
    H.refresh([], sf, lambda *a, **k: calls.append("x"), now)
    assert "x" not in calls
