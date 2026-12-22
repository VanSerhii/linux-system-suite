// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
// Linux System Suite: виджет верхней панели GNOME Shell (45 и новее).
// Расширение ничего не вычисляет само: раз в N секунд запускает сборщик данных программы (widget_status.py) и рисует ответ.
// Путь к сборщику и настройки лежат в ~/.config/linux-system-suite/widget.json - их пишет сама программа.
// Любая ошибка ловится: при сбое виджет показывает «нет данных», а не ломает панель.
import GObject from 'gi://GObject';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const COLORS = {ok: '#34d399', warn: '#fbbf24', bad: '#f87171', unknown: '#94a3b8',
    cpu: '#38bdf8', ram: '#a78bfa', temp: '#fb923c', battery: '#4ade80', disk: '#2dd4bf'};
const KIND_COLORS = {nvme: '#22d3ee', ssd: '#60a5fa', usb: '#f472b6', hdd: '#fbbf24', other: '#94a3b8'};

// оформление в цветах программы: тёмно-синий фон, полупрозрачные карточки со светлой рамкой
const CARD = 'background-gradient-direction: vertical; background-gradient-start: rgba(255,255,255,0.075); background-gradient-end: rgba(255,255,255,0.03); border: 1px solid rgba(125,211,252,0.12);';
// Меню всегда тёмное и непрозрачное, чтобы текст читался и в светлой теме (тема может делать окна полупрозрачными)
const MENU_BG = '-arrow-background-color: #0d1323; -arrow-border-color: rgba(125,211,252,0.28); -arrow-border-width: 1px; -arrow-border-radius: 18px; color: #e2e8f0;';
const MENU_BOX = 'background-color: #0d1323; border-radius: 18px; color: #e2e8f0;';

function hexRgb(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}
const CONTENT_W = 340;      // ширина содержимого меню
const INNER_W = 316;        // ширина полосы внутри карточки (с учётом отступов)
const HIST = 30;            // сколько последних замеров рисуем на мини-графиках
const DISK_ICONS = {nvme: 'drive-harddisk-solidstate-symbolic', ssd: 'drive-harddisk-solidstate-symbolic',
    usb: 'drive-harddisk-usb-symbolic', hdd: 'drive-harddisk-symbolic'};
const LIMITS = {cpu: [70, 90], ram: [80, 92], temp: [75, 85]};

function rgba(hex, a) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

function levelOf(kind, v) {
    const [w, b] = LIMITS[kind];
    return v >= b ? 'bad' : v >= w ? 'warn' : 'ok';
}

function readConfig() {
    try {
        const path = GLib.build_filenamev([GLib.get_user_config_dir(), 'linux-system-suite', 'widget.json']);
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok)
            return null;
        return JSON.parse(new TextDecoder().decode(bytes));
    } catch (e) {
        return null;
    }
}

const Indicator = GObject.registerClass(
class SuiteIndicator extends PanelMenu.Button {
    _init() {
        super._init(0.0, 'Linux System Suite', false);
        this._cancel = new Gio.Cancellable();
        this._busy = false;
        this._timeout = 0;
        this._data = null;
        this._hist = {};
        this._prev = {};
        this._prevNext = {};
        this._bars = [];
        this._rings = [];
        this._prevRing = {};
        this._prevRingNext = {};
        this._tweens = new Set();
        this._ringSize = 60;
        this._chartArea = null;
        this._open = false;
        this._footerHover = false;
        this._gen = 0;
        this._iconGen = 0;
        const box = new St.BoxLayout({style_class: 'panel-status-menu-box'});
        this._icon = new St.Icon({icon_name: 'drive-harddisk-symbolic', style_class: 'system-status-icon'});
        this._label = new St.Label({y_align: Clutter.ActorAlign.CENTER, text: '', visible: false});
        box.add_child(this._icon);
        box.add_child(this._label);
        this.add_child(box);
        for (const [target, style] of [['actor', MENU_BG], ['box', MENU_BOX]]) {
            try {
                this.menu[target].set_style(style);
                this.menu[target].opacity = 255;
            } catch (e) {
                // стиль окна меню - только украшение
            }
        }
        this._renderMessage('…');
        this.menu.connect('open-state-changed', (_m, open) => {
            this._open = open;
            if (open) {
                this._playIn();
                this._refresh();
            } else {
                this._gen++;                    // останавливаем пульсацию
                this._footerHover = false;
                this._schedule(((readConfig() || {}).interval) || 30);
            }
        });
        this._refresh();
    }

    // ---------- получение данных ----------
    _schedule(seconds) {
        if (this._timeout)
            GLib.source_remove(this._timeout);
        this._timeout = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, Math.max(this._open ? 3 : 10, seconds), () => {
            this._timeout = 0;
            this._refresh();
            return GLib.SOURCE_REMOVE;
        });
    }

    _refresh() {
        if (this._busy)
            return;
        const cfg = readConfig();
        let interval = 30;
        try {
            if (!cfg || !cfg.cli) {
                this._renderMessage('Linux System Suite: open the program');
                this._schedule(60);
                return;
            }
            interval = cfg.interval || 30;
            this._busy = true;
            const proc = Gio.Subprocess.new(['/usr/bin/python3', '-I', cfg.cli, 'status'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            proc.communicate_utf8_async(null, this._cancel, (p, res) => {
                try {
                    const [, out] = p.communicate_utf8_finish(res);
                    this._apply(JSON.parse(out));
                } catch (e) {
                    if (!this._cancel.is_cancelled())
                        this._renderMessage('—');
                } finally {
                    this._busy = false;
                }
            });
        } catch (e) {
            this._busy = false;
            this._renderMessage('—');
        }
        this._schedule(this._open ? 2 : interval);
    }

    // ---------- отрисовка ----------
    _apply(data) {
        this._data = data;
        if (!data || !data.ok) {
            this._renderMessage((data && data.t && data.t.error) || '—');
            return;
        }
        const panel = data.panel || {};
        const color = COLORS[panel.level] || COLORS.ok;
        this._icon.set_style(`color: ${color};`);
        const text = panel.text || '';
        this._label.set_text(text);
        this._label.visible = text.length > 0;
        this._pulseIcon(panel.level);
        const sys = (data.sections && data.sections.system) || {};
        this._remember('cpu', sys.cpu);
        this._remember('ram', sys.ram);
        this._remember('temp', sys.temp);
        if (this._footerHover)          // не перестраиваем меню под курсором, чтобы не сорвать нажатие
            return;
        this._renderMenu(data);
    }

    _remember(key, v) {
        if (v === undefined || v === null)
            return;
        const h = this._hist[key] || (this._hist[key] = []);
        h.push(Number(v));
        while (h.length > HIST)
            h.shift();
    }

    _ease(actor, props, delay = 0) {
        try {
            if (actor && actor.ease)
                actor.ease({...props, duration: props.duration || 650, delay, mode: Clutter.AnimationMode.EASE_OUT_CUBIC});
            else
                Object.assign(actor, props);
        } catch (e) {
            // анимация - только украшение
        }
    }

    _pulse(actor, gen, genKey, lo = 90) {
        const step = (down) => {
            if (this[genKey] !== gen || !actor)
                return;
            try {
                actor.ease({opacity: down ? lo : 255, duration: 900, mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
                    onComplete: () => step(!down)});
            } catch (e) {
                // актор уже уничтожен
            }
        };
        step(true);
    }

    _pulseIcon(level) {
        this._iconGen = (this._iconGen || 0) + 1;
        try {
            this._icon.opacity = 255;
        } catch (e) { /* ignore */ }
        if (level === 'bad' || level === 'warn')
            this._pulse(this._icon, this._iconGen, '_iconGen', level === 'bad' ? 70 : 140);
    }

    _renderMessage(text) {
        this.menu.removeAll();
        this._stopTweens();
        this._bars = [];
        this._rings = [];
        this._icon.set_style(`color: ${COLORS.unknown};`);
        const item = new PopupMenu.PopupMenuItem(text, {reactive: false, can_focus: false});
        this.menu.addMenuItem(item);
    }

    // ---------- кирпичики интерфейса ----------
    _lbl(text, style = '', extra = {}) {
        return new St.Label({text: String(text), style, y_align: Clutter.ActorAlign.CENTER, ...extra});
    }

    _row(style = '') {
        return new St.BoxLayout({style, x_expand: true});
    }

    _col(style = '') {
        return new St.BoxLayout({vertical: true, style, x_expand: true});
    }

    _card(extra = '', accent = null) {
        let st = CARD + ' border-radius: 14px; padding: 10px 12px; margin-bottom: 8px;' + extra;
        if (accent)
            st += ` border-left: 3px solid ${accent};`;
        return this._col(st);
    }

    _pill(text, color) {
        return this._lbl(text, `color: ${color}; background-color: ${rgba(color, 0.16)}; border-radius: 10px; padding: 1px 9px; font-size: 10px; font-weight: bold;`);
    }

    _bar(key, pct, color, width, height = 6) {
        const target = Math.max(3, Math.round(width * Math.min(100, Math.max(0, pct)) / 100));
        const back = new St.BoxLayout({style: `background-color: rgba(255,255,255,0.10); border-radius: ${height / 2}px; height: ${height}px; width: ${width}px;`});
        const prev = this._prev[key];
        const start = this._open ? (prev !== undefined ? prev : 0) : 0;
        const fill = new St.Widget({style: `background-color: ${color}; border-radius: ${height / 2}px; height: ${height}px; width: ${start}px; box-shadow: 0 0 6px ${rgba(color, 0.55)};`});
        fill.width = start;
        back.add_child(fill);
        this._bars.push({fill, target, key, prop: 'width'});
        this._prevNext[key] = target;
        if (this._open)
            this._ease(fill, {width: target});
        return back;
    }

    // кольцевой индикатор: цветная дуга на тусклом круге, число по центру
    _ring(key, pct, color, size, text, thick = 6) {
        const wrap = new St.Widget({layout_manager: new Clutter.BinLayout(), width: size, height: size});
        const area = new St.DrawingArea({width: size, height: size, x_expand: true, y_expand: true});
        const rgb = hexRgb(color);
        const target = Math.max(0, Math.min(100, Number(pct) || 0));
        const prev = this._prevRing[key];
        area._v = this._open && prev !== undefined ? prev : 0;
        area.connect('repaint', a => {
            try {
                const cr = a.get_context();
                const [w, h] = a.get_surface_size();
                const r = Math.min(w, h) / 2 - thick / 2 - 1;
                cr.setLineWidth(thick);
                cr.setLineCap(1);
                cr.setSourceRGBA(1, 1, 1, 0.10);
                cr.arc(w / 2, h / 2, r, 0, 2 * Math.PI);
                cr.stroke();
                if (a._v > 0.5) {
                    cr.setSourceRGBA(rgb[0], rgb[1], rgb[2], 1);
                    cr.arc(w / 2, h / 2, r, -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * a._v / 100);
                    cr.stroke();
                }
                cr.$dispose();
            } catch (e) {
                // рисование - только украшение
            }
        });
        wrap.add_child(area);
        wrap.add_child(new St.Label({text, style: `font-weight: bold; font-size: ${Math.round(size / 3.6)}px; color: ${color};`,
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER, x_expand: true, y_expand: true}));
        this._rings.push({area, target});
        this._prevRingNext[key] = target;
        if (this._open)
            this._sweep(area, target, 0);
        return wrap;
    }

    _sweep(area, target, delay) {
        const from = area._v;
        this._tween(700, p => {
            area._v = from + (target - from) * p;
            area.queue_repaint();
        }, delay);
    }

    // плавная линия нагрузки за последние минуты: процессор и память на одном графике
    _chart(d) {
        const t = d.t || {};
        const card = this._card('spacing: 4px;');
        const head = this._row('spacing: 12px;');
        head.add_child(this._lbl(t.load || 'Load', 'font-size: 12px; font-weight: bold;', {x_expand: true}));
        const series = [['cpu', COLORS.cpu, t.cpu || 'CPU'], ['ram', COLORS.ram, t.ram || 'RAM']];
        for (const [, col, name] of series) {
            const lg = this._row('spacing: 5px;');
            lg.add_child(new St.Widget({style: `width: 8px; height: 8px; border-radius: 4px; background-color: ${col};`, y_align: Clutter.ActorAlign.CENTER}));
            lg.add_child(this._lbl(name, 'font-size: 11px; opacity: 190;'));
            head.add_child(lg);
        }
        card.add_child(head);
        const H = 64;
        const area = new St.DrawingArea({width: INNER_W, height: H, x_expand: true});
        area._p = this._open ? 1 : 0;
        const hist = this._hist;
        area.connect('repaint', a => {
            try {
                const cr = a.get_context();
                const [w, h] = a.get_surface_size();
                cr.setLineWidth(1);
                cr.setSourceRGBA(1, 1, 1, 0.07);
                for (const f of [0.25, 0.5, 0.75]) {
                    cr.moveTo(0, h * f);
                    cr.lineTo(w, h * f);
                    cr.stroke();
                }
                cr.save();
                cr.rectangle(0, 0, w * a._p, h);
                cr.clip();
                for (const [key, col] of series) {
                    const v = hist[key] || [];
                    if (v.length < 2)
                        continue;
                    const rgb = hexRgb(col);
                    const step = w / (HIST - 1);
                    const pts = v.map((x, i) => [w - step * (v.length - 1 - i), h - 3 - (h - 6) * Math.min(100, Math.max(0, x)) / 100]);
                    const path = () => {
                        cr.moveTo(pts[0][0], pts[0][1]);
                        for (let i = 1; i < pts.length; i++) {
                            const mx = (pts[i - 1][0] + pts[i][0]) / 2;
                            cr.curveTo(mx, pts[i - 1][1], mx, pts[i][1], pts[i][0], pts[i][1]);
                        }
                    };
                    path();
                    cr.lineTo(pts[pts.length - 1][0], h);
                    cr.lineTo(pts[0][0], h);
                    cr.closePath();
                    cr.setSourceRGBA(rgb[0], rgb[1], rgb[2], 0.16);
                    cr.fill();
                    path();
                    cr.setLineWidth(2);
                    cr.setLineJoin(1);
                    cr.setSourceRGBA(rgb[0], rgb[1], rgb[2], 1);
                    cr.stroke();
                    const last = pts[pts.length - 1];
                    cr.arc(last[0], last[1], 3, 0, 2 * Math.PI);
                    cr.fill();
                }
                cr.restore();
                cr.$dispose();
            } catch (e) {
                // рисование - только украшение
            }
        });
        card.add_child(area);
        this._chartArea = area;
        return card;
    }

    // простая анимация: fn(p) вызывается ~60 раз в секунду, p идёт от 0 до 1 с плавным замедлением к концу
    _tween(ms, fn, delay = 0) {
        let t0 = null;
        let id = 0;
        id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 16, () => {
            const now = GLib.get_monotonic_time() / 1000;
            if (t0 === null)
                t0 = now + delay;
            if (now < t0)
                return GLib.SOURCE_CONTINUE;
            const x = Math.min(1, (now - t0) / ms);
            try {
                fn(1 - Math.pow(1 - x, 3));
            } catch (e) {
                this._tweens.delete(id);
                return GLib.SOURCE_REMOVE;
            }
            if (x >= 1) {
                this._tweens.delete(id);
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
        this._tweens.add(id);
    }

    _stopTweens() {
        for (const id of this._tweens)
            GLib.source_remove(id);
        this._tweens.clear();
    }

    _tile(title, level, color, ringKey, pct, ringText, subText) {
        const tile = this._col(CARD + ' border-radius: 14px; padding: 9px 4px; spacing: 4px;');
        tile.x_expand = true;
        const ringBox = new St.Bin({x_align: Clutter.ActorAlign.CENTER});
        ringBox.set_child(this._ring(ringKey, pct, color, this._ringSize, ringText));
        tile.add_child(ringBox);
        tile.add_child(this._lbl(title, 'font-size: 12px; font-weight: bold;', {x_align: Clutter.ActorAlign.CENTER}));
        if (subText)
            tile.add_child(this._lbl(subText, 'font-size: 10px; opacity: 160;', {x_align: Clutter.ActorAlign.CENTER}));
        return tile;
    }

    _section(text) {
        return this._lbl(String(text).toUpperCase(), 'font-size: 10px; font-weight: bold; letter-spacing: 1px; opacity: 150; margin: 6px 2px 5px 2px;');
    }

    // ---------- меню ----------
    _header(d) {
        const t = d.t || {};
        const level = (d.panel && d.panel.level) || 'ok';
        const color = COLORS[level] || COLORS.ok;
        const sys = (d.sections && d.sections.system) || {};
        const card = this._row(`background-gradient-direction: horizontal; background-gradient-start: ${rgba(level === 'ok' ? '#38bdf8' : color, 0.26)}; background-gradient-end: ${rgba(level === 'ok' ? '#818cf8' : '#818cf8', 0.20)}; border: 1px solid rgba(125,211,252,0.18); border-radius: 16px; padding: 12px 14px; margin-bottom: 8px; spacing: 12px;`);
        const ring = new St.Bin({style: `width: 30px; height: 30px; border-radius: 15px; background-color: ${rgba(color, 0.22)};`,
            y_align: Clutter.ActorAlign.CENTER});
        const dot = new St.Widget({style: `width: 14px; height: 14px; border-radius: 7px; background-color: ${color}; box-shadow: 0 0 14px ${rgba(color, 0.9)};`,
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        ring.set_child(dot);
        this._dot = dot;
        card.add_child(ring);
        const col = this._col('spacing: 1px;');
        col.add_child(this._lbl(t['s_' + level] || t.s_ok || '', 'font-size: 15px; font-weight: bold;'));
        const sub = [];
        if (sys.uptime)
            sub.push(`${t.uptime || ''}: ${sys.uptime}`);
        if (d.ts) {
            const dt = new Date(d.ts * 1000);
            sub.push(`${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`);
        }
        if (sub.length)
            col.add_child(this._lbl(sub.join('  ·  '), 'font-size: 11px; opacity: 160;'));
        card.add_child(col);
        return card;
    }

    _systemRow(d) {
        const t = d.t || {};
        const s = (d.sections && d.sections.system) || {};
        const specs = [];
        if (s.cpu !== undefined) {
            const lv = levelOf('cpu', s.cpu);
            specs.push(['cpu', t.cpu || 'CPU', lv === 'ok' ? COLORS.cpu : COLORS[lv], s.cpu, `${Math.round(s.cpu)}%`, '']);
        }
        if (s.ram !== undefined) {
            const lv = levelOf('ram', s.ram);
            specs.push(['ram', t.ram || 'RAM', lv === 'ok' ? COLORS.ram : COLORS[lv], s.ram, `${s.ram}%`, s.ram_text || '']);
        }
        if (s.temp !== undefined) {
            const lv = levelOf('temp', s.temp);
            specs.push(['temp', t.temp || 'Temp', lv === 'ok' ? COLORS.temp : COLORS[lv], s.temp, `${Math.round(s.temp)}°`, '']);
        }
        if (s.battery) {
            const b = s.battery;
            const col = b.charging ? COLORS.ok : (b.pct <= 10 ? COLORS.bad : b.pct <= 20 ? COLORS.warn : COLORS.battery);
            specs.push(['battery', t.battery || 'Battery', col, b.pct, `${b.pct}%`, b.charging ? (t.charging || '') : '']);
        }
        if (!specs.length)
            return null;
        this._ringSize = specs.length > 3 ? 54 : 64;
        const row = this._row('spacing: 8px; margin-bottom: 8px;');
        for (const [key, title, color, pct, text, sub] of specs)
            row.add_child(this._tile(title, '', color, key, pct, text, sub));
        return row;
    }

    _diskCard(g, t) {
        const color = COLORS[g.health] || COLORS.unknown;
        const kc = KIND_COLORS[g.kind] || KIND_COLORS.other;
        const card = this._card('spacing: 6px;', g.health === 'bad' || g.health === 'warn' ? color : kc);
        const top = this._row('spacing: 10px;');
        const fullest = g.volumes.reduce((m, v) => Math.max(m, v.pct), -1);
        if (fullest >= 0) {
            const lv = fullest >= 95 ? COLORS.bad : fullest >= 85 ? COLORS.warn : kc;
            top.add_child(this._ring('d:' + g.name, fullest, lv, 46, `${fullest}`, 5));
        } else {
            top.add_child(new St.Icon({icon_name: DISK_ICONS[g.kind] || 'drive-harddisk-symbolic', icon_size: 24, style: `color: ${kc};`,
                y_align: Clutter.ActorAlign.CENTER}));
        }
        const col = this._col('spacing: 1px;');
        col.add_child(this._lbl(g.name, 'font-weight: bold; font-size: 13px;'));
        const meta = [g.size, g.temp !== null && g.temp !== undefined ? `${Math.round(g.temp)} °C` : '', g.hours].filter(x => x).join('  ·  ');
        if (meta)
            col.add_child(this._lbl(meta, 'font-size: 11px; opacity: 160;'));
        top.add_child(col);
        if (g.health !== 'unknown')
            top.add_child(this._pill(g.health_text, color));
        card.add_child(top);
        if (g.why && g.why.length)
            card.add_child(this._lbl(g.why.join(', '), `font-size: 11px; color: ${color};`));
        else if (g.health === 'unknown' && g.kind !== 'other')
            card.add_child(this._lbl(g.health_text, 'font-size: 11px; opacity: 140;'));
        if (g.volumes.length === 1) {
            const v = g.volumes[0];
            card.add_child(this._lbl(`${v.mount}${v.label ? ' (' + v.label + ')' : ''}  ·  ${v.free}  ·  ${v.total}`, 'font-size: 11px; opacity: 190;'));
        } else for (const v of g.volumes) {
            const vc = v.level === 'ok' ? kc : (COLORS[v.level] || kc);
            const box = this._col('spacing: 3px; margin-top: 2px;');
            const line = this._row();
            const nm = this._row('spacing: 6px;');
            nm.x_expand = true;
            nm.add_child(this._lbl(v.mount, 'font-size: 12px; font-weight: bold;'));
            if (v.label)
                nm.add_child(this._lbl(v.label, 'font-size: 11px; opacity: 140;'));
            line.add_child(nm);
            line.add_child(this._lbl(`${v.pct}%`, `font-size: 12px; font-weight: bold; color: ${vc};`));
            box.add_child(line);
            box.add_child(this._bar('v:' + g.name + v.mount, v.pct, vc, INNER_W));
            box.add_child(this._lbl(`${v.free}  ·  ${v.total}`, 'font-size: 10px; opacity: 140;'));
            card.add_child(box);
        }
        return card;
    }

    _opsCard(d) {
        const o = d.sections && d.sections.ops;
        if (!o || !o.items || !o.items.length)
            return null;
        const card = this._card('spacing: 6px;', COLORS.ok);
        const head = this._row('spacing: 8px;');
        head.add_child(this._lbl(o.title || 'Operations', 'font-size: 12px; font-weight: bold;', {x_expand: true}));
        head.add_child(this._lbl(o.count || '', 'font-size: 11px; opacity: 190;'));
        card.add_child(head);
        o.items.forEach((it, k) => {
            const col = this._col('spacing: 3px;');
            col.add_child(this._lbl(it.title, 'font-size: 11px;'));
            if (it.state === 'running')
                col.add_child(this._bar(`op${k}`, it.pct, COLORS.ok, CONTENT_W - 60));
            col.add_child(this._lbl(it.text || '', 'font-size: 10px; opacity: 160;'));
            card.add_child(col);
        });
        return card;
    }

    _backupCard(d) {
        const t = d.t || {};
        const b = d.sections && d.sections.backup;
        if (!b)
            return null;
        const color = b.state === 'warn' ? COLORS.warn : (b.t ? COLORS.ok : COLORS.unknown);
        const card = this._row(`${CARD} border-radius: 14px; padding: 9px 12px; margin-bottom: 8px; spacing: 10px;`);
        card.add_child(new St.Widget({style: `width: 8px; height: 8px; border-radius: 4px; background-color: ${color};`, y_align: Clutter.ActorAlign.CENTER}));
        const col = this._col('spacing: 1px;');
        col.add_child(this._lbl(t.backups || 'Backups', 'font-size: 10px; opacity: 150;'));
        col.add_child(this._lbl(b.text, 'font-size: 12px;'));
        card.add_child(col);
        return card;
    }

    _footer(d) {
        const t = d.t || {};
        const base = 'border-radius: 12px; padding: 8px 12px; font-weight: bold; text-align: center;';
        const idle = `${base} background-color: rgba(52,211,153,0.16); color: #34d399;`;
        const hot = `${base} background-color: rgba(52,211,153,0.34); color: #ffffff;`;
        const btn = new St.Button({label: t.open || 'Open', style: idle, x_expand: true, reactive: true, can_focus: true, track_hover: true});
        btn.connect('notify::hover', () => {
            this._footerHover = !!btn.hover;
            btn.set_style(btn.hover ? hot : idle);
        });
        btn.connect('clicked', () => {
            this.menu.close();
            try {
                const app = Gio.DesktopAppInfo.new('io.github.vanserhii.SystemSuite.desktop');
                if (app)
                    app.launch([], null);
                else
                    GLib.spawn_command_line_async('linux-system-suite');
            } catch (e) {
                // запуск не удался - ничего страшного
            }
        });
        return btn;
    }

    _renderMenu(d) {
        this.menu.removeAll();
        this._stopTweens();
        this._bars = [];
        this._rings = [];
        this._chartArea = null;
        this._prevNext = {};
        this._prevRingNext = {};
        this._footerHover = false;
        this._gen = (this._gen || 0) + 1;
        const sec = d.sections || {};
        const t = d.t || {};
        const root = this._col(`spacing: 0px; width: ${CONTENT_W}px; color: #e2e8f0;`);
        root.set_width && root.set_width(CONTENT_W);
        root.add_child(this._header(d));
        const opsCard = this._opsCard(d);
        if (opsCard)
            root.add_child(opsCard);
        const sys = this._systemRow(d);
        if (sys)
            root.add_child(sys);
        if (this._hist.cpu && this._hist.cpu.length > 1)
            root.add_child(this._chart(d));
        if (sec.disks && sec.disks.length) {
            root.add_child(this._section(t.disks || 'Disks'));
            for (const g of sec.disks)
                root.add_child(this._diskCard(g, t));
        }
        const bk = this._backupCard(d);
        if (bk)
            root.add_child(bk);
        root.add_child(this._footer(d));
        this._content = root;
        const item = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        item.set_style('padding: 8px 10px;');
        item.add_child(root);
        this.menu.addMenuItem(item);
        this._prev = this._prevNext;
        this._prevRing = this._prevRingNext;
        if (this._open)
            this._startPulse();
    }

    _startPulse() {
        if (this._dot && this._data && this._data.panel && this._data.panel.level !== 'ok')
            this._pulse(this._dot, this._gen, '_gen', 110);
    }

    // анимация при открытии меню: содержимое выезжает, полосы и столбики растут по очереди
    _playIn() {
        const c = this._content;
        if (c) {
            c.opacity = 0;
            c.translation_y = -10;
            this._ease(c, {opacity: 255, translation_y: 0, duration: 260});
        }
        this._rings.forEach((r, k) => {
            r.area._v = 0;
            this._sweep(r.area, r.target, 80 + k * 60);
        });
        if (this._chartArea) {
            const ca = this._chartArea;
            ca._p = 0;
            this._tween(900, p => {
                ca._p = p;
                ca.queue_repaint();
            }, 150);
        }
        let i = 0;
        for (const b of this._bars) {
            b.fill[b.prop] = b.prop === 'width' ? 0 : 2;
            this._ease(b.fill, {[b.prop]: b.target, duration: 700}, 60 + (b.prop === 'width' ? i * 70 : (b.idx || 0) * 18));
            if (b.prop === 'width')
                i++;
        }
        this._startPulse();
    }

    destroy() {
        this._stopTweens();
        this._gen++;
        this._iconGen++;
        if (this._timeout) {
            GLib.source_remove(this._timeout);
            this._timeout = 0;
        }
        this._cancel.cancel();
        super.destroy();
    }
});

export default class SuiteWidgetExtension extends Extension {
    enable() {
        this._indicator = new Indicator();
        Main.panel.addToStatusArea(this.uuid, this._indicator, 0, 'right');
    }

    disable() {
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
    }
}
