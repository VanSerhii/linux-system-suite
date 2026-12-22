import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import imgfind as F  # noqa: E402


def test_find_images(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "disk.IMG").write_bytes(b"x" * 2_000_000)
    (tmp_path / "small.img").write_bytes(b"x" * 100)                       # слишком маленький
    (tmp_path / "notes.txt").write_bytes(b"x" * 2_000_000)
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "h.img").write_bytes(b"x" * 2_000_000)         # скрытая папка пропускается
    deep = tmp_path
    for i in range(8):
        deep = deep / f"d{i}"
    deep.mkdir(parents=True)
    (deep / "deep.img").write_bytes(b"x" * 2_000_000)                      # глубже предела
    os.symlink(tmp_path / "a" / "disk.IMG", tmp_path / "link.img")         # ссылка не считается
    r = F.find_images([str(tmp_path), str(tmp_path)])                      # повтор корня не дублирует
    assert [os.path.basename(x.path) for x in r] == ["disk.IMG"]
    assert F.find_images([str(tmp_path / "нет")]) == []
    assert len(F.find_images([str(tmp_path)], limit=0)) <= 1


def test_default_roots():
    txt = "/dev/sda1 /media/u/A ext4 rw 0 0\n/dev/sdb1 /home ext4 rw 0 0\n/dev/loop1 /mnt/x ext4 rw 0 0\ntmpfs /tmp tmpfs rw 0 0\n"
    assert F.default_roots(txt, "/home/u") == ["/home/u", "/media/u/A"]


def test_classify(tmp_path):
    plain = tmp_path / "loop0-copy.img"
    plain.write_bytes(b"\0" * 40000)
    assert F.classify(str(plain)) == "copy"
    assert F.classify(str(tmp_path / "ubuntu-24.04-desktop-amd64.img")) == "install"
    assert F.classify(str(tmp_path / "Win11_x64.iso")) == "install"
    hybrid = tmp_path / "usb.img"
    data = bytearray(40000)
    data[0x8001:0x8006] = b"CD001"
    hybrid.write_bytes(bytes(data))
    assert F.classify(str(hybrid)) == "install"
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "Windows11.iso").write_bytes(b"x" * 2_000_000)
    (tmp_path / "x" / "my-disk.img").write_bytes(b"\0" * 2_000_000)
    r = {os.path.basename(f.path): f.kind for f in F.find_images([str(tmp_path / "x")])}
    assert r == {"Windows11.iso": "install", "my-disk.img": "copy"}
