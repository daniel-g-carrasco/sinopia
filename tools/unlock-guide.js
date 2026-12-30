// SPDX-License-Identifier: GPL-3.0-or-later
// Native Shell guide and completed frames on the single tablet screen.
import GLib from 'gi://GLib';
import Cogl from 'gi://Cogl';
import St from 'gi://St';
import Clutter from 'gi://Clutter';

class UnlockMarkers {
    constructor(Main, display, owner) {
        this.Main = Main;
        this.display = display;
        this.owner = owner;
        this.pending = [];
        this.mode = this.powerMode();
        this.locked = Main.sessionMode.isLocked;
        this.dialog = null;
        this.prompt = null;
        this.entry = null;
        this.progress = 0;
        this.prompted = false;
        this.typing = false;
        this.failure = null;
        this.listen(display, 'g-properties-changed', () => this.updateDisplay());
        this.listen(Main.sessionMode, 'updated', () => {
            const locked = Main.sessionMode.isLocked;
            if (this.locked && !locked)
                this.mark('desktop-start');
            this.locked = locked;
            this.observeDialog();
        });
        this.listen(Main.screenShield, 'locked-changed', () => {
            if (!Main.screenShield.locked)
                this.mark('unlock-end');
            this.observeDialog();
        });
    }

    listen(source, ...signals) {
        const guarded = signals.map(signal => typeof signal !== 'function' ? signal : (...args) => {
            try {
                return signal(...args);
            } catch (error) {
                this.failure ??= error;
                return Clutter.EVENT_PROPAGATE;
            }
        });
        source?.connectObject?.(...guarded, this.owner);
    }

    powerMode() {
        return this.display.get_cached_property('PowerSaveMode')?.unpack() ?? -1;
    }

    mark(kind) {
        this.pending.push([GLib.get_monotonic_time(), kind]);
    }

    updateDisplay() {
        const mode = this.powerMode();
        if (mode === 0 && this.mode > 0)
            this.mark('panel-on');
        else if (mode > 0 && this.mode === 0)
            this.mark('panel-off');
        this.mode = mode;
    }

    observeDialog() {
        const dialog = this.Main.screenShield?._dialog ?? null;
        if (dialog !== this.dialog) {
            this.dialog = dialog;
            this.progress = dialog?._adjustment?.value ?? 0;
            this.listen(dialog?._adjustment, 'notify::value', adjustment => {
                if (this.dialog !== dialog)
                    return;
                const current = adjustment.value;
                if (this.progress === 0 && current > 0)
                    this.mark('lift-start');
                if (this.progress < 1 && current >= 1)
                    this.mark('lift-end');
                if (this.progress > 0 && current === 0)
                    this.mark('lift-cancel');
                this.progress = current;
                this.observePrompt();
            });
        }
        this.observePrompt();
    }

    observePrompt() {
        const prompt = this.dialog?._authPrompt ?? null;
        if (prompt !== this.prompt) {
            this.prompt = prompt;
            this.prompted = false;
            this.typing = false;
            if (prompt) {
                this.listen(prompt, 'prompted', () => this.promptVisible(prompt),
                    'next', () => {
                        if (this.prompt === prompt) {
                            this.mark('submitted');
                            this.typing = false;
                        }
                    },
                    'reset', () => {
                        if (this.prompt === prompt) {
                            this.prompted = false;
                            this.typing = false;
                        }
                    },
                    'verification-complete', () => {
                        if (this.prompt === prompt)
                            this.mark('auth-success');
                    },
                    'captured-event', (_actor, event) => {
                        if (event.type() === Clutter.EventType.KEY_PRESS)
                            this.firstInput(prompt);
                        return Clutter.EVENT_PROPAGATE;
                    });
            }
        }
        this.promptVisible(prompt);
        // The on-screen keyboard can edit the entry without a key event.
        const entry = prompt?._entry ?? null;
        if (entry !== this.entry) {
            this.entry = entry;
            this.listen(entry?.clutter_text, 'insert-text', () => {
                if (this.entry === entry && entry.reactive)
                    this.firstInput(prompt);
            });
        }
    }

    promptVisible(prompt) {
        if (prompt && this.prompt === prompt && !this.prompted &&
            this.dialog?._promptBox?.visible && prompt._entryArea?.visible) {
            this.prompted = true;
            this.mark('prompt');
        }
    }

    firstInput(prompt) {
        if (this.prompt === prompt && this.Main.sessionMode.isLocked && this.prompted && !this.typing) {
            this.typing = true;
            this.mark('typing-start');
        }
    }

    drain() {
        if (this.failure)
            throw this.failure;
        this.updateDisplay();
        this.observeDialog();
        return this.pending.splice(0);
    }
}

export async function collectUnlock(Main, display, exchange, wait, tick) {
    const monitor = Main.layoutManager.primaryMonitor;
    const label = new St.Label({
        reactive: false, can_focus: false,
        style: 'font-size: 22px; font-weight: bold; color: white; text-align: center;',
    });
    label.clutter_text.line_wrap = true;
    const guide = new St.Bin({
        child: label, reactive: false, can_focus: false, visible: false,
        style: 'background-color: #20232a; border-radius: 16px; padding: 18px;',
        x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER,
    });
    const width = Math.min(640, monitor.width * .8);
    const height = 124;
    guide.set_position(monitor.x + (monitor.width - width) / 2, monitor.y + Math.min(96, monitor.height * .12));
    guide.set_size(width, height);

    let paintId = 0;
    let painted = false;
    let presented = false;
    let failure = null;
    let frames = [];
    let onscreen = null;
    let frameClosure = null;
    try {
        const markers = new UnlockMarkers(Main, display, guide);
        paintId = global.stage.connect('after-paint', (_stage, view) => {
            try {
                const target = view.get_onscreen();
                if (!(target instanceof Cogl.Onscreen))
                    return;
                painted ||= guide.mapped;
                if (target === onscreen)
                    return;
                if (frameClosure) {
                    onscreen.remove_frame_callback(frameClosure);
                    frameClosure = null;
                }
                onscreen = target;
                frameClosure = target.add_frame_callback((_onscreen, event, info) => {
                    try {
                        if (event !== Cogl.FrameEvent.COMPLETE || info.get_is_discarded() || !info.is_vsync())
                            return;
                        presented ||= painted && guide.mapped;
                        if (frames.length >= 1024) {
                            failure = new Error('The unlock compositor feedback exceeded its queue');
                            return;
                        }
                        frames.push([GLib.get_monotonic_time(),
                            info.is_hw_clock() ? Math.max(0, info.get_presentation_time_us()) : 0,
                            info.get_refresh_rate() || view.get_refresh_rate()]);
                    } catch (error) {
                        failure ??= error;
                    }
                });
            } catch (error) {
                failure = error;
            }
        });
        Main.layoutManager.addTopChrome(guide);
        let last = '';
        while (true) {
            if (failure)
                throw failure;
            if (Main.layoutManager.monitors.length !== 1)
                throw new Error('The unlock trial requires the tablet panel alone');
            const batch = frames;
            frames = [];
            const edges = markers.drain();
            const [running, message] = await exchange(new GLib.Variant('(ibbba(ttd)a(ts))',
                [markers.mode, Main.sessionMode.isLocked, guide.mapped, presented, batch, edges]));
            if (!running)
                break;
            if (message !== last) {
                if (message) {
                    label.text = message;
                    guide.show();
                } else {
                    guide.hide();
                }
                last = message;
            }
            await wait(Math.max(100, tick));
        }
    } finally {
        try {
            if (paintId)
                global.stage.disconnect(paintId);
            if (frameClosure)
                onscreen.remove_frame_callback(frameClosure);
        } finally {
            guide.destroy();
        }
    }
}
