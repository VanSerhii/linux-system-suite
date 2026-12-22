import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from core import recfiles as RF  # noqa: E402


def mk(tmp, d, name, data):
    p = tmp / d
    p.mkdir(exist_ok=True)
    (p / name).write_bytes(data)


def test_integrity():
    import tempfile
    d = tempfile.mkdtemp()

    def w(n, b):
        p = os.path.join(d, n)
        open(p, "wb").write(b)
        return p
    assert RF.integrity(w("a.jpg", b"\xff\xd8\xff" + b"x" * 100 + b"\xff\xd9" + b"\0\0"), "jpg") == "ok"
    assert RF.integrity(w("b.jpg", b"\xff\xd8\xff" + b"x" * 100), "jpg") == "damaged"
    assert RF.integrity(w("c.png", b"\x89PNG\r\n\x1a\n" + b"x" * 50 + b"IEND\xaeB`\x82"), "png") == "ok"
    assert RF.integrity(w("d.pdf", b"%PDF-1.4 ... %%EOF\n"), "pdf") == "ok"
    assert RF.integrity(w("e.pdf", b"%PDF-1.4 ..."), "pdf") == "damaged"
    assert RF.integrity(w("f.docx", b"PK\x03\x04" + b"x" * 30 + b"PK\x05\x06" + b"\0" * 18), "docx") == "ok"
    assert RF.integrity(w("g.mp4", b"\0\0\0\x18ftypmp42" + b"x" * 50 + b"moov"), "mp4") == "ok"
    assert RF.integrity(w("h.txt", b"hello"), "txt") == "unknown"
    assert RF.integrity(w("i.jpg", b""), "jpg") == "damaged"


def test_list_filter_restore_clean(tmp_path):
    mk(tmp_path, "recup_dir.1", "f1.jpg", b"\xff\xd8\xff" + b"x" * 20 + b"\xff\xd9")
    mk(tmp_path, "recup_dir.1", "f2.jpg", b"\xff\xd8\xff" + b"x" * 20)          # повреждён
    mk(tmp_path, "recup_dir.2", "f3.mp4", b"\0\0\0\x18ftypmp42moov")
    mk(tmp_path, "recup_dir.2", "f4.txt", b"abc")
    (tmp_path / "other.jpg").write_bytes(b"x")                                   # не из recup_dir
    items = RF.list_found(str(tmp_path))
    assert len(items) == 4 and RF.counts(items) == {"all": 4, "photo": 2, "video": 1, "doc": 1}
    vis = RF.filter_recs(items)
    assert [r.name for r in vis] == ["f1.jpg", "f3.mp4", "f4.txt"]
    assert len(RF.filter_recs(items, hide_damaged=False)) == 4
    assert [r.name for r in RF.filter_recs(items, "photo", "F1")] == ["f1.jpg"]
    dest = str(tmp_path / "Восстановлено")
    got = RF.restore_selected(vis[:2], dest, {"photo": "Фото", "video": "Видео"})
    assert [os.path.relpath(g, dest) for g in got] == ["Фото/Фото_0001.jpg", "Видео/Видео_0001.mp4"]
    assert not (tmp_path / "recup_dir.1" / "f1.jpg").exists()
    # повторный возврат не затирает
    mk(tmp_path, "recup_dir.3", "f9.jpg", b"\xff\xd8\xff\xff\xd9")
    again = RF.restore_selected(RF.filter_recs(RF.list_found(str(tmp_path)), "photo"), dest, {"photo": "Фото"})
    assert again[0].endswith("Фото_0002.jpg") or "Фото_0001" not in again[0]
    assert RF.clean_leftovers(str(tmp_path)) >= 1 and not (tmp_path / "recup_dir.2").exists()
    assert (tmp_path / "other.jpg").exists()


def _fake_exif_jpeg(path):
    import struct
    date = b"2021:05:14 12:30:05\0"
    # TIFF: заголовок(8) + IFD0(2 записи) + ExifIFD(1 запись) + строка даты
    ifd0 = 8
    exif_ifd = ifd0 + 2 + 2 * 12 + 4
    date_off = exif_ifd + 2 + 12 + 4
    t = b"II*\0" + struct.pack("<I", ifd0)
    t += struct.pack("<H", 2)
    t += struct.pack("<HHI4s", 0x0110, 2, 4, b"Cam\0")
    t += struct.pack("<HHII", 0x8769, 4, 1, exif_ifd)
    t += struct.pack("<I", 0)
    t += struct.pack("<H", 1) + struct.pack("<HHII", 0x9003, 2, len(date), date_off) + struct.pack("<I", 0) + date
    with open(path, "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe1" + struct.pack(">H", len(t) + 8) + b"Exif\0\0" + t + b"\xff\xd9")


def test_meta_exif_zip_pdf_mp3(tmp_path):
    import zipfile
    j = tmp_path / "a.jpg"
    _fake_exif_jpeg(str(j))
    m = RF.meta(str(j), "jpg")
    assert m == {"date": "2021-05-14 12:30:05", "model": "Cam"}
    d = tmp_path / "b.docx"
    with zipfile.ZipFile(d, "w") as z:
        z.writestr("docProps/core.xml", "<cp><dc:title>Отчёт за год</dc:title></cp>")
    assert RF.meta(str(d), "docx") == {"title": "Отчёт за год"}
    pdf = tmp_path / "c.pdf"
    pdf.write_bytes(b"%PDF-1.4\n/Title (Contract 7)\n%%EOF")
    assert RF.meta(str(pdf), "pdf") == {"title": "Contract 7"}
    mp3 = tmp_path / "d.mp3"
    mp3.write_bytes(b"x" * 500 + b"TAG" + b"Song".ljust(30, b"\0") + b"Band".ljust(30, b"\0") + b"\0" * 65)
    assert RF.meta(str(mp3), "mp3") == {"title": "Band - Song"}
    assert RF.meta(str(tmp_path / "none.jpg"), "jpg") == {}


def test_restore_uses_nice_names(tmp_path):
    base = tmp_path / "out" / "recup_dir.1"
    base.mkdir(parents=True)
    j = base / "f1.jpg"
    _fake_exif_jpeg(str(j))
    r = RF.Rec(str(j), "f1.jpg", "jpg", "photo", j.stat().st_size, "ok", RF.meta(str(j), "jpg"))
    moved = RF.restore_selected([r], str(tmp_path / "dest"), {"photo": "Фото"})
    assert moved[0].endswith("Фото/2021-05-14_12-30-05.jpg")
