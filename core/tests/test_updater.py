import hashlib
import io
import urllib.error

import pytest

from core import updater as U


def _data(tag="v1.05", digest=True, url="https://github.com/VanSerhii/linux-system-suite/releases/download/v1.05/linux-system-suite_1.05_all.deb"):
    a = {"name": "linux-system-suite_1.05_all.deb", "browser_download_url": url, "size": 11}
    if digest:
        a["digest"] = "sha256:" + hashlib.sha256(b"hello world").hexdigest()
    return {"tag_name": tag, "body": "Что нового", "html_url": "https://github.com/VanSerhii/x/releases/tag/v1.05", "assets": [a]}


def test_versions():
    assert U.parse_version("v1.02") == (1, 2) and U.parse_version("dev") is None
    assert U.is_newer("1.10", "1.02") and U.is_newer("v2.0", "1.99")
    assert not U.is_newer("1.02", "1.02") and not U.is_newer("1.0", "1.00")
    assert U.is_newer("1.0", "dev") and not U.is_newer("abc", "1.0")


def test_check_states():
    assert U.check("1.02", lambda u: _data()).state == "new"
    assert U.check("1.05", lambda u: _data()).state == "uptodate"

    def nf(u):
        raise urllib.error.HTTPError(u, 404, "nf", {}, None)
    assert U.check("1.02", nf).state == "none"

    def boom(u):
        raise urllib.error.URLError("offline")
    r = U.check("1.02", boom)
    assert r.state == "error" and "offline" in r.error


def test_parse_release_rejects_foreign_hosts():
    assert U.parse_release(_data(url="https://evil.example/a.deb")).deb_url == ""
    rel = U.parse_release(_data())
    assert rel.deb_name.endswith(".deb") and len(rel.sha256) == 64


class _R(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_verifies(tmp_path):
    rel = U.parse_release(_data())
    seen = []
    p = U.download(rel, str(tmp_path), seen.append, opener=lambda req, timeout: _R(b"hello world"))
    assert open(p, "rb").read() == b"hello world" and seen[-1] == 100
    with pytest.raises(RuntimeError, match="checksum"):
        U.download(rel, str(tmp_path / "b"), opener=lambda req, timeout: _R(b"tampered!!!"))
    assert not list((tmp_path / "b").glob("*"))             # испорченный файл не остаётся


def test_download_needs_checksum(tmp_path):
    with pytest.raises(RuntimeError, match="no-checksum"):
        U.download(U.parse_release(_data(digest=False)), str(tmp_path), opener=lambda r, timeout: _R(b""))


def test_install_script_quotes():
    s = U.install_script("/tmp/a b/x;rm.deb")
    assert "'/tmp/a b/x;rm.deb'" in s and "apt-get install -y" in s and "linux-system-suite" in s


def test_plain_notes_shows_only_news_without_markdown():
    body = ("Программа для ...\n\n![img](https://x/y.png)\n\n### Что нового\n- **Флешки**: объединение с [данными](http://a)\n"
            "- `fatresize` больше не нужен\n\n### Какой файл скачать\n| a | b |\n```\nsudo apt install\n```\n")
    t = U.plain_notes(body)
    assert t == "• Флешки: объединение с данными\n• fatresize больше не нужен"
    assert U.plain_notes("только установка\n### Установка\n```\nx\n```") == ""
    long = "### What's new\n" + "\n".join(f"- line {i}" for i in range(500))
    out = U.plain_notes(long, 100)
    assert out.endswith("…") and len(out) < 120 and "line 4" in out
