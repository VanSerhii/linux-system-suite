import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from core import backup as B  # noqa: E402
from core import backup_codec as C  # noqa: E402

MARK = b"SECRET-MARKER-12345"
needs_crypto = pytest.mark.skipif(not C.have_crypto(), reason="нет python3-cryptography")


def _mk(tmp_path):
    src = tmp_path / "Docs"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_bytes(MARK * 100)
    (src / "empty.txt").write_bytes(b"")
    (src / "sub" / "big.bin").write_bytes(os.urandom(300_000) + MARK * 20000)
    (src / "pic.jpg").write_bytes(MARK * 50)
    os.symlink("a.txt", src / "link")
    return src


@needs_crypto
@pytest.mark.parametrize("comp", ["none", "zlib", "xz"])
@pytest.mark.parametrize("enc", [False, True])
def test_file_roundtrip_all_modes(tmp_path, comp, enc):
    key = os.urandom(32) if enc else None
    for i, data in enumerate([b"", b"x", os.urandom(200_000), MARK * 70_000]):
        src, dst, out = tmp_path / f"s{i}", tmp_path / f"d{i}", tmp_path / f"o{i}"
        src.write_bytes(data)
        h, n = C.encode_file(str(src), str(dst), C.COMP[comp], key)
        assert n == len(data)
        h2, n2 = C.decode_to(str(dst), str(out), key)
        assert (h2, n2) == (h, n) and out.read_bytes() == data
        if enc and data:
            assert MARK not in dst.read_bytes()


@needs_crypto
def test_tamper_truncate_and_wrong_key(tmp_path):
    key = os.urandom(32)
    src = tmp_path / "s"
    src.write_bytes(os.urandom(200_000))
    dst = tmp_path / "d"
    C.encode_file(str(src), str(dst), 1, key)
    raw = dst.read_bytes()
    bad = tmp_path / "bad"
    bad.write_bytes(raw[:100] + bytes([raw[100] ^ 1]) + raw[101:])
    with pytest.raises(C.BadFile):
        C.decode_to(str(bad), None, key)
    bad.write_bytes(raw[:-30])                              # обрезан последний блок
    with pytest.raises(C.BadFile):
        C.decode_to(str(bad), None, key)
    # обрезка ровно по границе блока (потеря последнего блока целиком) тоже ловится флагом «последний»
    first = 4 + 6 + 16 + 4 + (65536 + 16)
    bad.write_bytes(raw[:first])
    with pytest.raises(C.BadFile):
        C.decode_to(str(bad), None, key)
    with pytest.raises(C.BadFile):
        C.decode_to(str(dst), None, os.urandom(32))
    with pytest.raises(C.NeedPassword):
        C.decode_to(str(dst), None, None)


def test_truncated_xz_and_not_a_file(tmp_path):
    src = tmp_path / "s"
    src.write_bytes(MARK * 100_000)
    dst = tmp_path / "d"
    C.encode_file(str(src), str(dst), 2, None)
    raw = dst.read_bytes()
    (tmp_path / "cut").write_bytes(raw[:len(raw) // 2])
    with pytest.raises(C.BadFile):
        C.decode_to(str(tmp_path / "cut"), None, None)
    with pytest.raises(C.BadFile):
        C.decode_to(str(src), None, None)
    assert C.is_encoded(str(dst)) and not C.is_encoded(str(src))


def test_already_compressed_files_are_not_recompressed(tmp_path):
    src = tmp_path / "pic.jpg"
    src.write_bytes(MARK * 5000)
    dst = tmp_path / "d"
    C.encode_file(str(src), str(dst), 2, None)
    assert dst.read_bytes()[4] == 0 and dst.stat().st_size > src.stat().st_size
    src2 = tmp_path / "t.txt"
    src2.write_bytes(MARK * 5000)
    C.encode_file(str(src2), str(dst), 2, None)
    assert dst.read_bytes()[4] == 2 and dst.stat().st_size < src2.stat().st_size // 10


@needs_crypto
def test_key_file_and_password_check(tmp_path):
    base = str(tmp_path / "set")
    os.makedirs(base)
    with pytest.raises(ValueError):
        C.open_key(base, "pw")                              # ключа ещё нет, создавать не просили
    k = C.open_key(base, "pw", create=True)
    assert C.open_key(base, "pw") == k and len(k) == 32
    with pytest.raises(C.WrongPassword):
        C.open_key(base, "other")
    with pytest.raises(C.NeedPassword):
        C.open_key(base, "")
    assert "pw" not in open(os.path.join(base, C.KEYFILE)).read()


@needs_crypto
@pytest.mark.parametrize("comp", ["none", "zlib", "xz"])
def test_encrypted_backup_verify_restore(tmp_path, comp):
    src = _mk(tmp_path)
    dest = str(tmp_path / "bk")
    st = B.run_backup([str(src)], dest, "d", comp=comp, password="пароль 123", now=1_700_000_000)
    assert st.errors == [] and st.files == 4
    snap = st.path
    # на диске нет открытого текста: ни в файлах, ни в списке файлов
    blob = b"".join(open(os.path.join(dp, f), "rb").read() for dp, _d, fs in os.walk(snap) for f in fs
                    if not os.path.islink(os.path.join(dp, f)))
    assert MARK not in blob
    assert B.load_manifest(snap) == {} and B.is_encrypted(snap)
    with pytest.raises(C.NeedPassword):
        B.verify(snap)
    with pytest.raises(C.WrongPassword):
        B.verify(snap, password="не тот")
    n, probs = B.verify(snap, password="пароль 123")
    assert n == 4 and probs == []
    # восстановление: содержимое и время изменения как у оригинала
    out = tmp_path / "out"
    r = B.restore(snap, str(out), password="пароль 123")
    assert r.errors == [] and r.files == 4
    for rel in ("a.txt", "empty.txt", "sub/big.bin", "pic.jpg"):
        assert (out / "Docs" / rel).read_bytes() == (src / rel).read_bytes()
        assert int((out / "Docs" / rel).stat().st_mtime) == int((src / rel).stat().st_mtime)
    assert os.readlink(out / "Docs" / "link") == "a.txt"
    assert not any(n.startswith(".suite") for n in os.listdir(out))
    # одиночный файл
    one = tmp_path / "one"
    B.restore(snap, str(one), "Docs/a.txt", password="пароль 123")
    assert (one / "a.txt").read_bytes() == MARK * 100


@needs_crypto
def test_corruption_is_detected_by_verify(tmp_path):
    src = _mk(tmp_path)
    dest = str(tmp_path / "bk")
    st = B.run_backup([str(src)], dest, "d", comp="zlib", password="pw", now=1_700_000_000)
    p = os.path.join(st.path, "Docs", "sub", "big.bin")
    raw = bytearray(open(p, "rb").read())
    raw[200] ^= 0xFF
    open(p, "wb").write(bytes(raw))
    _n, probs = B.verify(st.path, password="pw")
    assert len(probs) == 1 and "big.bin" in probs[0]


def test_compressed_backup_without_password(tmp_path):
    src = _mk(tmp_path)
    dest = str(tmp_path / "bk")
    st = B.run_backup([str(src)], dest, "d", comp="xz", now=1_700_000_000)
    assert not B.is_encrypted(st.path) and st.stored_bytes < st.new_bytes
    man = B.load_manifest(st.path)
    assert man["Docs/a.txt"][0] == 1900
    n, probs = B.verify(st.path)                                    # пароль не нужен
    assert n == 4 and probs == []
    items = B.tree(st.path, "Docs", man)
    assert ("a.txt", False, 1900) in items
    assert B.snapshot_size(st.path) == sum(r[0] for r in man.values())
    out = tmp_path / "out"
    B.restore(st.path, str(out))
    assert (out / "Docs" / "a.txt").read_bytes() == MARK * 100


@needs_crypto
def test_incremental_links_only_with_same_codec(tmp_path):
    src = _mk(tmp_path)
    dest = str(tmp_path / "bk")
    s1 = B.run_backup([str(src)], dest, "d", comp="zlib", password="pw", now=1_700_000_000)
    s2 = B.run_backup([str(src)], dest, "d", comp="zlib", password="pw", now=1_700_000_100)
    assert s2.linked == 4 and s2.new_bytes == 0
    f = os.path.join("Docs", "sub", "big.bin")
    assert os.stat(os.path.join(s1.path, f)).st_ino == os.stat(os.path.join(s2.path, f)).st_ino
    # изменили способ хранения - файлы сохраняются заново, ссылок на старую версию нет
    s3 = B.run_backup([str(src)], dest, "d", comp="xz", password="pw", now=1_700_000_200)
    assert s3.linked == 0 and s3.files == 4
    s4 = B.run_backup([str(src)], dest, "d", now=1_700_000_300)           # без шифрования
    assert s4.linked == 0 and not B.is_encrypted(s4.path)
    assert B.verify(s3.path, password="pw")[1] == []
    with pytest.raises(C.WrongPassword):
        B.run_backup([str(src)], dest, "d", password="другой", now=1_700_000_400)


@needs_crypto
def test_plain_backups_still_work_and_mix(tmp_path):
    src = _mk(tmp_path)
    dest = str(tmp_path / "bk")
    s1 = B.run_backup([str(src)], dest, "d", now=1_700_000_000)
    assert B.snap_meta(s1.path)["comp"] == "none" and not B.is_encrypted(s1.path)
    assert B.key_for(s1.path, None) is None
    time.sleep(0.01)
    s2 = B.run_backup([str(src)], dest, "d", now=1_700_000_100)
    assert s2.linked == 4
    with pytest.raises(ValueError):
        B.run_backup([str(src)], dest, "d", comp="rar", now=1_700_000_200)


def test_incompressible_data_is_stored_without_compression(tmp_path):
    src = tmp_path / "noise.dat"
    src.write_bytes(os.urandom(300_000))
    dst = tmp_path / "d"
    h, n = C.encode_file(str(src), str(dst), 2, None)
    assert dst.read_bytes()[4] == 0 and n == 300_000
    assert C.decode_to(str(dst), None, None) == (h, n)
