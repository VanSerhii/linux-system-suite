# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Сжатие и шифрование файлов резервных копий.

Формат файла версии (если копия сжата или зашифрована):
    "USS1" | сжатие (0 нет, 1 zlib, 2 xz) | шифрование (0/1) | [соль файла, 16 байт] | данные
Без шифрования данные - это сжатый поток. С шифрованием поток режется на блоки по 64 КиБ, каждый блок шифруется
AES-256-GCM: перед блоком идёт 4 байта длины (старший бит = «последний блок»), они же входят в проверяемые данные,
поэтому обрезанный, переставленный или изменённый файл не пройдёт проверку. Ключ каждого файла получается из общего
ключа и случайной соли файла, поэтому номера блоков (nonce) никогда не повторяются.

Общий ключ делается из пароля алгоритмом scrypt; соль и «отпечаток» для проверки пароля лежат в .suite_key.json в папке
набора копий. Сам пароль и ключ нигде не сохраняются (кроме явного «запомнить пароль» в настройках задания).
Имена файлов и папок внутри копии НЕ шифруются - шифруется содержимое и список файлов.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import lzma
import os
import struct
import zlib
from typing import Callable, Iterator, Optional, Tuple

MAGIC = b"USS1"
COMP = {"none": 0, "zlib": 1, "xz": 2}
BLOCK = 64 * 1024
LAST = 0x80000000
CHUNK = 1024 * 1024
KEYFILE = ".suite_key.json"
KDF = {"n": 2 ** 15, "r": 8, "p": 1}
# Уже сжатые форматы: повторное сжатие только тратит время.
SKIP_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac",
            ".mp4", ".mkv", ".avi", ".mov", ".webm", ".zip", ".gz", ".bz2", ".xz", ".zst", ".7z", ".rar", ".tgz",
            ".deb", ".rpm", ".jar", ".apk", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub", ".pdf"}


class BadFile(ValueError):
    """Файл копии повреждён (или пароль не подходит к нему)."""


class WrongPassword(ValueError):
    pass


class NeedPassword(ValueError):
    pass


def have_crypto() -> bool:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        return True
    except ImportError:
        return False


def _aead(key: bytes):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(key)


def comp_id(name: str) -> int:
    return COMP.get(name, 0)


def comp_for(filename: str, comp: int) -> int:
    return 0 if os.path.splitext(filename)[1].lower() in SKIP_EXT else comp


# ------------------------------------------------------------------ ключ
def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=256 * 1024 * 1024)


def _check_tag(key: bytes) -> str:
    return hmac.new(key, b"uss-key-check", hashlib.sha256).hexdigest()


def has_key(base: str) -> bool:
    return os.path.exists(os.path.join(base, KEYFILE))


def open_key(base: str, password: str, create: bool = False) -> bytes:
    """Ключ набора копий из пароля. Если файла ключа нет: при create создаёт его, иначе NeedPassword/ValueError."""
    if not password:
        raise NeedPassword("Нужен пароль")
    path = os.path.join(base, KEYFILE)
    try:
        with open(path, encoding="utf-8") as fh:
            info = json.load(fh)
        salt = bytes.fromhex(info["salt"])
        key = _derive(password, salt, int(info["n"]), int(info["r"]), int(info["p"]))
        if not hmac.compare_digest(_check_tag(key), info["check"]):
            raise WrongPassword("Неверный пароль")
        return key
    except FileNotFoundError:
        if not create:
            raise ValueError("В этом наборе копий нет ключа шифрования")
    except (ValueError, KeyError, TypeError) as e:
        if isinstance(e, WrongPassword):
            raise
        raise ValueError("Файл ключа повреждён") from e
    salt = os.urandom(16)
    key = _derive(password, salt, **KDF)
    tmp = path + ".tmp"
    os.makedirs(base, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"v": 1, "kdf": "scrypt", **KDF, "salt": salt.hex(), "check": _check_tag(key)}, fh)
    os.replace(tmp, path)
    return key


# ------------------------------------------------------------------ запись
class _Sink:
    """Пишет поток в файл: как есть или блоками AES-GCM."""

    def __init__(self, fh, comp: int, key: Optional[bytes]):
        self.fh, self.key, self.n, self.buf = fh, key, 0, bytearray()
        head = MAGIC + bytes([comp, 1 if key else 0])
        if key:
            salt = os.urandom(16)
            self.aead = _aead(hmac.new(key, b"uss-file" + salt, hashlib.sha256).digest())
            head += salt
        fh.write(head)

    def write(self, data: bytes) -> None:
        if not self.key:
            self.fh.write(data)
            return
        self.buf += data
        off = 0
        while len(self.buf) - off > BLOCK:
            self._emit(bytes(self.buf[off:off + BLOCK]), False)
            off += BLOCK
        if off:
            del self.buf[:off]

    def close(self) -> None:
        if self.key:
            self._emit(bytes(self.buf), True)
            self.buf = bytearray()

    def _emit(self, chunk: bytes, last: bool) -> None:
        word = struct.pack(">I", (len(chunk) + 16) | (LAST if last else 0))
        ct = self.aead.encrypt(self.n.to_bytes(12, "big"), chunk, word)
        self.n += 1
        self.fh.write(word)
        self.fh.write(ct)


def _compressor(comp: int):
    if comp == 1:
        return zlib.compressobj(6)
    if comp == 2:
        return lzma.LZMACompressor(format=lzma.FORMAT_XZ, preset=4)
    return None


def encode_file(src: str, dst: str, comp: int, key: Optional[bytes], cancel: Optional[Callable[[], bool]] = None
                ) -> Tuple[str, int]:
    """Копирует src в dst в формате USS1. Возвращает (контрольная сумма исходного содержимого, его размер)."""
    comp = comp_for(src, comp)
    h = hashlib.blake2b(digest_size=16)
    size = 0
    with open(src, "rb") as a, open(dst, "wb") as b:
        buf = a.read(CHUNK)
        if comp and len(buf) >= 64 * 1024 and len(zlib.compress(buf, 1)) > 0.95 * len(buf):
            comp = 0                                  # данные не сжимаются (случайные, уже сжатые): не тратим время
        co = _compressor(comp)
        sink = _Sink(b, comp, key)
        while True:
            if cancel and cancel():
                from .backup import Cancelled
                raise Cancelled()
            if not buf:
                break
            h.update(buf)
            size += len(buf)
            sink.write(co.compress(buf) if co else buf)
            buf = a.read(CHUNK)
        if co:
            sink.write(co.flush())
        sink.close()
    return h.hexdigest(), size


def encode_bytes(data: bytes, comp: int, key: Optional[bytes]) -> bytes:
    import io
    out = io.BytesIO()
    co = _compressor(comp)
    sink = _Sink(out, comp, key)
    sink.write(co.compress(data) + co.flush() if co else data)
    sink.close()
    return out.getvalue()


# ------------------------------------------------------------------ чтение
def is_encoded(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(4) == MAGIC
    except OSError:
        return False


def _decrypted(fh, key: Optional[bytes]) -> Iterator[bytes]:
    salt = fh.read(16)
    if len(salt) != 16:
        raise BadFile("Файл копии обрезан")
    if not key:
        raise NeedPassword("Нужен пароль")
    aead = _aead(hmac.new(key, b"uss-file" + salt, hashlib.sha256).digest())
    n = 0
    while True:
        word = fh.read(4)
        if len(word) != 4:
            raise BadFile("Файл копии обрезан")
        v = struct.unpack(">I", word)[0]
        ln = v & ~LAST
        if ln < 16 or ln > BLOCK + 16:
            raise BadFile("Файл копии повреждён")
        ct = fh.read(ln)
        if len(ct) != ln:
            raise BadFile("Файл копии обрезан")
        try:
            yield aead.decrypt(n.to_bytes(12, "big"), ct, word)
        except Exception as e:                       # InvalidTag: изменён, повреждён или не тот ключ
            raise BadFile("Файл копии повреждён или не подходит пароль") from e
        n += 1
        if v & LAST:
            return


def _plain(fh, comp: int, enc: int, key: Optional[bytes]) -> Iterator[bytes]:
    if enc:
        raw = _decrypted(fh, key)
    else:
        raw = iter(lambda: fh.read(CHUNK), b"")
    if comp == 0:
        yield from raw
        return
    do = zlib.decompressobj() if comp == 1 else lzma.LZMADecompressor()
    try:
        for part in raw:
            out = do.decompress(part)
            if out:
                yield out
        if comp == 1:
            tail = do.flush()
            if tail:
                yield tail
        if not do.eof:
            raise BadFile("Файл копии обрезан")
    except (zlib.error, lzma.LZMAError, EOFError) as e:
        raise BadFile("Файл копии повреждён") from e


def decode_iter(path: str, key: Optional[bytes]) -> Iterator[bytes]:
    with open(path, "rb") as fh:
        head = fh.read(6)
        if len(head) != 6 or head[:4] != MAGIC or head[4] not in (0, 1, 2) or head[5] not in (0, 1):
            raise BadFile("Это не файл копии")
        yield from _plain(fh, head[4], head[5], key)


def decode_to(path: str, dst: Optional[str], key: Optional[bytes], cancel: Optional[Callable[[], bool]] = None
              ) -> Tuple[str, int]:
    """Расшифровывает и распаковывает path в dst (None - только проверить). Возвращает (хэш, размер)."""
    h = hashlib.blake2b(digest_size=16)
    size = 0
    out = open(dst, "wb") if dst else None
    try:
        for part in decode_iter(path, key):
            if cancel and cancel():
                from .backup import Cancelled
                raise Cancelled()
            h.update(part)
            size += len(part)
            if out:
                out.write(part)
    finally:
        if out:
            out.close()
    return h.hexdigest(), size


def decode_bytes(path: str, key: Optional[bytes]) -> bytes:
    return b"".join(decode_iter(path, key))
