# Measuring automatic brightness and unlock latency

## What GNOME 51 does

Sources inspected are upstream GNOME Shell **51.2**, Mutter **51.2** and
gnome-settings-daemon **51.1**. The Settings Daemon upstream 51 tags found
for this check stop at 51.1. The tablet's Settings Daemon and Mutter RPM builds
have yet to be confirmed. The reported Shell version is 51.2.

| Stage | Verified in upstream source |
|---|---|
| Ambient sensor and curve | The Settings Daemon power plugin claims the sensor only when brightness control exists, the session is active, the screen is unblanked and `ambient-enabled` is enabled. It ignores readings ≤0. With baseline lux `L₀`, it forms a relative target `clamp(L / (1.5 × L₀), 0, 1)`. The baseline comes from the first valid reading after a normalization request. A manual brightness change and successful dimming changes request a new baseline. [gnome-settings-daemon 51.1, gsd-power-manager.c](https://github.com/GNOME/gnome-settings-daemon/blob/4a75955f7481e2bb19fa73fa67456e83d67e8563/plugins/power/gsd-power-manager.c#L2980-L3094) |
| Filtering and application | The power plugin smooths the normalized target with a time-weighted average at 0.1 Hz. The time constant is about 1.59 s. For elapsed time Δt, the new-reading weight is Δt/(τ+Δt). Target updates are at least 100 ms apart and depend on incoming sensor events. The first valid target starts at about 2/3 when the accumulator has no positive value. [Timing and normalization constants](https://github.com/GNOME/gnome-settings-daemon/blob/4a75955f7481e2bb19fa73fa67456e83d67e8563/plugins/power/gsd-power-manager.c#L85-L100) |
| User slider | Shell applies `clamp(autoTarget + monitorScale − 0.5, 0, 1)` when auto is active. Without auto it uses the monitor scale directly. An idle-dimming cap can apply afterwards. Quick Settings binds its thumb to the global scale, which tracks the largest monitor scale. An ambient target update writes the backlight through that calculation without changing the user scale. The fixed thumb during ambient changes is therefore by design. [GNOME Shell 51.2, brightnessManager.js](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/js/misc/brightnessManager.js#L309-L391) · [Quick Settings binding](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/js/ui/status/brightness.js#L57-L90) |
| Minimum, steps and motion | Mutter's sysfs backlight sets minimum `max(1, max_brightness / 100)` with integer division. There is a special case for raw devices below 99. Shell maps the relative value linearly across this integer range. The panel max of 300 gives a minimum of 3 in this path. Pointer drag changes the scale continuously within the slider geometry. Its scroll step is 0.02 and its arrow step is 0.10. The Shell brightness keybindings use up to 20 steps, typically 0.05 on this panel. That step size does not quantize ambient targets. Shell changes the target on assignment without an animation in this path. Mutter coalesces pending integer writes and uses logind or its helper. There is no separate per-frame backlight ramp here. [Mutter 51.2 sysfs range](https://github.com/GNOME/mutter/blob/4613adac57f34b58e1c9b7637b81767d86940ad0/src/backends/meta-backlight-sysfs.c#L239-L274) · [Mutter write queue](https://github.com/GNOME/mutter/blob/4613adac57f34b58e1c9b7637b81767d86940ad0/src/backends/meta-backlight.c#L147-L222) · [GNOME Shell scale and backlight mapping](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/js/misc/brightnessManager.js#L440-L485) · [Slider input](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/js/ui/slider.js#L171-L223) |

### What the four readings establish

On 30 December, covering both bezel sensors brought the single hub value
offered to GNOME to 0.4 lux. Covering just the short-edge sensor did not
produce the same dark input. That supports the owner's observed
brighter-sensor behavior without identifying the hub's combining algorithm.
The two sensors sit in the bezel. See “Where the light sensors are” in the [hardware notes](hardware.md#41-sensors-rotation-and-light-reach-gnome).

Let `s` be the manual scale and `a` the **filtered** automatic target.
Before integer conversion and with no idle cap, the raw target is
`3 + 297 × clamp(a + s − 0.5, 0, 1)`. The estimates below account for
integer quantization and do not assume the same baseline in separate trials.

| Panel reading reported by the owner | What follows from the model |
|---|---|
| **300** at about 30 lux, auto on | The automatic and manual terms can saturate at the upper end if `a + s ≥ 1.5`. The slider was not noted in this observation. |
| **232** at 0.4 lux, auto on | With no idle cap, the effective scale was about 0.77, so `a + s ≈ 1.27`. There is no 232 floor. A settled 0.4 lux against a fixed 30 lux reference would give `a ≈ 0.009`, and even a slider at 1 would reach only about 154. Renormalization, a carried-over filtered target or frozen updates can account for the difference. For instance, rebaselining near 0.4 lux gives `a ≈ 0.67`, and `s ≈ 0.60` would give about 232 and still allow 300 in room light. Neither the baseline nor that slider value was observed. |
| **52** at about 30 lux, auto on and slider at zero | A normalized target near 2/3 gives `3 + 297 × (2/3 − 1/2) ≈ 52.5`. Re-normalization at the manual move is consistent with that number. This is not a fixed lower bound. |
| **3** with auto off and slider at zero | The minimum exported by Mutter for the 300-step sysfs device. The owner separately verified that the panel accepts 1. Stock Shell through this backend cannot reach 1. |

The **300 ↔ 92** jump fits the separate idle cap. At 30%, `3 + 297 × 0.30 ≈ 92`.
GNOME applies and removes this cap on idle/active transitions. The owner
also observed a dropped light claim while the panel was attenuated. The
Settings Daemon claim predicate checks **blanking** rather than the dim
cap itself. R01's 92 samples coincide with logical `PowerSaveMode=3`
whenever that property was available. Treat the observed frozen lux as
loss of the sensor claim in that state, without attributing it to a
cap-only transition. The display state and `ClaimLight` sequence still
need a guided run if the two transitions are to be separated.
[Dim and blank state transitions](https://github.com/GNOME/gnome-settings-daemon/blob/4a75955f7481e2bb19fa73fa67456e83d67e8563/plugins/power/gsd-power-manager.c#L1880-L1953) · [Light claim and monitor blanking](https://github.com/GNOME/gnome-settings-daemon/blob/4a75955f7481e2bb19fa73fa67456e83d67e8563/plugins/power/gsd-power-manager.c#L1344-L1436)

In the unguided brightness run, there were 450 panel samples and one
92→300 transition at 31.008 s. There were 21 offered-lux changes, 13 raw
lux samples and no saved slider samples. That run does not time the
owner's cover and uncover actions. In the unlock run all 450 samples
reported `LockedHint=false`, with no screen-on edge, resume indication
or frame counts. Neither run supports a latency conclusion.

A separate 90 s tablet recording analysed for R03 contains 450 samples
and four screen-on to unlock intervals of 6.600 to 8.398 s, including the
gesture, password entry and authentication. GNOME Shell used at least 90%
of one core in 33 of 148 samples across those intervals and in 2 of 228
samples with the screen on and the session unlocked. There were no
presentation or PAM timestamps. The intervals measure the whole interaction.
The effect of the R03 comparisons on unlock stutter remains to be measured.

## Desktop feel trials

Copy the desktop-feel R02 delivery to `/run/desktop-feel_R02` using the
[tablet runner](tablet-trials.md). Start with the panel on and the
session unlocked. The protocols below describe timing and restoration.

| Exact laptop command | Time | Expected report | Owner at the controls |
|---|---:|---|---|
| `tools/tablet-run.sh run --filtered-journal 90 /run/desktop-feel_R02/tools/desktop-feel.py brightness 60` | 60 s sampled, 90 s limit | Raw hub lux where logged, offered lux, panel values, saved slider scale and settling summary. | Yes. Follow both cover/uncover cues in the window. |
| `tools/tablet-run.sh run --filtered-journal 90 /run/desktop-feel_R02/tools/desktop-feel.py unlock 60` | 60 s sampled, 90 s limit | Panel and resume timing, CPU/GPU clocks and governors, per-process CPU, passive frame events if available and slowest intervals. | Yes. Screen off on cue, count to five, then screen on and unlock normally. |
| `tools/tablet-run.sh run --filtered-journal 250 /run/desktop-feel_R02/tools/desktop-feel.py idle-dim-control 210` | 210 s sampled, 250 s limit | Idle-dimming control at the current settings. | Leave the display idle after the countdown. |
| `tools/tablet-run.sh run --filtered-journal 250 /run/desktop-feel_R02/tools/desktop-feel.py idle-dim-preview 210` | 210 s sampled, 250 s limit | Same conditions with idle dim temporarily off, followed by verified settings restoration. | Leave the display idle after the countdown. |

### Adaptive brightness preview

With the cable connected, run `tools/tablet-run.sh prepare` and then
`tools/tablet-run.sh copy /path/to/delivery_R07 desktop-feel_R07`
once per boot. Start with the tablet's GNOME Shell 51.2 desktop unlocked,
the display on and any menus or dialogs closed. The launcher attaches the
adapter automatically through a temporary virtual keyboard. Leave the
tablet untouched until the guided window opens. It supports the standard
US and Italian XKB layouts. It reports an error for an unknown active
layout, custom XKB options or ambiguous per-window switching.

Run the four trials below in order. Keep the same room light, brightness
before launch and power profile for each pair. The idle pair assumes
normal GNOME idle dimming is enabled, the power profile is Balanced, and
the session blanking delay is 300 s. Start the before and after runs with
both sensors uncovered.

| Exact laptop command | Time | Expected report | Owner at the controls |
|---|---:|---|---|
| `tools/tablet-run.sh run --filtered-journal 165 /run/desktop-feel_R07/tools/brightness-preview.py light-control 60` | 60 s sampled, 165 s limit | GNOME baseline with the live Shell slider, offered lux and panel readings. | Yes. Cover both sensors at +12 s, set the slider to zero at +30 s, uncover at +42 s. |
| `tools/tablet-run.sh run --filtered-journal 165 /run/desktop-feel_R07/tools/brightness-preview.py light-adaptive 60` | 60 s sampled, 165 s limit | Sinopia curve and live slider. Check raw level 1 in the covered zero-slider phase and the rise on uncovering. The manual correction stays applied as the light changes. | Yes. Repeat the same sequence. |
| `tools/tablet-run.sh run --filtered-journal 320 /run/desktop-feel_R07/tools/brightness-preview.py idle-control 210` | 210 s sampled, 320 s limit | GNOME idle dimming and return on touch with the live slider and measured step sizes. | Yes. Keep still through idle dimming, then touch once on the window cue near +179 s. |
| `tools/tablet-run.sh run --filtered-journal 320 /run/desktop-feel_R07/tools/brightness-preview.py idle-adaptive 210` | 210 s sampled, 320 s limit | The same idle comparison with both edges ramped. Look for more than one panel step on each edge. | Yes. Repeat the same sequence. |

Use `brightness-summary.json` or `idle-dim-control-summary.json` for step
sizes and settling. The zero-slider summary lists the minimum requested and
actual backlight. The ambient pair includes separate cover, zero and uncover
phases. In the idle pair, `idle-threshold` uses the session idle counter and
`user-active` marks its reset. The planned touch has its own timestamp.
Check `brightness-preview-result.json` for `shell_attach_exit` and the panel
and settings restore results. For an attachment failure, read `stderr.txt`
in the collected reports. A stopped trial relinquishes control on screen
lock, blanking or a display change. See the [preview internals](#session-only-adaptive-brightness-preview).

## Brightness protocol

Copy the delivery once per boot with
`tools/tablet-run.sh copy /path/to/delivery_R02 desktop-feel_R02`.
Start with the panel on and the GNOME desktop unlocked. The probe requires
GTK 4 introspection already available in the session. A small GTK
Wayland window gives a five-second lead-in, then shows when to cover
**both** sensors and when to uncover them. Keep the slider still. For
60 s the two action cues are at +15 s and +30 s. The same tablet clock
drives the window and measurement. There are no notifications, idle
inhibitors or synthetic input. An ordinary window keeps the instruction
visible in the desktop even when notification banners are disabled.
It may draw a small surface during the light trial. Keep its placement
and the rest of the scene comparable between runs.

- `brightness-samples.jsonl` samples the offered D-Bus `LightLevel` in lux,
  requested and actual panel values, maximum, logical power state, and the
  last saved slider scale for a single monitor. `offered_last_change_age_s`
  is relative to an observed D-Bus change during this run. Null indicates
  that none was observed yet. If automatic brightness is off, the sensor
  may be unclaimed and its D-Bus value stale.
- `brightness-events.jsonl` contains raw lux from the existing Samsung hub
  log. `light_sensor(5)` normally prints the latest sample roughly every
  five seconds while enabled. The early `Light Sensor: lux=` messages cover
  up to three events after enable. The report keeps both the log time and
  the sensor's clock when provided. It omits duplicates of the same timestamp.
  A stock file called `lux` contains six sensor channels, and opening IIO as
  a second reader would compete with `sinopia-sensors`. The probe does not
  read the factory `debug_info` endpoint, which issues a hub request. If
  this boot exposes no relevant raw messages, the raw series is empty.
  See Samsung `sensor/light.c:259–285`, `debug/shub_debug.c:47,106–118,163`,
  `sensormanager/shub_sensor_manager.c:480–509` and
  `factory/light/light_factory.c:94–122,610–627` in the local 6.6 source.
- The slider is inferred from GNOME Shell's serialized user scale,
  `$XDG_DATA_HOME/gnome-shell/brightnesses` with the usual default
  `~/.local/share`. The probe exports the numeric scale alone. The values
  are saved asynchronously after a 300 ms debounce. Missing data or
  multiple saved monitors produce null. All saved-slider samples were null in the
  previous report. GNOME Shell's brightness D-Bus
  interface exposes a change signal and availability but no numeric slider
  getter. The serialized scale is suitable for the single-panel fixed-thumb
  test. It is not a frame-by-frame measurement of finger motion.
  [Shell state writer](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/src/shell-global.c#L1524-L1582) · [Shell brightness state and debounce](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/js/misc/brightnessManager.js#L200-L251) · [Shell D-Bus interface](https://github.com/GNOME/gnome-shell/blob/c3d48039cc35374cd00f05bdb3b36a17809d59a8/data/dbus-interfaces/org.gnome.Shell.Brightness.xml)
- `brightness-summary.json` reports sample counts, observed changes, and
  the median and largest absolute steps per channel. A settled phase requires a
  detected change and an unchanged two-second tail. It reports elapsed time
  from the planned cue and from the first observed change. Cue time is an
  operator instruction, not a sensor-derived contact instant. Raw hub
  samples are too sparse for that settling calculation.

### Ways to approach Android behavior

The score is fit for the owner’s full request on a five-point scale.
The table records the R02 assessment. R04 prototypes the service with a Shell
adapter in the current session. Deployment is a separate decision.

| Route | Advantages | Costs and gaps | Update risk | Fit |
|---|---|---|---|---:|
| Settings only, with optional tuning of the existing SensorProxy filter later | `idle-dim=false` isolates the abrupt idle cap today. Retains Shell permissions and control. Sensor-side smoothing can reduce noisy target changes. | Disabling dim removes the cap instead of animating it. GNOME still renormalizes ambient light, the slider remains a bias, and Mutter still clamps to 3. | Low for settings and the published SensorProxy interface. | 2/5 |
| Shell extension | A single per-display policy can apply a calibrated curve, preserve manual offset separately, bind the thumb to the effective target, and animate idle and active transitions. It can temporarily disable GNOME auto after restoring the setting on exit. | Requires integration with private brightness manager methods, explicit precedence and idle/lock handling. The normal Mutter backend still clamps to 3. Reaching 1 requires a supported backend change or a separately authorized writer that Shell does not override. | High across GNOME releases, including 51 point updates that touch private APIs. | 3/5 |
| Sinopia service replacing GNOME automatic brightness | Owns lux reference, bounded relative offset, minimum, hysteresis and ramp. Can target raw 1 once it owns panel writes. Hardware-specific policy can remain optional. | A service alone cannot make the native slider track the effective target. With GNOME auto disabled, Shell still writes panel levels at manual/idle changes. Requires a single-writer hand-off, a Shell adapter to distinguish user input and a safe restore path across blanking, resume and restart. | Medium for a stable privileged interface, high if service couples to private Shell internals. | 4/5 with the Shell adapter |
| Upstream GNOME design in Settings Daemon, Shell and Mutter | Separate auto curve and manual preference, update the effective thumb, ramp active and idle targets through one owner, and allow a panel-specific safe minimum. A merged public design will age best. | Requires agreement on UX and minimum across devices, tests for multiple displays and wake/blank, and release time. Carrying unmerged patches adds maintenance. | Low once merged, medium while carrying a downstream patch. | 5/5 |

**Recommendation:** repeat the guided baseline at two lever settings, then
run the reversible settings comparator below. For Daniel's full desired
behavior, favor one GNOME-facing writer and an explicit manual correction
over a parallel sysfs service. A future short Shell integration can test
UX while the safe lower-bound interface is discussed upstream. The
per-device curve, thumb and backlight writer remain a decision for Daniel.

#### Temporary settings comparator

Start each run with the panel on, in matching light, with the same manual
scale and power profile. Let the owner wake the screen with a touch before
launch, then leave it alone. The following windows cover the normal dimming
point when idle-delay is 300 s. Allow a longer window or note if your
settings put dim outside the sampled time. Normal dimming uses half the
idle-delay, with exceptions including power saver. Blanking and lock stay
enabled. [Idle watch selection](https://github.com/GNOME/gnome-settings-daemon/blob/4a75955f7481e2bb19fa73fa67456e83d67e8563/plugins/power/gsd-power-manager.c#L2102-L2126)

Only `idle-dim-preview` temporarily changes one session setting,
`org.gnome.settings-daemon.plugins.power idle-dim`. The child saves
the original user variant, restores it after the run, on ordinary
interruption or on closing its window, and checks the restored value.
An unset user variant is reset, so that the original default applies.
The report includes the original effective value and
`idle_dim_restored`. Forced termination such as SIGKILL or sudden power
loss can bypass cleanup. If restoration is unconfirmed, check the desktop
setting before starting another run. This comparator isolates the idle
jump. It does not install an extension or a replacement light service.

## Unlock protocol

The [R07 run commands](#unlock-comparisons) attach the
guide inside GNOME Shell during the unlocked session. The guide is placed
above other windows and has no interaction region. The sampler requires
a mapped guide and an onscreen presentation notification before it
starts. It reports a startup error if that confirmation is missing.
Switch the panel off at the cue, count to five, then turn it on, swipe
up and unlock. Repeat four times and leave the final screen on.
The overlay is non-reactive and stays above the lock shield when the
display is lit. During a locked phase it shows one static instruction
rather than a countdown. GNOME Shell reports attachment and rendering
errors on the private trial channel. Both modules load under fresh names
on each attempt. The cable can inhibit system suspend, so treat
display-only wake as a separate condition.

- `unlock-samples.jsonl` includes Mutter `PowerSaveMode`, the panel's
  actual/requested values and `bl_power`, and the session's logind
  `LockedHint`. The compositor screen-on edge follows Mutter's logical power
  indication. When state from the Shell guide is stale, the sampler
  leaves the state unknown. The frame window endpoints are subject to
  the Shell batch and 200 ms sampling interval.
- CPU frequencies in kHz are recorded by policy, using `cpuinfo_cur_freq`
  when available and `scaling_cur_freq` otherwise. Each row says which one
  it used. The policy's effective minimum and the Exynos user request
  are separate fields. Last CPU and policy refer to the Shell leader
  when read, not its residency across a sample. The runnable wait delta
  is only captured when scheduler statistics are already enabled.
  CPU percentages are derived from deltas of process CPU ticks
  against monotonic time, where 100% is one logical core. They cover GNOME
  Shell, GDM, and identified Sinopia services, with anonymous process slots.
  Neither load average nor the time a thread spends sleeping is a CPU
  measurement. GPU frequencies in Hz come from a DRM GPU's devfreq (with
  governor) or an AMD DPM level when exposed. The latter does not supply a
  governor name. Runtime-suspended devices are left unread for their current
  frequency to avoid querying an idle engine.
- `unlock-events.jsonl` contains only classified journal and kernel events
  from the time window, plus logind sleep signals. The sample timeline uses
  boot time, which includes suspend, and monotonic time, which does not.
  Journal reception times are aligned by wall time, so avoid changing the
  clock during a run. Kernel suspend mode is kept when explicitly logged.
  [Linux clock semantics](https://man7.org/linux/man-pages/man2/clock_gettime.2.html)
- `unlock-presented.jsonl` contains Cogl onscreen completion feedback
  for the active tablet output, with discarded frames and non-vsync
  fallback completions excluded. Presentation times come from valid,
  monotonic hardware timestamps when the entire unlock window supports
  them. For the other windows the summary uses the actual compositor
  callback times and labels them accordingly. Callback times may
  include compositor scheduling delay.
  [Cogl callbacks](https://github.com/GNOME/mutter/blob/4613adac57f34b58e1c9b7637b81767d86940ad0/cogl/cogl/cogl-onscreen.h#L298-L354)
- `unlock-summary.json` reports presentation counts and classified gaps
  through one second after unlock, bounded by the next screen-off. The
  percentages exclude pauses longer than 250 ms. Shell markers separate
  wake to first frame, lift, typing and the desktop transition, where
  observed. For gaps above 50 ms within the lift or desktop transition,
  it lists the nearest leader CPU policy frequency and Shell load from
  the sampler. `unlock-phases.jsonl` contains timings alone. The observer
  records a first input-activity marker without reading key values or
  entry text, and keeps no individual keystroke or screen content.

## Unlock comparisons

After a reboot run `tools/tablet-run.sh prepare` and copy the kit with
`tools/tablet-run.sh copy /path/to/delivery_R07 desktop-feel_R07`.
Start on the unlocked GNOME Shell 51.2 desktop with the display on and
menus closed. The adapter loads automatically as in the brightness
preview. Follow the Shell guide when it appears. Keep the same power
source, display settings and swipe pace. Repeat four cycles, then leave
the screen on. Run baseline, CPU floor, CPU governor, then input
priority. Repeat the baseline before repeating a promising comparison.
The other rows are controls and optional comparisons.

| Exact laptop command | Time | Expected report | Owner at the controls |
|---|---:|---|---|
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90` | 90 s, 145 s limit | Baseline with last Shell leader CPU and policy, available scheduler counters and compositor presentation timing. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment shell-uclamp` | 90 s, 145 s limit | Raised Shell leader utilization clamp if possible. Check effective clamp, CPU, animation and verified restoration. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment cpu-floor` | 90 s, 145 s limit | Exynos `user_min_freq` PM QoS floor near 60% of each current cap when supported. Compare observed clocks and animation. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment gpu-delay` | 90 s, 145 s limit | Greatly delays short GPU idle transitions if the driver exposes a shorter autosuspend delay. Check runtime state and animation. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment gpu-awake` | 90 s, 145 s limit | GPU runtime autosuspend disabled for the trial. Use when the delay experiment cannot distinguish the effect. Compare the observed runtime states. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment cpu-governor` | 90 s, 145 s limit | `performance` on all CPU policies if available. Compare with the floor test and check all governors after exit. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment input-priority` | 90 s, 145 s limit | Increases the input service nice value by up to 5 while keeping the service active. Compare the first half-second and touch response. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 145 /run/desktop-feel_R07/tools/desktop-feel.py unlock 90 --experiment auth-pause` | 90 s, 145 s limit | Control with a five-second pause at the password prompt. Observe timing before typing and after confirmation separately. No authentication settings are changed. | Yes, four cycles with the deliberate pause. |

Check `unlock-guide-result.json` for `guide_mapped` and `guide_presented`.
The sampler starts after the compositor confirms both. The guide remains
visible on the lit lock screen without intercepting touch. If the Shell
aborts, `shell_error` gives its diagnostic. The same report includes
`shell_brightness_diagnostics` with counts of the two known native
brightness errors, or null if the journal was unavailable. In
`unlock-experiment.json` check `completed`, any `no_change` flag and
`before`, `applied` and `restored` for every changed setting. CPU floor
refuses to write if any policy lacks the Exynos user request. A handled
interruption restores experimental settings. Run one comparison at a time.

`unlock-summary.json` reports compositor presentations from screen-on to
one second after unlock, bounded by the next screen-off. At nominal 90 Hz
it classifies gaps up to 1.5 periods as fluid, below 4.5 periods as skipped,
50–250 ms as stutters, and longer than 250 ms as pauses, excluded from the
percentages. It reports the timing source and observed refresh rates.
Each observed phase has its own frame count, fluid share and maximum gap.
For lift and desktop transition gaps over 50 ms it also reports the
nearest Shell CPU sample and the frequency of the last observed leader
policy. The timestamp offset of the CPU sample is kept. Phases whose
markers are absent are left unavailable.

`unlock-presented.jsonl` retains relative presentation timestamps.
`unlock-phases.jsonl` retains only transition markers, including the
first input activity on the credential prompt and its submission. The
scene, individual keystrokes and entered text remain unrecorded. The
input service priority trial leaves touch and pen initialization active.
Skipping the service's wake work would invalidate a touch-based unlock
comparison because it restores the touchscreen firmware.

Optional `--drm-trace` retains the R03 vblank delivery diagnostic.
Its four records per measured R03 run cannot be used as a frame count.
For the scheduler and timestamp details, see the [unlock protocol](#unlock-protocol).

### Earlier R03 comparisons

Start with the user's desktop unlocked. The window counts down to the
screen-off cue. Switch it off at that cue, count to five, then turn it on,
swipe up and unlock normally. The window hides two seconds after the
screen-off cue and stays hidden so it does not draw during wake, swipe
or password entry. It does not draw over the lock screen. Leave the final
screen on. The cable can inhibit real suspend on this tablet, so
screen-off/on remains a useful separate condition.

Use the laptop runner from this checkout. Copy the new kit once after each boot
with `tools/tablet-run.sh copy /path/to/delivery_R03 desktop-feel_R03`.
Start unlocked with the display on. Keep the same power source, display
settings and swipe pace. Follow the window, repeat the four cycles and leave
the display on after the last unlock. Run a baseline first. For each comparison
that changes the result, repeat with the baseline and comparison in the
opposite order. If DRM tracing is unavailable, also repeat the baseline and
comparison without `--drm-trace`.

| Exact laptop command | Time | Expected report | Owner at the controls |
|---|---:|---|---|
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace` | 90 s, 120 s limit | Baseline with last Shell leader CPU and policy, available scheduler counters and optional DRM delivery timing. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment shell-uclamp` | 90 s, 120 s limit | Raised Shell leader utilization clamp if possible. Check effective clamp, CPU, animation and verified restoration. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment cpu-floor` | 90 s, 120 s limit | Temporary CPU floor near 60% of each current cap, based on supported frequencies. Compare observed clocks and animation. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment gpu-delay` | 90 s, 120 s limit | Greatly delays short GPU idle transitions if the driver exposes a shorter autosuspend delay. Check runtime state and animation. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment gpu-awake` | 90 s, 120 s limit | GPU runtime autosuspend disabled for the trial. Use when the delay experiment cannot distinguish the effect. Compare the observed runtime states. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment cpu-governor` | 90 s, 120 s limit | `performance` on all CPU policies if available. Compare with the floor test and check all governors after exit. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment input-priority` | 90 s, 120 s limit | Increases the input service nice value by up to 5 while keeping the service active. Compare the first half-second and touch response. | Yes, four ordinary cycles. |
| `tools/tablet-run.sh run --filtered-journal 120 /run/desktop-feel_R03/tools/desktop-feel.py unlock 90 --drm-trace --experiment auth-pause` | 90 s, 120 s limit | Control with a five-second pause at the password prompt. Observe timing before typing and after confirmation separately. No authentication settings are changed. | Yes, four cycles with the deliberate pause. |

In `unlock-experiment.json` check `completed`, any `no_change` flag and
`before`, `applied` and `restored` for every changed setting. Unsupported
controls fail before the comparison or roll back if setup was partial. A
normal exit, a handled signal or a runner timeout releases the controls.
A forced kill or power loss can interrupt cleanup. Reboot before continuing
if a volatile setting could not be restored. Run only one unlock comparison
at a time.

`unlock-samples.jsonl` records each Shell leader's last CPU, its policy and
effective clamp when exported. CPU percentages are totals across threads.
The two scheduler time deltas describe the leader and are present only when
scheduler statistics are already enabled. `unlock-drm.jsonl` contains relative
monotonic event timestamps by CRTC. Check trace status and ring loss in
`unlock-experiment.json` before using the gaps in `unlock-summary.json`.
DRM event deliveries can include other clients and idle intervals. They
give neither an exact compositor frame count nor a count of lost frames.
For the visual comparison, record separately the first response to touch,
the swipe animation and the wait after password confirmation. The trial does
not record touch coordinates, keystrokes or screen content.

### Candidate causes in the first measurement order

| Priority | Candidate | What would distinguish it |
|---|---|---|
| 1 | CPU scheduling or slow frequency ramp under `energy_aware` | Compare the first second after display-on to the settled desktop. Look for GNOME Shell using CPU while the three policies remain at low frequencies and recover after the lag. Frequency samples alone do not identify per-thread placement. |
| 2 | GPU or display resuming | Compare panel power with GPU runtime status and frequency. Check for late GPU activity, resume/fault/flip diagnostics or a gap to the first already-logged presentation. |
| 3 | Other work on wake, including Sinopia services | Compare aligned process deltas and categorized wake messages with the panel-on interval. CPU concentrated in services rather than the compositor makes contention a candidate. |
| 4 | Shader generation or a cold graphics cache | Compare a first unlock after a fresh session with a repeated warm unlock. A one-off Shell CPU burst with graphics/compiler logs supports this. Absence of such log lines does not rule it out. |
| 5 | Authentication, automatic login and keyring dependencies | Separate the animated swipe from the post-password wait using the owner's observation and the lock hint transition. Compare typed GDM/keyring events and process use. The tablet's prior greeter workaround does not show that login-time jobs run on every unlock. |
| 6 | A deeper suspend state | Compare suspend mode and the difference between boot and monotonic time. Without a suspend indication or a measurable sleep gap, test display-only wake first. A battery suspend test is a separate condition. |

The ordering is diagnostic, not a finding on the tablet. On this run
`--filtered-journal` is required. It prevents the generic runner from
collecting a full kernel slice. The study puts only allowlisted event kinds,
numeric samples and narrowly named services in its output. The runner's
existing filter still handles the transfer and local storage.

## Session-only adaptive brightness preview

The [before and after commands](#adaptive-brightness-preview)
reuse the guided light and idle probe. The source data is the
`LightLevel` already smoothed by Sinopia's SensorProxy service. It applies
the running average, asymmetric thresholds, dwell times and glide once.
The preview maps the result through `tools/brightness-curve.json`, with
logarithmic interpolation in lux. The knots are initial tuning values for
this 300-step panel. The requested slider value minus the current curve
value becomes the manual offset for the rest of the preview. At raw level
1 the Shell slider reads zero. Idle entry and exit interpolate between
the active level and the idle cap over two seconds. The initial transfer
uses a separate two-second blend from the observed panel level. The
ambient path adds no second averaging or hysteresis stage.

The preview starts a local Shell adapter through Looking Glass in GNOME
Shell 51.2. The tablet runner checks the current Wayland session and
display power, then sends the fixed launch sequence with a short-lived
uinput keyboard. The adapter confirms readiness on its existing local
peer connection. The guided window opens after the helper sends Escape
and destroys its keyboard. The active source comes from GNOME's input
source list and most-recently-used order. The launcher rejects unknown or
ambiguous sources and uses explicit maps for standard US and Italian XKB.
The desktop should have no active dialogs at launch.

The adapter shows the effective brightness using the existing brightness model
and treats its user-update signal as a manual request. During an adaptive
trial it saves the two GNOME policy settings, suspends them, and temporarily
disconnects the Shell brightness model from Mutter's hardware writes and
from its normal persistence callback. The root process owns the tablet
panel write during that lease. The control cases observe the slider and
leave GNOME in charge. The native slider reports the effective brightness
including the temporary idle cap.

The peer socket is confined to the active desktop user by D-Bus EXTERNAL
credentials. The preview checks the physical backlight range and the
adapter checks the matching DSI connector. It stops on a conflicting
brightness write and when the panel blanks, the session locks, or the
display changes. The observer detaches after the report. On normal
completion the process restores the original raw brightness before
returning control to the Shell. The Shell restores the old model and
GSettings user values, preserving whether the keys were unset. When the
adapter is lost, the launcher attempts the same settings restoration as
the session user. GNOME can then reapply its own policy.

A fatal loss of both processes before they can clean up can leave the two
policy settings altered. In that case consult `brightness-settings-before.json`.
For each key, restore it in the owner's session with
`gsettings reset org.gnome.settings-daemon.plugins.power KEY` for `-1`,
or `gsettings set org.gnome.settings-daemon.plugins.power KEY true` or
`false` for `1` or `0`. The prototype reads idle time and preserves
the session's locking, blanking and sleep rules. Its idle threshold
matches the ordinary balanced-profile GNOME threshold for a 300 s
blanking delay. Other power profiles can dim at a different time in
the control run. No calibration or physical measurement is implied by
the software checks.
