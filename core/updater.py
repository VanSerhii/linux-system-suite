# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Проверка и установка обновлений через релизы GitHub (без GTK).

Только по нажатию кнопки: программа обращается к api.github.com (и к адресу файла релиза) и ничего о пользователе не передаёт.
Скачанный .deb проверяется по контрольной сумме SHA-256, которую GitHub сам указывает у каждого файла релиза;
без суммы автоматическая установка не предлагается. Установка идёт через apt с правами администратора и подтверждением в окне.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from . import appid

API = f"https://api.github.com/repos/{appid.REPO}/releases/latest"
PACKAGE = appid.NAME
ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
UA = f"{appid.NAME}/{appid.VERSION}"


@dataclass
class Release:
    tag: str
    notes: str = ""
    page: str = ""
    deb_name: str = ""
    deb_url: str = ""
    size: int = 0
    sha256: str = ""


@dataclass
class Result:
    state: str                    # none | uptodate | new | error
    release: Optional[Release] = None
    error: str = ""


def parse_version(text: str):
    """«v1.02» -> (1, 2); «dev» и мусор -> None."""
    m = re.fullmatch(r"\s*v?(\d+(?:\.\d+)*)\s*", str(text or ""))
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if a is None:
        return False
    if b is None:
        return True                 # сборка из исходников: любой релиз считаем новее
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def safe_url(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    return u.scheme == "https" and (u.hostname or "") in ALLOWED_HOSTS


_NEWS_HEAD = re.compile(r"(что нового|what'?s new|изменения|changes)", re.I)


def plain_notes(body: str, limit: int = 1200) -> str:
    """Раздел «Что нового» из описания выпуска GitHub - обычным текстом (без Markdown: картинок, таблиц, кода).

    Остальное описание (таблица файлов, команды установки) пользователю в программе не нужно. Нет раздела - пустая строка.
    """
    lines, on = [], False
    for ln in (body or "").replace("\r", "").split("\n"):
        if ln.lstrip().startswith("#"):
            if on:
                break
            on = bool(_NEWS_HEAD.search(ln))
            continue
        if on:
            lines.append(ln)
    out = []
    for ln in lines:
        ln = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", ln)
        ln = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", ln)
        ln = ln.replace("**", "").replace("`", "").rstrip()
        if ln.lstrip().startswith(("- ", "* ")):
            ln = "• " + ln.lstrip()[2:]
        if ln.strip() or (out and out[-1].strip()):
            out.append(ln)
    text = "\n".join(out).strip()
    if len(text) > limit:
        text = text[:limit].rsplit("\n", 1)[0].rstrip() + "\n…"
    return text


def parse_release(data: dict) -> Release:
    rel = Release(tag=str(data.get("tag_name") or ""), notes=str(data.get("body") or "").strip(),
                  page=str(data.get("html_url") or ""))
    for a in data.get("assets") or []:
        name = str(a.get("name") or "")
        if name.endswith(".deb") and name.startswith(PACKAGE + "_") and safe_url(str(a.get("browser_download_url") or "")):
            rel.deb_name, rel.deb_url, rel.size = name, a["browser_download_url"], int(a.get("size") or 0)
            d = str(a.get("digest") or "")
            if d.startswith("sha256:") and re.fullmatch(r"[0-9a-f]{64}", d[7:].lower()):
                rel.sha256 = d[7:].lower()
            break
    return rel


def http_json(url: str, timeout: int = 12):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 - адрес всегда https GitHub
        return json.loads(r.read().decode("utf-8", "replace"))


def check(current: str = appid.VERSION, fetch: Callable = http_json) -> Result:
    try:
        rel = parse_release(fetch(API))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return Result("none")
        return Result("error", error=f"HTTP {e.code}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return Result("error", error=str(getattr(e, "reason", e)))
    if not rel.tag or parse_version(rel.tag) is None:
        return Result("none")
    return Result("new" if is_newer(rel.tag, current) else "uptodate", rel)


def download(rel: Release, dest_dir: str, progress: Callable = None, cancel: Callable = None, opener=None) -> str:
    """Скачать .deb в dest_dir и сверить SHA-256. Возвращает путь; при любой проблеме бросает RuntimeError (файл удаляется)."""
    if not rel.sha256:
        raise RuntimeError("no-checksum")
    if not safe_url(rel.deb_url) or "/" in rel.deb_name or not rel.deb_name.endswith(".deb"):
        raise RuntimeError("bad-url")
    os.makedirs(dest_dir, mode=0o700, exist_ok=True)
    path = os.path.join(dest_dir, rel.deb_name)
    part = path + ".part"
    h = hashlib.sha256()
    got = 0
    try:
        req = urllib.request.Request(rel.deb_url, headers={"User-Agent": UA})
        with (opener or urllib.request.urlopen)(req, timeout=30) as r, open(part, "wb") as fh:
            total = int(rel.size or 0)
            while True:
                if cancel and cancel():
                    raise RuntimeError("cancelled")
                chunk = r.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress and total:
                    progress(min(100, got * 100 // total))
        if h.hexdigest() != rel.sha256:
            raise RuntimeError("checksum")
        os.replace(part, path)
        return path
    except (OSError, urllib.error.URLError) as e:
        raise RuntimeError(str(getattr(e, "reason", e))) from e
    finally:
        if os.path.exists(part):
            os.unlink(part)


def install_script(path: str) -> str:
    """Команда для установки (запускается с правами администратора). Пакет должен называться как программа."""
    q = shlex.quote(path)
    return (f'[ "$(dpkg-deb -f {q} Package)" = {shlex.quote(PACKAGE)} ] || {{ echo "Не тот пакет"; exit 2; }}\n'
            f"DEBIAN_FRONTEND=noninteractive apt-get install -y -o APT::Sandbox::User=root {q}")
