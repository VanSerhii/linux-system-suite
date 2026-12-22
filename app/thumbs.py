# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Миниатюры файлов: картинки - сами, видео и документы - из кэша миниатюр системы, иначе значок типа.
Нажатие открывает файл в программе по умолчанию (просмотр фото, плеер, читалка)."""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor

import gi

try:
    gi.require_version("GdkPixbuf", "2.0")
except ValueError:
    pass

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from core import dups_logic as dl  # noqa: E402

_POOL = ThreadPoolExecutor(max_workers=2)
_IMG = dl.TYPES["photo"] - {".raw", ".cr2", ".nef", ".dng", ".heic"}
_CACHE: dict = {}


def _type_icon(name: str, size: int) -> Gtk.Image:
    ct, _u = Gio.content_type_guess(name, None)
    gi = Gio.content_type_get_icon(ct)
    return Gtk.Image(gicon=gi, pixel_size=size)


def _load(path: str, size: int):
    """(Pixbuf|None) - выполняется в фоне."""
    key = (path, size)
    if key in _CACHE:
        return _CACHE[key]
    pb = None
    try:
        src = path if os.path.splitext(path)[1].lower() in _IMG else None
        if src is None:
            info = Gio.File.new_for_path(path).query_info("thumbnail::path", Gio.FileQueryInfoFlags.NONE, None)
            src = info.get_attribute_byte_string("thumbnail::path")
        if src:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(src, size * 2, size * 2, True)
    except (GLib.Error, OSError):
        pb = None
    if len(_CACHE) > 600:
        _CACHE.clear()
    _CACHE[key] = pb
    return pb


_OPENED: dict = {}
OPEN_COOLDOWN = 3.0      # секунд: повторные нажатия на тот же файл не плодят новые окна


def open_file(path: str) -> bool:
    now = time.monotonic()
    if now - _OPENED.get(path, -OPEN_COOLDOWN) < OPEN_COOLDOWN:
        return False
    _OPENED[path] = now
    if len(_OPENED) > 200:
        for k in [k for k, t in _OPENED.items() if now - t > OPEN_COOLDOWN]:
            _OPENED.pop(k, None)
    try:
        Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
    except GLib.Error:
        pass
    return True


def thumb_widget(path: str, size: int = 48) -> Gtk.Box:
    """Миниатюра без нажатия (для списков): значок типа, затем картинка, когда загрузится."""
    box = Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
    box.set_size_request(size, size)
    box.append(_type_icon(os.path.basename(path), max(24, size - 12)))

    def done(pb):
        try:
            if pb is not None and box.get_root() is not None:
                pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_for_pixbuf(pb))
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_size_request(size, size)
                child = box.get_first_child()
                while child is not None:
                    nxt = child.get_next_sibling()
                    box.remove(child)
                    child = nxt
                box.append(pic)
        except Exception:
            pass
        return False

    def job():
        pb = _load(path, size)
        if pb is not None:
            GLib.idle_add(done, pb)
    _POOL.submit(job)
    return box


def thumb_button(path: str, size: int = 56, tooltip: str = "") -> Gtk.Button:
    btn = Gtk.Button(css_classes=["thumb-btn"], valign=Gtk.Align.CENTER, tooltip_text=tooltip)
    btn.set_size_request(size, size)
    btn.set_child(_type_icon(os.path.basename(path), max(24, size - 16)))

    def clicked(b):
        if open_file(path):
            b.set_sensitive(False)                       # пока файл открывается, кнопка неактивна
            GLib.timeout_add(int(OPEN_COOLDOWN * 1000), lambda: b.set_sensitive(True) or False)
    btn.connect("clicked", clicked)

    def done(pb):
        try:
            if pb is not None and btn.get_root() is not None:
                pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_for_pixbuf(pb))
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_size_request(size, size)
                btn.set_child(pic)
        except Exception:
            pass
        return False

    def job():
        pb = _load(path, size)
        if pb is not None:
            GLib.idle_add(done, pb)
    _POOL.submit(job)
    return btn
