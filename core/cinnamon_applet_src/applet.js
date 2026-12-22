// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
// Linux System Suite: виджет для панели Cinnamon (Linux Mint). Работает так же, как расширение для GNOME:
// сам ничего не вычисляет, а раз в N секунд запускает сборщик данных программы (widget_status.py) и показывает ответ.
// Путь к сборщику и настройки лежат в ~/.config/linux-system-suite/widget.json - их пишет сама программа.
// Любая ошибка ловится: при сбое виджет показывает «нет данных», а не ломает панель.
const Applet = imports.ui.applet;
const PopupMenu = imports.ui.popupMenu;
const GLib = imports.gi.GLib;
const Gio = imports.gi.Gio;
const Mainloop = imports.mainloop;

const COLORS = {ok: '#34d399', warn: '#fbbf24', bad: '#f87171', unknown: '#94a3b8'};
const APP_DESKTOP = 'io.github.vanserhii.SystemSuite.desktop';

function readConfig() {
    try {
        const path = GLib.build_filenamev([GLib.get_user_config_dir(), 'linux-system-suite', 'widget.json']);
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok)
            return null;
        return JSON.parse(imports.byteArray.toString(bytes));
    } catch (e) {
        return null;
    }
}

class SuiteApplet extends Applet.TextIconApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this._timeout = 0;
        this._busy = false;
        this._gone = false;
        this.set_applet_icon_symbolic_name('drive-harddisk-symbolic');
        this.set_applet_tooltip('Linux System Suite');
        this.set_applet_label('');
        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        this.menuManager.addMenu(this.menu);
        this._message('…');
        this._refresh();
    }

    on_applet_clicked() {
        this.menu.toggle();
        if (this.menu.isOpen)
            this._refresh();
    }

    on_applet_removed_from_panel() {
        this._gone = true;
        if (this._timeout) {
            Mainloop.source_remove(this._timeout);
            this._timeout = 0;
        }
    }

    _schedule(seconds) {
        if (this._gone)
            return;
        if (this._timeout)
            Mainloop.source_remove(this._timeout);
        this._timeout = Mainloop.timeout_add_seconds(Math.max(10, seconds), () => {
            this._timeout = 0;
            this._refresh();
            return false;
        });
    }

    _refresh() {
        if (this._busy)
            return;
        const cfg = readConfig();
        if (!cfg || !cfg.cli) {
            this._message('Linux System Suite: open the program');
            this._schedule(60);
            return;
        }
        this._busy = true;
        try {
            const proc = Gio.Subprocess.new(['/usr/bin/python3', '-I', cfg.cli, 'status'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            proc.communicate_utf8_async(null, null, (p, res) => {
                this._busy = false;
                try {
                    const [, out] = p.communicate_utf8_finish(res);
                    this._apply(JSON.parse(out));
                } catch (e) {
                    this._message('…');
                }
                this._schedule(cfg.interval || 30);
            });
        } catch (e) {
            this._busy = false;
            this._message('…');
            this._schedule(60);
        }
    }

    _message(text) {
        this.menu.removeAll();
        this.menu.addMenuItem(new PopupMenu.PopupMenuItem(text, {reactive: false}));
    }

    _line(text) {
        if (text)
            this.menu.addMenuItem(new PopupMenu.PopupMenuItem(text, {reactive: false}));
    }

    _head(text) {
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem(text));
    }

    _apply(d) {
        if (!d || !d.ok) {
            this._message('…');
            return;
        }
        const t = d.t || {};
        const s = d.sections || {};
        const level = (d.panel && d.panel.level) || 'ok';
        try {
            this._applet_icon.set_style('color: ' + (COLORS[level] || COLORS.ok) + ';');
        } catch (e) {
            // цвет значка - только украшение
        }
        this.set_applet_label((d.panel && d.panel.text) || '');
        this.menu.removeAll();
        this._head(t['s_' + level] || '');
        if (s.system && s.system.uptime)
            this._line((t.uptime || '') + ': ' + s.system.uptime);
        if (s.ops) {
            this._head(s.ops.title + '  ' + s.ops.count);
            for (const it of s.ops.items)
                this._line(it.title + (it.text ? ' — ' + it.text : ''));
        }
        if (s.system) {
            const y = s.system;
            this._head(t.system || '');
            if (y.cpu !== undefined)
                this._line((t.cpu || 'CPU') + ': ' + Math.round(y.cpu) + '%');
            if (y.ram !== undefined)
                this._line((t.ram || 'RAM') + ': ' + y.ram + '%' + (y.ram_text ? '  (' + y.ram_text + ')' : ''));
            if (y.temp !== undefined && y.temp !== null)
                this._line((t.temp || '') + ': ' + Math.round(y.temp) + '°C');
            if (y.battery)
                this._line((t.battery || '') + ': ' + y.battery.pct + '%' + (y.battery.charging ? ' ' + (t.charging || '') : ''));
        }
        if (s.disks && s.disks.length) {
            this._head(t.disks || '');
            for (const g of s.disks) {
                const bits = [g.size, g.health_text];
                if (g.temp !== null && g.temp !== undefined)
                    bits.push(Math.round(g.temp) + '°C');
                if (g.hours)
                    bits.push(g.hours);
                this._line(g.name + ' — ' + bits.filter(x => x).join(' · '));
                for (const w of (g.why || []))
                    this._line('    ⚠ ' + w);
                for (const v of (g.volumes || []))
                    this._line('    ' + v.mount + ': ' + v.used + ' · ' + v.free);
            }
        }
        if (s.backup) {
            this._head(t.backups || '');
            this._line(s.backup.text);
        }
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const open = new PopupMenu.PopupMenuItem(t.open || 'Open');
        open.connect('activate', () => this._openApp());
        this.menu.addMenuItem(open);
    }

    _openApp() {
        try {
            const app = Gio.DesktopAppInfo.new(APP_DESKTOP);
            if (app) {
                app.launch([], null);
                return;
            }
            GLib.spawn_command_line_async('linux-system-suite');
        } catch (e) {
            // не открылось - ничего страшного
        }
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new SuiteApplet(metadata, orientation, panelHeight, instanceId);
}
