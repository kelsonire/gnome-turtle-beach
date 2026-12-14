import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

// The battery drains by about 1% an hour; re-check sooner while the mouse is unreachable.
const REFRESH_SECONDS = 300;
const RETRY_SECONDS = 60;
const HELPER_TIMEOUT_MS = 10000;

export function batteryIconName(battery, charging) {
    const level = Math.min(100, Math.max(0, Math.round(battery / 10) * 10));
    if (charging)
        return level === 100 ? 'battery-level-100-charged-symbolic'
            : `battery-level-${level}-charging-symbolic`;
    return `battery-level-${level}-symbolic`;
}

export default class KoneBatteryExtension extends Extension {
    enable() {
        this._generation = (this._generation ?? 0) + 1;
        this._alive = true;
        this._busy = false;
        this._timer = 0;
        this._processes = new Map();
        this._last = null;

        this._indicator = new PanelMenu.Button(0.0, 'Kone XP Air Battery', false);
        const box = new St.BoxLayout({style_class: 'panel-status-menu-box'});
        box.add_child(new St.Icon({
            icon_name: 'input-mouse-symbolic',
            style_class: 'system-status-icon',
        }));
        this._charging = new St.Icon({
            icon_name: 'battery-level-100-charged-symbolic',
            style_class: 'system-status-icon',
            visible: false,
        });
        box.add_child(this._charging);
        this._label = new St.Label({
            text: '…',
            style_class: 'kone-battery-label',
            y_align: Clutter.ActorAlign.CENTER,
        });
        box.add_child(this._label);
        this._indicator.add_child(box);

        const menu = this._indicator.menu;
        this._title = new PopupMenu.PopupImageMenuItem(
            'Kone XP Air', 'battery-missing-symbolic', {reactive: false});
        menu.addMenuItem(this._title);
        this._detail = new PopupMenu.PopupMenuItem('', {reactive: false});
        this._detail.label.add_style_class_name('kone-battery-status');
        this._detail.label.clutter_text.line_wrap = true;
        menu.addMenuItem(this._detail);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        menu.addAction('Refresh', () => this._refresh());
        menu.connect('open-state-changed', (_menu, open) => {
            if (open)
                this._refresh();
        });
        Main.panel.addToStatusArea(this.uuid, this._indicator);
        this._refresh();
    }

    _run(args) {
        const processes = this._processes;
        return new Promise((resolve, reject) => {
            let process;
            try {
                process = Gio.Subprocess.new(
                    ['/usr/bin/python3', `${this.path}/kone_battery.py`, ...args, '--json'],
                    Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE);
            } catch (error) {
                reject(error);
                return;
            }
            let timedOut = false;
            const timeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, HELPER_TIMEOUT_MS, () => {
                processes.set(process, 0);
                timedOut = true;
                process.force_exit();
                return GLib.SOURCE_REMOVE;
            });
            processes.set(process, timeout);
            process.communicate_utf8_async(null, null, (source, result) => {
                const timer = processes.get(process);
                if (timer)
                    GLib.Source.remove(timer);
                processes.delete(process);
                try {
                    const [, stdout, stderr] = source.communicate_utf8_finish(result);
                    if (timedOut)
                        throw new Error('The receiver is not responding. Check the USB connection.');
                    let data;
                    try {
                        data = JSON.parse(stdout);
                    } catch {
                        throw new Error(stderr.trim() || 'The battery helper failed.');
                    }
                    if (!source.get_successful() || data.error) {
                        const error = new Error(data.error || stderr.trim() || 'The battery check failed.');
                        error.offline = Boolean(data.offline);
                        throw error;
                    }
                    resolve(data);
                } catch (error) {
                    reject(error);
                }
            });
        });
    }

    _schedule(seconds) {
        if (this._timer)
            GLib.Source.remove(this._timer);
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._timer = 0;
            this._refresh();
            return GLib.SOURCE_REMOVE;
        });
    }

    async _refresh() {
        if (!this._alive || this._busy)
            return;
        this._busy = true;
        const generation = this._generation;
        let next = REFRESH_SECONDS;
        try {
            const status = await this._run(['status']);
            if (!this._alive || generation !== this._generation)
                return;
            this._last = {...status, time: GLib.DateTime.new_now_local()};
            this._show(this._last, '');
        } catch (error) {
            if (!this._alive || generation !== this._generation)
                return;
            next = RETRY_SECONDS;
            this._show(this._last, error.message);
        } finally {
            if (this._alive && generation === this._generation) {
                this._busy = false;
                this._schedule(next);
            }
        }
    }

    _show(status, error) {
        const stale = Boolean(error);
        this._label.remove_style_class_name('low');
        this._label.remove_style_class_name('stale');
        if (!status) {
            this._label.text = '–';
            this._label.add_style_class_name('stale');
            this._charging.visible = false;
            this._title.label.text = 'Kone XP Air';
            this._title.setIcon('battery-missing-symbolic');
            this._detail.label.text = error;
            return;
        }
        this._label.text = `${status.battery}%`;
        if (stale)
            this._label.add_style_class_name('stale');
        else if (status.low && !status.charging)
            this._label.add_style_class_name('low');
        this._charging.visible = !stale && status.charging;
        this._title.label.text = `Kone XP Air  ${status.battery}%`;
        this._title.setIcon(batteryIconName(status.battery, !stale && status.charging));
        const time = status.time.format('%H:%M');
        const state = status.charging ? 'Charging' : 'On battery';
        this._detail.label.text = stale
            ? `${error}\nLast reading: ${status.battery}% at ${time}`
            : `${state} · Updated ${time}`;
    }

    disable() {
        this._alive = false;
        if (this._timer)
            GLib.Source.remove(this._timer);
        this._timer = 0;
        for (const [process, timeout] of this._processes) {
            if (timeout)
                GLib.Source.remove(timeout);
            process.force_exit();
        }
        this._processes.clear();
        this._indicator.destroy();
        this._indicator = null;
        this._label = null;
        this._charging = null;
        this._title = null;
        this._detail = null;
    }
}
