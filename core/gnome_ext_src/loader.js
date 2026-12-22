// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 VanSerhii <https://github.com/VanSerhii>. Additional terms: ADDITIONAL-TERMS.txt
// Linux System Suite: постоянная часть расширения (загрузчик).
// Сам виджет лежит рядом в файле impl-<версия>.js. Каждая версия лежит под новым именем, поэтому после обновления программы
// достаточно выключить и включить расширение: загрузчик подключит свежий файл, и выходить из сеанса не нужно.
import Gio from 'gi://Gio';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class SuiteLoader extends Extension {
    enable() {
        this._on = true;
        this._load().catch(e => logError(e, 'suite-widget'));
    }

    async _load() {
        const name = this._newest();
        if (!name)
            return;
        const mod = await import(`file://${this.path}/${name}`);
        if (!this._on)
            return;
        this._impl = new mod.default(this.metadata);
        this._impl.enable();
    }

    _newest() {
        let best = null;
        let bestTime = -1;
        try {
            const en = Gio.File.new_for_path(this.path).enumerate_children('standard::name,time::modified',
                Gio.FileQueryInfoFlags.NONE, null);
            let info;
            while ((info = en.next_file(null))) {
                const n = info.get_name();
                const t = info.get_attribute_uint64('time::modified');
                if (/^impl-[0-9a-f]+\.js$/.test(n) && t >= bestTime) {
                    best = n;
                    bestTime = t;
                }
            }
        } catch (e) {
            // папку прочитать не удалось - виджета просто не будет
        }
        return best;
    }

    disable() {
        this._on = false;
        try {
            if (this._impl)
                this._impl.disable();
        } catch (e) {
            // выключение не должно ломать оболочку
        }
        this._impl = null;
    }
}
