// SPDX-License-Identifier: GPL-3.0-or-later
// Imported locally from Looking Glass. The lease removes all hooks on exit.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Config from 'resource:///org/gnome/shell/misc/config.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const IFACE = 'org.sinopia.BrightnessTrial';
const PATH = '/org/sinopia/BrightnessTrial';
const moduleName = Gio.File.new_for_uri(import.meta.url).get_basename().replace(/\.js$/, '');
const ADDRESS = `unix:path=/run/sinopia-brightness/${moduleName}.sock`;
const DISPLAY = 'org.gnome.Mutter.DisplayConfig';
let attached = false;

function connect() {
    return new Promise((resolve, reject) => {
        Gio.DBusConnection.new_for_address(ADDRESS, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT,
            null, null, (_object, result) => {
                try {
                    resolve(Gio.DBusConnection.new_for_address_finish(result));
                } catch (error) {
                    reject(error);
                }
            });
    });
}

function call(peer, method, parameters = null) {
    return new Promise((resolve, reject) => {
        peer.call(null, PATH, IFACE, method, parameters, null, Gio.DBusCallFlags.NONE,
            500, null, (connection, result) => {
                try {
                    resolve(connection.call_finish(result).deepUnpack());
                } catch (error) {
                    reject(error);
                }
            });
    });
}

function idleWait(ms) {
    return new Promise(resolve => {
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
            resolve();
            return GLib.SOURCE_REMOVE;
        });
    });
}

function displayConfig() {
    return new Promise((resolve, reject) => {
        Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START,
            null, DISPLAY, '/org/gnome/Mutter/DisplayConfig', DISPLAY, null, (_object, result) => {
                try {
                    resolve(Gio.DBusProxy.new_for_bus_finish(result));
                } catch (error) {
                    reject(error);
                }
            });
    });
}

function panelScale(manager, display, connector, maximum) {
    const [scale] = manager.scales;
    if (manager.scales.length !== 1 || !manager.globalScale)
        return null;
    const [, backlights] = display.get_cached_property('Backlight')?.recursiveUnpack() ?? [];
    const active = backlights?.filter(backlight => backlight.active);
    return active?.length === 1 && active[0].connector === connector &&
        active[0].max === maximum ? scale : null;
}

function displayIsOn(display) {
    return display.get_cached_property('PowerSaveMode')?.unpack() === 0;
}

function reflect(manager, scale, globalScale, level, panelLevel = level) {
    const previous = manager._inhibitUpdates;
    manager._inhibitUpdates = true;
    try {
        scale.value = panelLevel;
        globalScale.value = level;
    } finally {
        manager._inhibitUpdates = previous;
    }
}

class Lease {
    constructor(manager, scale, settings, keys, original) {
        this.manager = manager;
        this.scale = scale;
        this.globalScale = manager.globalScale;
        this.settings = settings;
        this.keys = keys;
        this.original = original;
        this.saved = [this.globalScale.value, scale.value, manager.autoBrightnessTarget, manager.dimming];
        this.patches = [];
        this.manual = -1;
        this.signal = 0;
    }

    patch(target, key, value) {
        if (typeof target[key] !== 'function')
            throw new Error(`The GNOME Shell brightness hook ${key} is unavailable`);
        const descriptor = Object.getOwnPropertyDescriptor(target, key);
        this.patches.push(() => {
            if (descriptor)
                Object.defineProperty(target, key, descriptor);
            else
                delete target[key];
        });
        target[key] = value;
    }

    takeover() {
        const {manager, settings} = this;
        if (manager._saveBrightnessId || manager._inhibitUpdates)
            throw new Error('Wait for the pending GNOME brightness update');
        const proto = Object.getPrototypeOf(this.scale);
        // Patch the scale class so newly constructed scales cannot write during a topology change.
        this.patch(proto, 'setBacklight', () => {});
        this.patch(proto, 'syncWithBacklight', () => false);
        this.patch(manager, '_saveBrightnesses', () => {});
        this.signal = manager.connect('user-update', () => {
            this.manual = this.globalScale.value;
        });
        for (const key of this.keys) {
            if (!settings.set_boolean(key, false) || settings.get_boolean(key))
                throw new Error('Could not suspend the GNOME brightness policy');
        }
        Gio.Settings.sync();
        manager.autoBrightnessTarget = -1;
        manager.dimming = false;
    }

    restore() {
        const [globalLevel, monitorLevel, ambient, dimming] = this.saved;
        const {manager} = this;
        try {
            if (this.signal)
                manager.disconnect(this.signal);
            if (this.patches.length && manager.scales.includes(this.scale) && manager.globalScale === this.globalScale) {
                reflect(manager, this.scale, this.globalScale, globalLevel, monitorLevel);
                // Keep the write and save hooks suspended while bringing back the Shell model.
                manager.autoBrightnessTarget = ambient;
                manager.dimming = dimming;
            }
        } finally {
            for (const undo of this.patches.reverse())
                undo();
            this.keys.forEach((key, index) => {
                const saved = this.original[index];
                if (saved === -1)
                    this.settings.reset(key);
                else
                    this.settings.set_boolean(key, Boolean(saved));
            });
            Gio.Settings.sync();
        }
        return this.keys.every((key, index) => userValue(this.settings, key) === this.original[index]);
    }
}

function userValue(settings, key) {
    const value = settings.get_user_value(key);
    return value ? Number(value.unpack()) : -1;
}

async function serveBrightness(peer, display, config) {
    const [adaptive, tick, connector, maximum, schema, keys] = config;
    const manager = Main.brightnessManager;
    const scale = panelScale(manager, display, connector, maximum);
    if (!scale)
        throw new Error('Exactly one display with the expected Sinopia backlight is required');
    const settings = new Gio.Settings({schema_id: schema});
    const original = keys.map(key => userValue(settings, key));
    const blanking = new Gio.Settings({schema_id: 'org.gnome.desktop.session'}).get_uint('idle-delay');
    const idleCap = settings.get_int('idle-brightness') / 100;
    const lease = adaptive ? new Lease(manager, scale, settings, keys, original) : null;
    const idle = global.backend.get_core_idle_monitor();
    const globalScale = manager.globalScale;

    try {
        await call(peer, 'Begin', new GLib.Variant('(aiud)', [original, blanking, idleCap]));
        lease?.takeover();
        while (true) {
            const live = displayIsOn(display) && !Main.sessionMode.isLocked &&
                panelScale(manager, display, connector, maximum) === scale && manager.globalScale === globalScale &&
                (!lease || keys.every(key => !settings.get_boolean(key)));
            const manual = lease?.manual ?? -1;
            if (lease)
                lease.manual = -1;
            const [running, level] = await call(peer, 'Exchange',
                new GLib.Variant('(bddd)', [live, idle.get_idletime() / 1000, globalScale.value, manual]));
            if (!running)
                break;
            if (lease && level >= 0 && lease.manual < 0 && Math.abs(globalScale.value - level) > 0.00001)
                reflect(manager, scale, globalScale, level);
            await idleWait(tick);
        }
    } catch (error) {
        await reportFailure(peer, error);
    } finally {
        if (lease && !lease.restore())
            throw new Error('Could not restore the Shell brightness policy');
    }
}

async function reportFailure(peer, error) {
    const message = error?.message ?? String(error);
    try {
        await call(peer, 'Failed', new GLib.Variant('(s)', [message]));
    } catch {
        console.warn(`Sinopia Shell trial ended: ${message}`);
    }
}

async function runTrial(peer) {
    let restored = false;
    try {
        if (Config.PACKAGE_VERSION !== '51.2')
            throw new Error('This prototype requires GNOME Shell 51.2');
        const display = await displayConfig();
        if (!displayIsOn(display) || Main.sessionMode.isLocked)
            throw new Error('Unlock GNOME with the display on first');
        const [unlock, unlockModule] = await call(peer, 'GetUnlock');
        const config = await call(peer, 'GetTrial');
        if (unlock) {
            const {collectUnlock} = await import(unlockModule);
            await collectUnlock(Main, display, params => call(peer, 'Guide', params), idleWait, config[1]);
        } else {
            await serveBrightness(peer, display, config);
        }
        restored = true;
    } catch (error) {
        await reportFailure(peer, error);
    } finally {
        try {
            await call(peer, 'Restored', new GLib.Variant('(b)', [restored]));
        } catch {
            // The supervisor may have exited and already performed fallback restoration.
        } finally {
            attached = false;
            peer.close(null, null);
        }
    }
}

export async function attach() {
    const historyKey = 'looking-glass-history';
    const command = `await (await import('${import.meta.url}')).attach()`;
    const history = global.settings?.get_strv(historyKey);
    if (history?.at(-1) === command)
        global.settings.set_strv(historyKey, history.slice(0, -1));
    if (attached)
        throw new Error('The Sinopia Shell adapter is already attached');
    attached = true;
    try {
        const peer = await connect();
        runTrial(peer).catch(error => console.warn(`Sinopia Shell cleanup failed: ${error.message}`));
        return 'Sinopia Shell adapter connected.';
    } catch (error) {
        attached = false;
        throw error;
    }
}
