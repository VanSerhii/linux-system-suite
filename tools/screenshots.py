#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
"""Снимки всех вкладок программы (для GitHub Actions, под xvfb).

    xvfb-run -a python3 tools/screenshots.py <папка> [язык: ru|en|...]

Окно открывается как у пользователя, вкладки открываются по очереди, каждая сохраняется в <папка>/<язык>-NN-<вкладка>.png.
Ничего не пишет вне временной папки и <папки> (настройки программы подменяются временными).
"""
import os
import sys
import tempfile
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "screenshots")
LANG = sys.argv[2] if len(sys.argv) > 2 else "ru"
W, H = 1600, 1000

tmp = tempfile.mkdtemp(prefix="lss-shots-")
for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_STATE_HOME", "state"), ("XDG_CACHE_HOME", "cache")):
    os.environ[var] = os.path.join(tmp, sub)
os.makedirs(os.path.join(tmp, "config", "linux-system-suite"), exist_ok=True)
with open(os.path.join(tmp, "config", "linux-system-suite", "settings.json"), "w", encoding="utf-8") as fh:
    json.dump({"lang": LANG, "maximized": False, "welcomed": True}, fh)
os.environ.setdefault("GSK_RENDERER", "cairo")
os.environ.setdefault("GDK_BACKEND", "x11")
os.environ["GDK_DEBUG"] = "no-portals"
os.environ["ADW_DISABLE_PORTAL"] = "1"
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, ROOT)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
from gi.repository import GLib, Graphene, Gtk  # noqa: E402

from app import deps_dialog, main as suite  # noqa: E402

deps_dialog.check_on_start = lambda *a, **k: False       # окно «установить компоненты» в снимок не нужно
suite.SystemSuiteWindow.refresh_deps_banner = lambda self: False     # полосу «не хватает компонентов» (особенность сервера) не показываем

DEMO_DISK = os.environ.get("SHOTS_DEMO_DISK", "")
if DEMO_DISK:
    # Диск-менеджер показывает только демонстрационный образ (tools/make_demo_state.sh), а не диски сервера
    from app import diskmgr_tab  # noqa: E402

    _read_disks = diskmgr_tab.read_disks

    def _demo_disks(include_loop=False, **kw):
        out = [d for d in _read_disks(include_loop=True) if d.path == DEMO_DISK]
        for d in out:
            d.model = "Demo disk"
        return out

    diskmgr_tab.read_disks = _demo_disks


def shot(win, path):
    w, h = win.get_width(), win.get_height()
    snap = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(win).snapshot(snap, w, h)
    node = snap.to_node()
    if node is None:
        return False
    tex = win.get_native().get_renderer().render_texture(node, Graphene.Rect().init(0, 0, w, h))
    return bool(tex.save_to_png(path))


GLib.timeout_add_seconds(200, lambda: os._exit(3))       # страховка: зависшая программа не должна держать сборку


class ShotApp(suite.App):
    def do_activate(self):
        win = suite.SystemSuiteWindow(self, suite.TABS)
        win.set_default_size(W, H)
        win.present()
        keys = [t.key for t in win._tabs]
        state = {"i": 0, "ok": 0}

        def step():
            i = state["i"]
            if i >= len(keys):
                print(f"снимков сохранено: {state['ok']} из {len(keys)}")
                self.quit()
                return False
            win.goto(keys[i])
            GLib.timeout_add(2500, lambda: grab(i))
            return False

        def grab(i):
            name = f"{LANG}-{i + 1:02d}-{keys[i]}.png"
            try:
                if shot(win, os.path.join(OUT, name)):
                    state["ok"] += 1
                    print("OK  ", name)
                else:
                    print("FAIL", name)
            except Exception as e:                        # одна вкладка не должна ронять остальные
                print("FAIL", name, repr(e))
            state["i"] = i + 1
            GLib.idle_add(step)
            return False

        GLib.timeout_add(3000, step)


if __name__ == "__main__":
    sys.exit(ShotApp().run([sys.argv[0]]))
