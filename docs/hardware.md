# The tablet's components and what Linux sees of them

Survey of 2026-12-28, with the `btrfs` kernel, the stock modules and openSUSE Leap 16.1 as PID 1.

The **status** of each feature (works, partial, broken, untested) lives in one place only: the table in
`README.md`. This document holds what explains it: what Samsung declares, what the kernel finds, what is missing
to use it.

## 1. Sources

- Samsung's page for model SM-X526B, read on 2026-12-28:
  `https://www.samsung.com/ie/business/tablets/galaxy-tab-s/galaxy-tab-s10-fe-silver-128gb-5g-sm-x526bzsreub`.
- GSMArena, `https://m.gsmarena.com/samsung_galaxy_tab_s10_fe-13761.php`: only from the search engine's summary;
  the page itself could not be read.
- Vodafone UK, `https://deviceguides.vodafone.co.uk/samsung/galaxy-tab-s10-fe-5g-android-15/specifications/`.
- The tablet: `/proc`, `/sys`, the kernel log and the files in `/vendor`.

## 2. What Samsung declares

| Item | Value |
|---|---|
| Display | TFT 10.9", 2304×1440, 90 Hz, 600 nits (800 in bright light) |
| Memory | 8 GB RAM, 128 GB, microSD up to 2 TB |
| Cameras | rear 13 MP with autofocus, no flash, 4K video at 30; front 12 MP |
| Sensors | accelerometer, gyroscope, geomagnetic, hall, light, fingerprint |
| Mobile network | 5G and LTE, one SIM plus eSIM |
| Wi-Fi and Bluetooth | 802.11 a/b/g/n/ac/ax at 2.4 and 5 GHz; Bluetooth 5.3 |
| Positioning | GPS, Glonass, Beidou, Galileo, QZSS |
| NFC | no |
| USB | Type-C, USB 2.0, no video output; headphones through the USB-C port |
| Battery | 8000 mAh |
| Accessories | S Pen, Book Cover Keyboard |
| Other | IP68 |

GSMArena adds: fingerprint reader in the side key; proximity for accessories only. Vodafone: no barometer.
Speakers and microphones are not described in any of the three.

## 3. Component by component

| Component | What the kernel finds | What is missing |
|---|---|---|
| Panel | `DSI-1` on `card1` (`exynos-drmdpu`), 1440×2304 at 60 and 90 Hz; backlight `/sys/class/backlight/panel`, 0–300 | turning it back on after a real power-off; brightness from GNOME is untested |
| GPU | `card0` and `renderD128` (`sgpu`, DRM name "amdgpu") | nothing: `docs/gpu-study.md` |
| Touch, pen | `sec_touchscreen`, `sec_e-pen`, `sec_touchpad` | nothing |
| Keys | `gpio_keys`, `s2mpu15-power-keys` | nothing |
| Cover | `hall`, `hall_wacom`, `hall_logical`; state read: `OPEN` | wiring it to "screen off when the cover closes" |
| Book Cover Keyboard | `stm32_pogo_v3`, power supply `pogo` | a keyboard to try it with |
| Sensor hub | `EXYNOS_CHUB`; 54 IIO devices | nothing for accelerometer and light: see 4.1 |
| Audio | ALSA card `Exynos-Sound` (ABOX): 15 `RDMA` outputs, 16 `WDMA` inputs, 2164 controls; `tas25xx` amplifier | see 4.2 |
| Bluetooth | `hci0` (`scsc_bt`), no rfkill block | see 4.3 |
| Wi-Fi | `wlan0` (`scsc_wlan`) | 5 GHz hears nothing: see 4.10 |
| Modem | `cpif`; `/dev/umts_ipc0`, `umts_boot0`, `umts_rfs0`, `rmnet` interfaces | see 4.4 |
| GPS | `/dev/gnss_ipc` | goes through the modem and its daemons |
| Fingerprint | Goodix `GW39U`, `/dev/goodix_fp` | see 4.5 |
| Cameras | sensors `hi1337`, `ov13a10`, `ov13a10_front`; nodes `video100`–`video242` of the Exynos IS driver | see 4.6 |
| Video | `s5p-mfc-dec`, `s5p-mfc-enc`, `exynos-jpeg`, `exynos5-scaler` as V4L2 nodes | with five driver patches GStreamer decodes H.264, HEVC and VP9 in hardware up to 4K at 60; encoders, JPEG and scaler not tried: see 4.11 |
| Battery | `battery`, `ac`, `usb`, `wireless`, `pogo`; chargers `sm5714` and `sm5440` | nothing for level and state |
| USB-C | `typec/port0`; `dwc3` controller; in device role today | a test in host role |
| Suspend | `/sys/power/state`: `freeze mem disk` | a test |
| NFC | an `nfc_platform` entry in the device tree | the spec sheet says there is none |
| Vibration, LEDs | no device | – |

## 4. The tests

### 4.1 Sensors: rotation and light reach GNOME

**Starting the hub.** The log said `FW(0):0, Sensor state: 0x0`: hub stopped. Android starts it from
`/vendor/etc/init/init.sensorhub.rc` with a single write, and repeating it is enough:

```
echo 1 > /sys/class/sensors/ssp_sensor/fs_ready
```

After that: `FW(0):25021100, Sensor state: 0x7c1c5cda4f4036`. The firmware is `/vendor/firmware/os.checked.bin`.

**Reading a sensor.** Worked out from the driver's sources (`exynos/device/mx/mx8855/drivers/sensorhub`):

- each sensor is an IIO device with a single "timestamp" channel that carries one opaque record: the sensor's
  payload followed by a 64-bit timestamp (accelerometer: three signed 16-bit values; light: 32-bit lux);
- the sampling period is set with an ioctl on `/dev/batch_io` (`0xFC << 8 | type`, a `struct batch_config`);
- the sensor is switched on by writing `type * 10 + 1` to `/sys/class/sensors/ssp_sensor/enable`, off with
  `type * 10`. The driver counts the enables. Its store functions return odd lengths: a plain `echo` reports an
  error although the write took effect.

Read on the tablet lying on a table: accelerometer `24, -82, 4115` (4096 per g, screen up reads +1 g on z), light
4 lux in a dim room.

**Offering it to the desktop.** `iio-sensor-proxy`, which GNOME uses, does not recognise these devices.
`sensors/sinopia-sensors` takes its place: it starts the hub, reads the records and answers on the system bus under
the same name and interface (`net.hadess.SensorProxy`). A sensor is powered only while a program has claimed it.
Installed in Leap as `sinopia-sensors.service`: GNOME claims accelerometer and light as soon as it starts.

**GNOME was not in tablet mode.** Even with the service running, GNOME did not rotate. Mutter rotates only in
"touch mode", and without a tablet-mode switch touch mode means "a touch screen and no pointing device"
(`update_touch_mode()` in `src/backends/native/meta-seat-impl.c`, mutter 48.8). Three devices looked like pointers:
the touch screen itself (two buttons in the mouse range), a touchpad the touch driver registers for Samsung's
desktop mode, and the hub's `meta_event` device (wheel axes). `input/81-sinopia-panel.rules` deals with the three;
`libinput list-devices` now shows no pointer and `PanelOrientationManaged` is true. The same condition governs
the on-screen keyboard.

**Tested.** With the orientation forced to each value in turn (no hands on the tablet), GNOME's display transform
followed: left-up 90°, right-up 270°, bottom-up 180°, normal 0°, no errors from the display driver. Brightness
set through GNOME moves the real backlight (30% → 92 of 300, 70% → 211).

**Not tested.** Rotation by actually turning the tablet, and therefore which way is "left": the code assumes the
accelerometer's axes follow the panel's native portrait orientation (`QUARTER_TURNS` in the script corrects it if
not). What the rotated picture looks like on the panel. Automatic brightness. Gyroscope and compass are detected
by the hub but nothing asks for them.

The driver also lists sensors the tablet does not have (pressure, hinge, fold): it is the same driver for the
whole family.

**Rotation in the hand** (2026-12-28): the screen follows the tablet, but GNOME turns it the moment it is
told, and at first it was told at the first reading. `sinopia-sensors` now waits until the tablet has been held
the new way for 0.7 s, and ignores readings far from 1 g (the hand moving it), as Android does. The turn itself
has no animation: that is GNOME.

**Automatic brightness.** GNOME sets the backlight anew, at once, for every light level it is given. Fed with the
raw readings the screen jumped at every passing shadow (2026-12-28: "sudden and constant", unlike
Android). `sinopia-sensors` now offers a level that moves only after the light has stayed 30% brighter for 2 s or
40% darker for 5 s (and by at least 5 lux), and then glides to the new value in 2 s. The numbers are a first
guess in the style of Android's automatic brightness; a simulation ignores noise and a one-second shadow. To be
judged in use.

**Where the light sensors are** (2026-12-30). There are two, both in the bezel and not behind the panel: Samsung's
user guide (SM-X52X_X62X, Rev. 1.2, page 5) draws one next to the front camera and one on the short side to its
left. The driver names the part, Capella `VEML3235`, and gives the two places in
`/sys/class/sensors/light_sensor/light_circle`: `154.03 128.04 2.1 62.80 -3.30 2.1`. Read as millimetres in the
panel's native portrait frame (146.7 × 234.8 mm) that is 7 mm outside the long side, 11 mm past its middle, and
3 mm outside the short side, 63 mm along it: where the guide draws them. The hub offers one light value. Covering
the sensor on the short side alone did not lower it (25 lux throughout); covering both together did: the first
two numbers of `raw_data` fell from 101–126 and 82–97 to 0–6 and 3–6, and the level offered to GNOME to 0.4 lux.
So the hub's value follows whichever sensor still sees light. In that darkness GNOME, with automatic brightness
on, held the panel at 232 of 300 (it was 300 in room light; where the slider stood was not noted). The other parts, as the driver names them: accelerometer and
gyroscope ST `LSM6DSV`, compass AKM `AK09918C`, four grip sensors Imagis `ISG6320`. Drawing:
`docs/images/device-map.svg`.

### 4.2 Audio: the speakers play through PipeWire

Samsung's audio processor (ABOX) has no default path: a sound reaches the speakers only after dozens of mixer
controls are set. Android takes them from `/vendor/etc/mixer_paths.xml` (1101 paths, 328 initial controls) and
`mixer_gains.xml`. `audio/mixer-paths.py` turns those files into input for `amixer -s`: the initial controls, or
any path with its nested paths.

Media on the speakers is the path `media-speaker`. It is not a straight line: the playback streams (RDMA) go into
a mixer inside the DSP (`ABOX VDSP0 = bdmixer-normal`), come out on SIFS0, are captured on WDMA9, pass through
speaker protection (`ABOX VDSP1 = speaker-ampprotection-playback`), re-enter on RDMA7 and only then leave through
UAIF1 to the two `tas25xx` amplifiers, whose current and voltage feedback returns on WDMA4.

**First attempt.** With the route applied, `aplay -D hw:0,0` (the RDMA0 device) loads the DSP firmware and powers
the amplifiers, then ends after 0.6 s with "Input/output error": no period interrupt, clock errors from the
amplifiers (`TDMError`). The mixer was not the whole story.

**What Android does**, recorded on 2026-12-28 with the same kernel (Android booted with our `boot`, a tone played,
every mixer control printed with `audio/ctl-dump.c` before and during, kernel log and `logcat` saved):

1. The mixer state was already the same: 24 controls differ between Linux and Android while playing, all of them
   consequences of the streams.
2. Android never opens an RDMA device. It opens the DSP's virtual front ends (`abox-vdma`): the sound goes into
   **PCM 103** ("deep buffer"; 48 kHz, 2 channels, `S24_LE`, periods of 960 frames, 4 periods).
3. Before that it opens two auxiliary streams and leaves them alone: **PCM 128, capture** ("SPKAMP Reference":
   16 bit, periods of 240, started and never read) and **PCM 107, playback** ("SPK Mute": 16 bit, periods of 480,
   one buffer of silence written, then nothing). `arecord` and `aplay` cannot do this, they stop at the first
   error; `audio/pcm-hold.c` does exactly this and nothing else.
4. The format of what goes on behind a front end comes from mixer controls (`ABOX RDMA0 Rate`, `Width`, `Channel`,
   `Period`, `Periods`, and the same for the other RDMA and WDMA of the route), and those controls remember the
   last stream opened on each device. A sound server that probes the card's sixty PCM devices leaves RDMA0 at
   8 channels and 32 bits: after that, front end 103 runs, and the amplifiers get silence.

**In Linux, same kernel, 2026-12-28.** With the route, the formats of point 4 and the two auxiliary streams, a
tone written to PCM 103 runs in real time, and the kernel log shows the same sequence as under Android, with no
amplifier error while it plays. The amplifiers' own statistics are the best evidence short of ears: at the end of
a session the `tas25xx` driver prints the largest cone excursion it measured, and that is above zero on both
channels when the reference stream (128) is open, "silence" when it is not or when RDMA0 had the wrong format.

What is in `audio/` for a system with PipeWire:

- `50-sinopia-alsa.conf` (WirePlumber) hides the card from automatic detection;
- `50-sinopia-speaker.conf` (PipeWire) declares the node on PCM 103 with the format above, woken by the card at
  every period (see the listening test below), and in front of it an equaliser, which is the one sink programs
  see, "Speakers" (see the tuning below);
- `50-sinopia-microphones.conf` does the same for the microphones (see below);
- `sinopia-audio`, a service of the user session, sets the routes and the formats when the session starts and
  keeps the two auxiliary streams open while the sink is open (it follows the sink's state with `pw-dump`).
  Each time the sink opens it also sends the DSP's effect parameters.

Checked after a cold boot: GNOME has the single output "Speakers"; `pw-play` on a file opens 103, the auxiliary
streams follow within 15 ms, everything closes when the sink goes to rest; excursion above zero on both channels.
A test file is in the test system: `pw-play /usr/share/sounds/sinopia-test-tone.wav` (2 s on the left, 2 s on the
right, quiet).

**Listening test** (2026-12-28): the same tone four ways. Clean when written straight to PCM 103 with
`aplay`, and through PipeWire when the sink is woken by the card's period interrupts
(`api.alsa.disable-tsched`). Crackling through PipeWire with its default timer, with or without extra headroom:
the DSP takes a whole period at a time and reports its position in the same steps, which that timer does not
cope with. Neither the kernel nor PipeWire logged anything in the crackling runs: only ears tell.

**Tuning** (2026-12-29). Music played "not bad, could be tuned better". Compared with the recording of Android
playing:

- the amplifiers are set the same in both (profile `music_18dB_stereo`, `DVC_GAIN` 55, noise gate): nothing to
  gain there;
- most of Android's tuning is done before the sound reaches the DSP, by Samsung's own effects in its audio
  service (SoundBooster, SoundAlive, Dolby). They are proprietary and cannot be brought over;
- what Android does send to the DSP when music starts are two sets of effect parameters, the mixer controls
  `SA data` and `Audio DHA data` (`abox_effect.c`). They are all zero in Linux until something writes them.

The same excerpt was then played four ways: as it was; with those two controls at Android's values; and through
two equalisers in PipeWire, "full" and "warm", guessed without a measuring microphone. The listener preferred the
second, and found "warm" not bad either. So `sinopia-audio` now writes the two controls whenever the sink opens
(`EFFECTS`), as Android does at every start. Checked: zero after a restart of PipeWire, Android's values while a
file plays, and they stay after the sink goes to rest. The two equalisers are kept, not installed, in
`audio/equaliser-trial.conf`; in the test they were heard without the effect parameters, so a second round has
to compare them on top of those. During the excerpt the amplifiers reported cone excursion and an estimated coil
temperature up to 38 °C: the protection model is running, at moderate volume.

Second round, the same day, the two equalisers on top of the effect parameters: the listener chose "warm", "perhaps
without giving up too much of the highs". That is now the equaliser of `50-sinopia-speaker.conf`: nothing below
80 Hz, +4 dB under 300 Hz, -3 dB around 3 kHz (it was -4), and the cut above 10 kHz dropped. It also halves the
level (-6 dB): the listener had tried full volume before any of this, and the speakers distorted. Whether -6 dB is
enough, or too much, has to be heard at full volume. The node on PCM 103 has the class `Audio/Sink/Internal`:
PipeWire links to it, the desktop does not list it, and the volume slider acts on the equaliser in front.

**Microphones** (2026-12-29). Android was recorded while recording (`scrcpy --audio-source=mic`, same kernel).
It applies the route `recording-dualmic` with `gain-recording-dualmic` and opens **PCM 120, capture** (48 kHz,
2 channels, `S24_LE`, periods of 960 frames, 4 periods); behind it WDMA1 carries 4 channels at 24 bit in periods
of 96, fed by UAIF6 from the two digital microphones, which the voice trigger processor (VTS) powers and clocks
when the stream opens. Nothing else: no auxiliary stream, and the `VTS Supported Mic Num` control that read 0 in
Linux is simply written by Android's audio service.

In Linux the same route, formats and control give a capture that runs in real time, and it is the microphones:
with the test tone on the speakers, channel 0 hears the left speaker 10 dB louder than the right one, and
channel 1 the right one 18 dB louder than the left. What comes out is very quiet (the noise of a quiet room at
-88 dBFS, about what a digital microphone gives with no gain at all): Android raises it in its audio service
(`PreProcess_RA`, Samsung's recording effects). `50-sinopia-microphones.conf` therefore puts a gain and a
limiter behind the node on PCM 120, and that is the one source programs see, "Microphones".
Playing and recording at the same time works. The microphones' route stays set for the whole session (their
device does not open without it); the speakers' route is set while the sink is open and taken away when it
closes, because it keeps the DSP powered and that blocks suspend (4.9).

The gain was chosen using a speech sample, in two steps. With 33 dB the room's noise measured -61 dBFS, the
mean level of Android's own recording of the same room, and a voice recorded with GNOME's recorder averaged
-28 dBFS with peaks at -6.5: "not bad, perhaps a bit low", and the level meter of the sound settings moved
little. More gain alone would have clipped the loud syllables, so the file now has 40 dB and a look-ahead
limiter at -1.5 dBFS (an LV2 plugin, `lv2-swh-plugins` in openSUSE). Measured: a knock that would have reached
+2 dBFS comes out at -1.6. Not yet judged by ear in this form. The noise floor rises with the gain (about
-51 dBFS in a quiet room, 30 dB under the voice): Android also suppresses noise, Sinopia does not.

Two things worth knowing. The `linear` filter of PipeWire's filter chain caps its factor at 10 without a word:
the first version asked one stage for 16 (24 dB) and got 10 (20 dB), and the level meter in GNOME's sound
settings, which is linear, did not move at all; read the factor back (`pw-dump`, `Props` of the filter's input
node) rather than trust the file. And the microphones sit in the frame: handling the tablet is heard as
rustling in a recording, a still tablet records none.

A third one, about the two filters. Each has a stream of its own towards the real device, and a desktop takes
such a stream for a program: GNOME kept its orange microphone indicator in the top bar for as long as the
session lasted, because the amplifier's input counted as a recording, and the equaliser's output was listed
among the programs that play ("Speakers output"). Both streams now have the media class
`Stream/Input/Audio/Internal` and `Stream/Output/Audio/Internal`: PipeWire's PulseAudio side lists only the
plain classes, and WirePlumber still links them. Checked on 2026-12-29: no recording and no playback stream
listed when nothing runs, the indicator gone from the bar (screenshot), a recording through the amplified source
still has signal, a tone still reaches the real output, where its level follows GNOME's volume (RMS 192 at 72%,
14 at 30%, the cube of the ratio as expected), and while it plays the only stream listed is the player.

**Not done:**

- full volume with the equaliser in place;
- the reference stream is what the speaker protection listens to, and here it opens a few milliseconds after the
  sound starts; what the protection does at high volume has not been tried. Keep the volume moderate until it is;
- the amplifiers log `TDMError` (with `fs-change-error` and `invalid-ratio-fs`) about 0.85 s after every start
  from closed, whether the route was set long before or at that moment; a second sound while the sink is still
  open logs nothing. Not compared with Android, and not heard as anything so far;
- microphones: a voice recorded and listened to, the gain, which microphone is where on the tablet, and echo
  cancelling for calls;
- headphones over USB-C, Bluetooth audio, and the other routes (calls, notifications) of Android's file.

### 4.3 Bluetooth: powers on with a small driver patch

`hci0` is the real controller: Samsung's `scsc_bt` module registers it through a virtual serial port
(`scsc_bt_virtual_serial`, driver `hci_uart_scsc_bt`). With the stock module BlueZ drops it ("No Bluetooth address
for index 0") and `btmgmt power on` fails with "status 0x03", with nothing in `dmesg`.

This driver logs to its own ring, readable as root from `/dev/samlog`. Read under Android (same kernel) and under
Linux, it tells the story:

- under Android the power on goes through the driver: firmware service started, configuration `mx140_bt.hcf`
  loaded from the vendor partition (the user space helper `wlbtd` is asked first and has nothing), address
  "supplied by the stack";
- under Linux the power on **never reaches the driver**. The driver only pretends its first open, at
  registration, so nothing is asked of the chip and the controller keeps an all-zero address
  (comment in `scsc_bt_hci_uart.c`). The kernel refuses to power on a controller without an address. Android
  never meets that check, because its Bluetooth stack lives in user space and opens the controller through the
  HCI user channel; BlueZ uses the kernel's stack.

`kernel/patch/bluetooth-public-address.patch` makes the driver register the controller as *unconfigured*, the
kernel's standard state for a controller whose address comes from outside. User space gives the address with the
management command Set Public Address; the kernel then opens the controller for real, the driver passes that
address to the firmware when it starts the service, and the controller shows up configured.

`bluetooth/sinopia-bluetooth`, a system service ordered before BlueZ, does the user space part: it reads the
address from the `efs` partition (`bluetooth/bt_addr`; the partition is locked read only and mounted with
`ro,noload`, the address is never printed) and sends the command. Until the boot loads the patched module, it also
swaps it in: the stock one can be unloaded, since the kernel never opens it.

Checked on 2026-12-28, also after a cold boot: the controller comes up by itself (Bluetooth 5.3, manufacturer 117
Samsung, BR/EDR and LE), `bluetoothctl show` says "Powered: yes", and a scan receives LE advertising (39 reports in
10 s at HCI level).

**A headset** (2026-12-29). The tester paired a headset (beyerdynamic Free BYRD) from GNOME's settings: it bonds,
connects, and offers A2DP (SBC, AAC) and the hands-free profiles.

- Music: PipeWire opens the A2DP transport with AAC and the controller acknowledges the packets (956 "Number of
  Completed Packets" events in 18 s of music, about one per audio frame). The tester heard nothing in the first
  run, at 13% volume, and the headset dropped twice while the tests reconfigured the session; reconnected and
  at 35%, "it sounds good". The equaliser and the DSP's effects belong to the speakers' sink: a headset gets
  the sound as the program plays it. During A2DP the kernel logs `scsc_bt_shm_h4_write: missing data` about six times a second: the
  driver's own note that a packet arrived in two pieces, which it then joins.
- The headset's microphone: the hands-free profile needs a voice link (SCO), and opening it fails with
  "Connection refused". Samsung's chip hands voice to the audio DSP instead of carrying it over HCI (the
  `bt-sco` routes of `mixer_paths.xml`). After the failure the headset was left without sound, so
  `audio/50-sinopia-bluez.conf` offers A2DP only: a headset is headphones, and the microphone stays the tablet's.

**Not done:** a keyboard or a mouse; the voice link through the DSP; Wi-Fi alongside.

### 4.4 Modem and SIM

The kernel has the driver (`cpif`) and the devices, but the modem is booted and driven by Samsung programs that
only run inside Android: `cbd` (loads the modem firmware), the RIL daemon, the services for SIM and eSIM. No SIM
was inserted. Under native Linux there is no mobile network today; the possible route is to run those programs in
an Android container and bring the connection out. Not studied.

### 4.5 Fingerprint

The Goodix reader works inside the processor's secure world (TrustZone): matching is done by a program signed by
Samsung, driven by an Android service. `fprintd` has no driver for this reader. To be considered unavailable.

### 4.6 Cameras

The Exynos IS driver exposes dozens of video nodes, but the pipeline (sensor, image processor, focus) is put
together by a proprietary Android library. There is no `/dev/media*`, and `libcamera` does not know this
processor. To be considered unavailable, short of the same Android-container route.

### 4.7 Battery

UPower reads the battery: present, 100%, "fully-charged", 34.9 Wh. `upower` is installed in Leap, so GNOME has
what it needs to show the indicator.

**A charge limit.** Samsung's driver has the control One UI uses for its battery protection,
`/sys/class/power_supply/battery/batt_full_capacity`: a number from 0 to 100 (0 and 100 mean no limit); charging
stops at that level and starts again two points below. Written with the word `HIGHSOC` after the number, the
driver also stops taking power from the charger while the battery is above the limit, so the tablet runs on the
battery down to it. The driver forgets the value at every boot. Tried on 2026-12-29 with 80 and the battery at
100%: the state went from "Full" to "Not charging" and the tablet drew about 0.5 A from the battery with the
cable in.

**The limit from GNOME** (2026-12-29). GNOME's switch, Settings, Power, "Preserve Battery Health", talks to
UPower. Read in UPower 1.91.1: it says a battery has a limit when the device carries the udev property
`CHARGE_LIMIT` ("start,end", `_` for none), which it takes from its hardware database only for computers known
by their DMI names; it then writes the kernel's standard attribute `charge_control_end_threshold`, and
remembers the switch across restarts. Samsung's driver has no such attribute, and without it UPower can
switch the limit on (nothing to write is not an error to it) but not off ("Failed to set charge control
thresholds"). So there are two parts:

- `kernel/patch/battery-charge-control-end-threshold.patch` gives the driver the attribute, sharing one
  function with `batt_full_capacity`: 1 to 100, 100 for no limit, and a limit below the present level also
  stops the tablet drawing from the charger until the battery is down to it. The module takes the place of
  the stock one in the probe's ramdisk (`sonda/ramdisk.spec`); it asks the kernel for the same 138 symbols
  with the same checksums and exports the same 91.
- `power/60-sinopia-battery.rules` gives the property, `_,80`.

Checked on the tablet with the battery at 81% and the cable in. Written by hand: 80 gives "Not charging" and
0.76 A out of the battery, 100 gives "Charging" at 1.4 A, 90 keeps charging, 0 and 101 are refused. Through
UPower's D-Bus method, which is what the switch calls: off and on twice, the attribute follows (100, 80) and
so does the state. At a restart of UPower alone the limit set aside by hand comes back to 80, and so it does after a restart of
the tablet: when UPower starts, which here is a couple of minutes in; until then the battery charges without
a limit. The switch itself was seen in a screenshot of Settings, Power: "Battery Charging", with "Preserve
Battery Health" selected.

At the limit the same panel said "914 hours 17 minutes remaining". The driver reported "Not charging" and
-7 mA, the battery at rest next to a charger that feeds the tablet; UPower 1.91.1 turns every negative
current into "discharging" (`up_device_supply_battery_refresh`, a quirk for chargers that say "charging"
while the battery drains) and divided the energy left by 0.03 W. The same patch now has the driver tell no
current when it says "Not charging" with a charger plugged in and the reading is 50 mA or less. Checked
after a restart with the battery at 81% and the limit at 80: on the way down the driver reads -0.35 to
-0.56 A and UPower says "discharging" with a time in hours, as it should; at 80% the driver reads 0, UPower
says "pending-charge", 0 W and no time, and the panel shows "Not charging, 80 %".

### 4.8 Screen off and on: the power key, touch and pen

2026-12-29. The tester found the tablet slow and unreliable around the power key and the
lock screen, and the touch deaf for some seconds after waking. Three causes, all in what GNOME and the drivers
do by default:

- GNOME's answer to the power key is to suspend. Suspend failed here after several seconds with "Operation not
  permitted" (why, and what the seconds were, is in 4.9). GNOME 48 has no "screen off" action for the key, for
  tablets either (`gsd-media-keys-manager.c` knows suspend, hibernate, power off dialog, nothing).
- The touch controller is part of the panel (TDDI) and loses its firmware when the panel loses power. Nothing
  told Samsung's driver that the screen went off or came back; after waking, the controller answered with empty
  reports until the driver's fault recovery reloaded the firmware, 3.5 to 5.5 s later.
- For the same reason a touch on the dark screen was an ordinary touch, and woke the tablet.

What is in `input/` now: a GNOME default (`50-sinopia-power.gschema.override`: nothing on the power key, no
suspend when idle); `sinopia-power-key`, in the session, which on a short press turns the screen off or on
(the device of the key is given to the seated user by `70-sinopia-power-key.rules`); and
`sinopia-screen-input`, a system service that watches the panel's power state and writes to the touch and pen
drivers what Android's framework writes (`/sys/devices/virtual/sec/tsp/enabled` and `sec_epen/enabled`: `1,0`
`1,1` for off, `2,0` `2,1` for on). Checked with key presses injected into the key's device: screen off one
second after the press, touch and pen asleep; next press, screen on in 0.4 s and the touch firmware reloaded
0.3 s later; no suspend attempt.

What the key asks of the shell took a second round, because the first one never locked and, had there been a
lock, would have opened it. Read in `screenShield.js` of GNOME Shell 48: `org.gnome.ScreenSaver.SetActive(true)`
only shows the curtain; `Lock()` locks (if the user has a password); and `SetActive(false)` dismisses whatever is
there, a real lock included, without asking for the password. After `Lock()` or `SetActive(true)` the shell also
waits for the user to come back, and a key press counts: it then shows the lock screen, or the desktop when
nothing is locked. So the program now: with the screen on, calls `Lock()` when the automatic lock is on
(`org.gnome.desktop.screensaver lock-enabled`, and not forbidden by `lockdown`), `SetActive(true)` otherwise, and
at the lock screen, where the shell has nothing more to do, turns the screen off itself (`PowerSaveMode` of
`org.gnome.Mutter.DisplayConfig`); with the screen off it only turns the screen on, and leaves the rest to the
shell. Whether a press met a dark screen is decided from two readings, the last signal of that property and its
value asked at that moment, and either one saying "off" is enough: GNOME may turn the screen on for the same
press (then the value is newer than the signal, and the waking press once turned the screen off again), and a
press may fall in the instant the screen goes off (then the signal is still on its way, and the press once did
nothing). Checked with injected presses (off and locked in 1.2 s; on in under half a second, still locked; off and
on again from the lock screen), then by hand with a test password. Press, dark screen deaf to
touch, press, swipe up at once, password on the on-screen keyboard. All went well.

Since 2026-12-29 the lock after the key follows GNOME's own setting (Settings, Privacy & Security, Screen Lock,
"Automatic Screen Lock Delay", `org.gnome.desktop.screensaver lock-delay`). The shell arms that delay only when
the screen goes off for idleness (`_onStatusChanged` in `screenShield.js`), so for the key the program counts it:
with a delay it calls `SetActive(true)` and, that many seconds later, `Lock()`, unless the curtain was lifted in
the meantime (`ActiveChanged`); with no delay it calls `Lock()` at once, as before. Checked with injected presses
and a delay of 10 s: curtain and dark screen at once, not locked; locked at 13 s with the screen still off;
woken at 4 s instead, the desktop, and no lock afterwards; with no delay, locked at once. To redo when suspend
works: the count stops while the tablet sleeps.

systemd-logind must leave the key alone (`50-sinopia-power-key.conf`, `HandlePowerKey=ignore`). Its default is to
power off at a short press, and GNOME holds it back only while a session is up: on 2026-12-29 a press that fell
while the session was starting again, after a crash of the shell, powered the tablet off.

GNOME Shell crashed three times in two days (segmentation fault), once while the screen was being blanked for a
test. A fourth time on 2026-12-29, during a touch test, and this one is located: a thread of the OpenGL driver
(`gnome-sh:gdrv0`) faulted in our Vulkan driver, `libvulkan_radeon.so` at offset 0x3f98b0, on entering a function
whose first argument was not a pointer (0x10688074), called from offset 0x258c38. The installed driver is
stripped, but the library it was stripped from is still in the build directory, with the same build id, and
`llvm-symbolizer --obj=<that library> 0x3f98b0 0x258c38` names the two: `util_sparse_array_finish`, called by
`vk_object_base_finish`. That is the end of every Vulkan object (`src/vulkan/runtime/vk_object.c`): something
was destroyed through a handle that pointed to nothing valid (0x10688074 less 32, the place of `private_data`
in the object), freed already or never an object. Which kind of object, and who asked, is in the stack, and
the stack was not kept.

So that the next crash keeps it (`crash/`, since 2026-12-29):

- the kernel logs where a program faults (`debug.exception-trace`);
- cores cannot be handed to systemd on this kernel ("Core dump to |… disabled": `CONFIG_STATIC_USERMODEHELPER`
  with an empty path, so the kernel starts no program), hence they go to files,
  `/var/lib/sinopia/cores/<program>.core`: one for each program, the last crash replaces the one before, they
  go away after two weeks. `coredumpctl` shows nothing;
- `gpu/radv.sh` keeps the names of the driver's functions as a separate file and `gpu/install.sh` puts it in
  `/usr/lib/debug`, where gdb finds it by build id (1.1 MB; the installed driver is untouched);
- a program that runs in a sandbox of its own leaves no core, because the directory is not there for it
  (WebKit's web process: it left one only with the sandbox switched off, 123 MB on the card);
- `sinopia-backtrace <core>` prints signal, registers, libraries and the stack of every thread (needs `gdb`).

Checked with programs crashed on purpose as the test user: the core is there, and for one that had loaded the
driver gdb turns the two offsets above into the two names by itself. Not checked: a core of GNOME Shell itself
(some 190 MB of memory in use, 670 MB free on the test card). Leap's own OpenGL driver has no names installed
(`Mesa-dri-debuginfo`, repository `repo-oss-debug`, disabled): its frames will be offsets, to be named on the
laptop from that package.

### 4.9 Suspend: what refused it

2026-12-29. Every attempt ended with "Failed to put system to sleep. System resumed again: Operation not
permitted": systemd tries `deep`, then `s2idle`, and both came back. The seconds before the error were not a
freeze: they were the kernel writing the file systems to the slow card (`Filesystems sync: 1.465 seconds`, up
to 13 s after a package installation).

"Operation not permitted" is what the kernel makes of a driver answering "no" to the announcement that a suspend
is coming (`NOTIFY_BAD` from a PM notifier, before any process is frozen). The driver is the audio DSP's,
`abox`: at that announcement it tries to power the DSP down, and gives up when part of it is in use
(`abox 14e50000.abox: runtime suspend: -11`, followed by the list of what is in use). Two things kept it in use:

- an open stream: at the time GNOME's sound settings were open, and their level meter records;
- with every stream closed, the speakers' route itself. The route `media-speaker` and the controls set with
  it close a loop in the DSP, the amplifiers' reference (RDMA7, WDMA4 and one UAIF stayed powered), and it stays
  powered with no sound to carry. The microphones' route powers nothing while its device is closed.

So `sinopia-audio` now sets the speakers' route when the sink opens and takes it away when it closes, as Android
does; at rest the DSP reads `suspended` (`/sys/devices/platform/14e50000.abox/power/runtime_status`). Checked
without a sound, the sink muted and playing silence: from closed, the microphones record after 0.1 s and the
sink plays and goes back to rest. Not yet heard: whether the start of a sound is clipped now that the route is
set at the moment the sink opens.

With that, the kernel's own suspend tests pass, one level at a time (`/sys/power/pm_test`: `freezer`,
`devices`, `platform`, `processors`, `core`; each sleeps five seconds and comes back): processes frozen in
0.01 s, devices down and up, the other seven CPUs off and on. The session survived all of them. One casualty:
after the `devices` level the USB port did not announce itself to the computer again until the cable was pulled
and put back (Wi-Fi came back by itself).

With a cable in, Samsung's kernel holds two wake-up sources for as long as it stays in: `sec-battery-vbus`
(the charging code keeps watching the battery) and `dwc3-otg` (the USB port). On Android that means the tablet
never suspends while plugged in. systemd does not ask the kernel about wake-up sources before suspending, so
here nothing stops it, and the USB port not coming back is what one gets for it. A real suspend is therefore to
be tried on battery, and Sinopia should not suspend while plugged in either: the charging code is not written
to be put to sleep.

What can wake the tablet, as the kernel lists it (`power/wakeup` = `enabled`): the power key, the volume keys,
the clock's alarm, the chargers and the USB port, the voice trigger of the microphones' processor.

**While sound plays.** A suspend asked while the speakers play or the microphones record is still refused by
the DSP (tried with a silent stream: two failed attempts per request, deep sleep and then idle). PipeWire offers
no way around it: a `Suspend` command sent to a node that streams are using does nothing. Android never gets
there, because playing holds a wake lock: the tablet keeps playing with the screen off. `sinopia-audio` does the
same with a lock of systemd's (`systemd-inhibit --list` shows it, "Sound is playing or being recorded"), held
while either device is open and for the few seconds PipeWire keeps it open afterwards. Tried in silence, with
the kernel's test at the first level: while playing or recording the request is turned down by the login
service ("Access denied") and the kernel is not asked; nine seconds after the end the lock is gone and the
same request passes. Bluetooth headphones do not go through the DSP and hold no lock.

Not done yet: a real suspend (the last step hands over to the firmware) and waking from it; and GNOME is still
told not to suspend (`input/50-sinopia-power.gschema.override`).

### 4.10 Wi-Fi: the country, and a 5 GHz band that hears nothing

**The country.** Samsung's driver keeps its own regulatory domain ("self-managed" in `iw reg get`) and starts in
the world one: channels 12 and 13 and all of 5 GHz are listen-only. `iw reg set` does not reach it. Android's
Wi-Fi HAL sends the country with an nl80211 vendor command: OUI `0x001a11`, subcommand `0x1017`, and as data one
nested attribute, type 1, holding the two letters. `iw … vendor send` cannot send it (its data is not nested and
the kernel answers "expected nested data"), so `wifi/sinopia-wifi` speaks netlink itself. Two things found by
trying: the driver refuses the command (`EPERM`) while the interface is down, and it remembers the country when
Wi-Fi is turned off and on again, until the next boot. So the service waits for the link to come up, sets the
country once and ends. The country is the two letters in `/etc/sinopia/wifi-country` or, without that file, the
country of the system's time zone (`zone.tab`). Afterwards `iw reg get` says `country IT: DFS-ETSI` and no
5 GHz channel is listen-only any more; from a cold boot that is 70 s after the kernel starts.

**5 GHz.** With the country set, a scan still finds nothing there. Measured on 2026-12-29: a laptop on the same
desk sees networks on 5180, 5220 and 5765 MHz, the last two at 64–75% signal; the tablet sees none, in passive
and in active scans, of the whole band or of single channels, while it sees twelve networks at 2.4 GHz. The radio
does stay on each 5 GHz channel: a scan takes about 130 ms per channel on either band, and the firmware answers
"scan done" with no frame in between. So the receiver is tuned and deaf.

Ruled out:

- the two alarming lines at start, `Error Loading wifi/wlbt_dcxo_caldata` and `RF_CHIP_VERSION: 0x0000: Error:
  check if RF chip is present`: both are in the driver's log taken under Android with the same kernel;
- a crystal calibration left behind in Android's EFS partition: its `wifi` folder holds only the MAC address
  (`.mac.info`, `.mac.cob`), which the boot probe already gives to the driver;
- the wrong configuration: the driver loads the tablet's own (`mx140_wlan.hcf`, platform
  `santa_s621p_tab_s10fe_2g4fem_rev01`), and the files it asks for and does not find (`mx140_localmib.hcf`,
  `mx140_common_sw.hcf`) are not in `/vendor` either;
- a forced antenna (`/sys/wifi/ant` is "not set").

**Under Android it works (2026-12-29).** With Magisk's `init_boot` and the same kernel (6.6.165), Android's
scan lists four networks at 5 GHz (5180 and 5220 MHz, the strongest at -48 dBm) beside seven at 2.4 GHz; a few
minutes earlier Linux, same kernel and same desk, listed thirteen at 2.4 GHz and none at 5. So the hardware and
the kernel are not the cause. Compared between the two, and found equal:

- every parameter of `scsc_wlan`, `scsc_mx`, `scsc_platform_mif` and `scsc_log_collection`, and the files in
  `/sys/wifi` (antenna "255", that is not set, in both);
- the firmware and the configuration files the driver loads (`mx140_wlan.hcf` and `mx140_wlan_sw.hcf` in both,
  the same ones missing in both);
- what the firmware is told about the country: `mlme_set_country_req(country:IT)` after the start in both.
  Android sends it with the private command `COUNTRY IT`, we with the vendor command. Our first tries, made
  before the WLAN service is up, are refused ("Rejected - WLAN service … is not started yet") and the one after
  the start goes through;
- the scan request: 37 channels in both.

Android's Wi-Fi HAL sends nothing that names a band (its log holds packet filters, statistics, NAN, usable
channels). Regulators and GPIOs, as the kernel shows them in debugfs, are the same too, voltages of the CPU
rails aside.

**The cause: the modem has to have been started.** Three tests under Android, same evening, same kernel:

| Modem | 5 GHz networks in the scan |
|---|---|
| started by Android as usual (`modem_state` `ONLINE`) | 4 or 5, in every scan |
| started, then put in reset (`ril-daemon` and `cpboot-daemon` stopped, `IOCTL_POWER_OFF` on `/dev/umts_boot0` with `tools/cpif-power.c`; the kernel log shows `pmucal_cp_reset_assert()`), Wi-Fi restarted | 4, in every scan |
| never started (a Magisk script binds an idle program over `/vendor/bin/cbd` before services start; `modem_state` `OFFLINE`) | **0 in three scans**, 7 or 8 networks at 2.4 GHz |

The third row is Linux's symptom, reproduced under Android. So the Wi-Fi driver needs nothing more: the modem,
when it boots, sets something up that the 5 GHz receive path depends on and that survives the modem being held
in reset. What exactly is not known (a switch or a filter of the radio front end shared with the cellular
bands would behave like this; a guess). The test script and the idle program were removed from Android
afterwards. **To get 5 GHz under Linux the modem has to be booted**: Android does it with `/vendor/bin/cbd`
(`cbd -d -t ss310 -P by-name/radio_a … -B umts_boot0 …`, `init.baseband.rc`), which loads the modem's firmware
from the `radio_a` partition through the kernel's `cpif` driver. That is also the first step towards the SIM.

For that comparison: the firmware's own messages reach the ring when the `scsc_mx` parameter
`mxlogger_force_to_host` is `Y` and Wi-Fi is restarted, but the Wi-Fi firmware says almost nothing (the
Bluetooth one says a lot): nothing was learnt from them.

**The dumps.** Every received frame shorter than an Ethernet header ("Packet dropped (Invalid SKB length)", one
every 20 to 50 seconds on the test network) made the driver collect its "sable" log: megabytes of firmware memory
gathered for a daemon that only exists in Android, 0.3 s of work and some fifty kernel log lines each time. The
parameter `sable_collection_off` of `scsc_log_collection` stops it (five lines are left); `sinopia-wifi` sets it.

### 4.11 Video decoding: the hardware decoder works with GStreamer

Since 2026-12-29 GStreamer decodes H.264, HEVC and VP9 with the tablet's decoder, up to 4K at 60 frames per
second, seeks and ends cleanly. It took five patches to Samsung's driver (`kernel/patch/mfc-*.patch`; two more
came later for FFmpeg, below), all on the
side that talks to programs: the hardware and its firmware worked from the start.

The decoder (`/dev/video6`, driver `MFC`) loads its firmware when the node is opened ("MFC normal v1710000c").
It was written for one client, Android's codec service, and **under our Linux it already decoded when asked the
way Android asks**: `video/mfc-decode-test`, a small program that talks V4L2 to the node one call at a time, with
buffers from the system dma-heap, got the frames out of the driver before any of the changes below but the
first, and frame 30 of the 720p test film was byte for byte the one FFmpeg decodes on a computer. A standard client (GStreamer's `v4l2h264dec`, FFmpeg's
`h264_v4l2m2m`) asks differently, and each difference stopped it:

| What the client met | Patch |
|---|---|
| The node did not say it is a memory-to-memory device: GStreamer asked for the single-planar formats, got `EINVAL` and dropped the device | `mfc-multiplanar-only.patch` |
| Buffers only as `USERPTR` or `DMABUF`: no `MMAP`, no `mmap`, no `EXPBUF`, and input buffers declared one byte long | `mfc-standard-clients.patch` |
| The frame format had to be set before the stream format, as Android does; otherwise parsing the header used a format that was not there (a NULL pointer in the kernel) | same |
| `TRY_FMT` overwrote the size found in the stream, and GStreamer asks about 1x1 and 32768x32768 after the header; `S_FMT` on the frames echoed the request instead of telling stride and plane sizes | same |
| Frame buffers allocated smaller than the driver's own check at `QBUF` wants | same |
| Planes 256 bytes longer than stride times height. GStreamer works the size out from stride and height, takes the longer buffers for another format and discards them when the queue stops; in a seek it does so holding a lock it then takes again, and **hangs** (GStreamer 1.28.5, `gst_v4l2_buffer_pool_flush`). The format now counts those bytes as two rows below the picture: 720 rows are told as 722, 1088 as 1090, and the compose rectangle says where the picture is | same |
| The end of the stream goes through a private control. An empty input buffer now does the same | same |
| The empty frame that ends the stream had no `V4L2_BUF_FLAG_LAST`: the pipeline never ended | `mfc-last-buffer.patch` |
| With B pictures one frame came out with the timestamp of another (0, 3, 2, 4, **0**, 7 instead of 0, 3, 2, 4, **1**, 7): in the driver's fast path (NAL-Q) a picture decoded while none is shown did not get its timestamp. GStreamer dropped a frame, "Too old frames, bug in decoder". This one is in the stock driver too; Android follows its own frame tags | `mfc-nalq-timestamp.patch` |
| AV1 was listed, and refused when chosen ("DEC AV1 is not supported"): the driver's table says this chip does not decode it. The list now follows that table, so a player falls back to software; the MPEG-2, MPEG-4 and VC-1 decoders left the list by the same rule | `mfc-standard-clients.patch` |
| Beside decoder and encoder there are "secure" nodes, for Android's protected content. Opened and given ordinary buffers, the hardware reads where it may not and the driver **restarts the tablet** (below). GStreamer made a decoder for each node, and a player picked the secure one for VP9. They can no longer be opened | `mfc-no-secure-nodes.patch` |

Buffers handed in as dma-bufs work as before. `gst-inspect-1.0 video4linux2` now lists `v4l2h264dec`,
`v4l2h265dec`, `v4l2vp8dec`, `v4l2vp9dec`, and the H.263, H.264, HEVC, MPEG-4, VP8 and VP9 encoders (not tried).
Mind the encoders' names: GStreamer gives the plain ones (`v4l2h264enc`) to the first node it meets, which is
`/dev/video10`, Samsung's "on the fly" encoder fed by the display hardware; the ordinary encoder, `/dev/video7`,
is `v4l2video7h264enc`.

**The restart, 2026-12-29.** `playbin3` with a VP9 film, and the tablet was back at the boot logo. The nodes are
`/dev/video6` `s5p-mfc-dec`, 7 `-enc`, 8 `-dec-secure`, 9 `-enc-secure`, 10 `-enc-otf`, 11 `-enc-otf-secure`. GStreamer
names the decoders of the second node `v4l2video8…dec`, with the same rank as the first, and among equals a player
takes them in alphabetical order: `v4l2h264dec` and `v4l2h265dec` come before `v4l2video8h264dec`, but
`v4l2video8vp9dec` comes before `v4l2vp9dec` (and the same for VP8). A secure instance works on protected
memory; with the film's ordinary buffer the memory protection unit reported the read ("S2MPU FAULT DETECTION",
"TZMP2_MFC0", "Access Permission fault", "READ") and the driver's handler does not recover: it dumps its state
and trips the watchdog (`__mfc_dump_info_and_stop_hw`, "WDTRESET right now!"). Nothing was lost. All of this was
read after the fact in `/proc/last_kmsg`, which on this tablet holds the kernel log of the boot before, followed
by the bootloader's own account of why it restarted ("RESET CAUSE - WATCHDOG RESET" and the caller): the first
place to look after any restart nobody asked for. With the patch the three secure nodes answer `ENODEV`, GStreamer
makes no element for them, and the same film plays.

**Measured** (2026-12-29, with the last two builds of the module, which differ only in the list of formats;
test films made with FFmpeg's `testsrc2`, 10 seconds each).

The driver alone, `mfc-decode-test --memory mmap`: 720p 300 frames in 0.60 s (about 500 frames per second), 1080p
at 60 with B pictures 600 frames in 2.2 s (about 275), every frame different, 600 distinct timestamps, the empty
frame marked as the last.

GStreamer, `gst-launch-1.0 filesrc ! … ! v4l2…dec ! fakesink sync=false`, the whole process from start to end.
The frames leave the decoder as dma-bufs (`video/x-raw(memory:DMABuf)`, `drm-format=NV12`):

| Film | Frames | Time | Against real time |
|---|---|---|---|
| H.264, 1280x720 at 30 | 300 | 0.7 s | 14 times faster |
| H.264, 1920x1080 at 60 | 600 | 2.2 s | 4.5 times faster |
| HEVC, 1920x1080 at 30 | 300 | 1.1–1.6 s | 6–9 times faster |
| VP9, 1920x1080 at 30 | 300 | 1.5–1.6 s | 6.5 times faster |
| H.264, 3840x2160 at 30 | 300 | 4.6–5.0 s | 2 times faster |
| HEVC, 3840x2160 at 60 | 600 | 7.0–8.1 s | 1.2–1.4 times faster |

On the CPU (`openh264dec`, one core) the first two took 1.7 s and 6.7 s.

Processor time of the player for 10 seconds of film at its own speed (user plus system, the `gst-launch-1.0`
process only, not the compositor):

| Film | Hardware | CPU decoder |
|---|---|---|
| 720p at 30, no display | 1.8 s | 7.2 s |
| 720p at 30, on the screen (`waylandsink`) | 2.4 s | 7.3 s |
| 1080p at 60, no display | 4.7 s | 9.2 s |
| 1080p at 60, on the screen | 3.8 s | 9.5 s |

On the screen, in the GNOME session, with `waylandsink`: 720p at 30 shows 296 frames of 300; 1080p at 60 shows
450 and drops 133 (about 46 frames per second), and the CPU decoder does the same (433 shown, 140 dropped). So
there the limit is the way to the screen, not the decoder: `waylandsink` settles with the compositor on plain
`video/x-raw` NV12, not on the decoder's dma-bufs, and every frame is copied.

**A player** (`gst-launch-1.0 playbin3 uri=…`, 2026-12-29) chooses the hardware decoders by itself for H.264,
HEVC and VP9, and a software one for AV1 (`av1dec`). GStreamer's players usually draw with OpenGL in their own
window, and that way is the good one: with `glimagesink` the decoder's dma-bufs enter OpenGL as they are
(`video/x-raw(memory:DMABuf)`, `drm-format=NV12`), with no copy by the processor. Frames shown and dropped
according to `fpsdisplaysink`, whose last report comes a little before the end of the film:

| Film | Frames | `glimagesink` | `waylandsink` |
|---|---|---|---|
| H.264, 1280x720 at 30 | 300 | 281 shown, 13 dropped | 283 shown, 2 dropped |
| H.264, 1920x1080 at 60 | 600 | 562 shown, 10 dropped | 460 shown, 122 dropped |
| VP9, 1920x1080 at 30 | 300 | 296 shown, none dropped | |
| HEVC, 3840x2160 at 60 | 600 | 579 shown, none dropped | |

Processor time of the player was 5 to 8 seconds for 10 seconds of film, more than with `waylandsink` (3 to 5):
not looked into, like the frames dropped at 720p.

**GNOME's video player** (Showtime 48, installed on the test system on 2026-12-29) does the same without being
told: `playbin3`, `v4l2h264dec`, `v4l2h265dec` or `v4l2vp9dec`, and every frame handed to GTK as a dma-buf
(`gtk4paintablesink`, "Created frame using DmabufTextureBuilder": 302 of 300 at 720p, 602 of 600 at 1080p at 60
and at 4K at 60, counting the first one twice). At 30 frames per second GTK draws them as they come. At 60 it
did not keep up: the sink said "Have too many pending frames" for 159 frames of 600 at 1080p and for 291 at
4K, frames replaced by the next one before being drawn. The cause was the compositor running on slow cores
(4.12); with that corrected, 6 of 600 and 30 of 600. How it looks is for eyes to say. The player used 9 to
10 seconds of processor for 15 of running, its start included. GTK also warns "FIXME: Implement the proper
colorstate for YUV dmabufs": colours not compared with a reference. Leap's package does not start as
installed ("Gst.init() takes exactly 1 argument"): it needs `python313-gst`, which it does not ask for.

**Why the compositor does not take the decoder's frames directly.** It offers its clients only RGB formats as
dma-bufs (seen with `GST_DEBUG=wldisplay:6`), so `waylandsink` falls back to shared memory. The reason is one
layer down (`gpu/dmabuf-formats`): our Vulkan driver offers NV12 with five modifiers, linear among them, but
EGL lists NV12, like every YUV format, with no modifier at all, and the compositor, it seems, leaves out what
has none (deduced from its list, not read in Mutter). In
Mesa 26.0.7 the Vulkan NV12 is the gallium format `G8_B8R8_420_UNORM` (`vk_format.c`), while the dma-buf format
NV12 is gallium's `NV12`, for which Zink has no Vulkan format and so no modifiers (`zink_init_format_props`,
`zink_query_dmabuf_modifiers`); importing in a client works all the same, as measured above. To be fixed in Zink, or to be checked in a newer Mesa; until then a player loses nothing, and what would
be gained is the compositor putting a film on a plane of the display by itself.

Seeking (`video/gst-seek-test`: preroll, three seeks, play to the end) works paused and playing, with H.264,
HEVC at 4K and VP9, to a null sink and on the screen.

**FFmpeg** (7.1.5 from Leap, 2026-12-29) needed two more patches. Leap builds it without the V4L2 wrappers
for H.264 and HEVC (`ffmpeg -decoders` lists `h263_`, `mpeg1_`, `mpeg2_`, `mpeg4_`, `vp8_` and `vp9_v4l2m2m`
only), so on Leap anything that decodes through FFmpeg stays in software for those two whatever the driver
does. With VP9, `ffmpeg -c:v vp9_v4l2m2m -i film -f null -` warned "the v4l2 driver does not support end of
stream VIDIOC_SUBSCRIBE_EVENT" and then waited in `poll` for ever.

The warning was not the cause: read in FFmpeg 7.1 (`libavcodec/v4l2_context.c`, `v4l2_m2m_dec.c`), the V4L2
events are optional, the change of resolution when the container gives the size, the end of the stream always.
There were two stops, both seen with `strace`:

- FFmpeg waits for a frame with one `poll` for reading and writing together, and goes back to feeding the
  decoder when told there is room. Samsung's `mfc_poll` looked at the source queue whenever writing was asked
  about, and at the destination queue only otherwise: 57 answers, all "room to write", none "a frame to read";
  20 packets queued, not one frame taken. `mfc-poll-both-queues.patch` answers for both. With it all 300
  frames came out, and FFmpeg hung at the end instead.
- At the end FFmpeg sends the decoder's stop command, `VIDIOC_DECODER_CMD`, which the driver did not have,
  and then stops the source queue instead: for this driver that is a flush (what a seek does), so the empty
  frame that ends the stream never came. `mfc-decoder-stop-command.patch` adds the command: it does what
  Android's "last buffer" flag does, on the last source buffer still waiting or, with none left, on the
  state of the instance. It is refused before the first frame when nothing waits and for a stream spread
  over two cores (8K), where the client falls back.

With both, the same command decodes the 300 frames of the 1080p VP9 film at 127 a second (under `strace`) and
ends by itself, the last buffer flagged. GStreamer uses the stop command too when there is one (before, it
queued an empty buffer): `playbin3` on H.264, HEVC at 4K and VP9 ends as before, the seek test passes on
H.264, HEVC and VP9. The V4L2 events are still not there; nothing tried so far needs them.

**A browser: GNOME Web** (Epiphany 48.5 with WebKitGTK 2.54.3 from Leap, 2026-12-29). Out of the box it shows
nothing: every page ends with "Web process crashed", again and again. The kernel says "undefined instruction
in libjavascriptcoregtk", at an instruction that is perfectly defined (`stp x29, x30, [sp, #-16]!`) reached
by a `blr`, with a branch type pending in the processor state: a branch target fault. The tablet's processor
has BTI, Leap marks the library as built for it (GNU property note, BTI and PAC), and the interpreter inside
it is hand-written assembly with no landing instructions. It was reported to WebKit in 2022 (bug 245697);
reports from Fedora and Debian describe the same crash and the cure packagers use, building WebKitGTK with
`-mbranch-protection=pac-ret`. Every program that shows a page with WebKitGTK should fail the same way, on
any processor with BTI; only GNOME Web was tried. GNOME Shell's own JavaScript engine (`libmozjs`) carries no
mark and is not affected.

`web/sinopia-webkit-bti` clears that one bit in the installed library, which is what the other build flag
amounts to (a service repeats it at boot, since a package update brings the mark back). With it, pages load
and scripts run. A page with a `<video>`, served from the tablet itself, asked once a second how far it was:

| Film | Decoder | Frames | Web process, of one core |
|---|---|---|---|
| H.264 1080p60 | `v4l2h264dec`, inside WebKit's sandbox | 455 in 7.6 s | 46% |
| HEVC 2160p60 | `v4l2h265dec` | 353 in 5.9 s | 51% |
| VP9 1080p30 | `v4l2vp9dec` | 291 in 9.7 s | 35% |
| VP9 1080p30, hardware decoder ranked out | `vp9dec`, software | 168 of 300 in 10 s | 149% |

VP9 needed one more thing. At first the page's process ended as the film started, right after the line
"GStreamer-CRITICAL … gst_structure_remove_field: assertion 'IS_MUTABLE (structure)' failed", with a SIGTRAP
it raised itself. Two things meet there:

- GNOME Web makes GLib's "critical" warnings fatal in its processes unless `G_DEBUG` is set (seen: with the
  variable set to anything the same page plays; its library calls `g_log_set_always_fatal`).
  `web/60-sinopia-web.conf` sets it for the session, to a word GLib does not know. An empty value is dropped
  by the session, and the variable is only read when the user's service manager starts.
- The warning is GStreamer's (`gst_v4l2_object_set_format_full`, 1.28.5). The film's caps say
  `colorimetry=2:0:0:0`, a range and nothing else; GStreamer then leaves the colorspace to the driver, the
  driver answers "default" (0), GStreamer takes that for a driver that misbehaves and tries to take the
  colorimetry out of caps it may not write to. The same line appears with `gst-launch-1.0` and `playbin3`,
  where it only is a line. The driver could answer with a colorspace of its own; but the kernel clears the
  range, matrix and transfer the client sent whenever the colorspace is "default", so the driver cannot echo
  them, and a stream that says "full range" and nothing else would then be refused outright ("Device does
  not support … colorimetry") where today it plays. Left as it is.

`video/web-video-test` is the page and the small server used for these counts. After the first pass of a
looping film the position the page reads stays at the end while the frames go on (seen with VP9 only; not
looked into).

**Streaming in pieces works.** Media Source Extensions is what the large video sites use: the page fetches
the film in segments and may change quality on the way. A public DASH stream (H.264, played with dash.js
from a page of ours) starts at 480×270, is at 3840×2160 and 12 Mbit/s ten seconds later, a second decoder
instance taking over, and after two minutes the page has counted 3346 frames in 111.5 s, none dropped, with
the page's process at 46% of one core and GNOME Shell at 23%. The picture was looked at in a screenshot
(`tools/gnome-shot.py`).

**Three things found with real pages** (2026-12-29), none of them in the decoder:

1. *A page of YouTube ended the page's process after twenty seconds*, with "u_blitter:554: Caught
   recursion. This is a driver bug" 3872 times in three seconds, the same count each time: Mesa's blitter
   calling itself until the stack is used up. It is how the page is drawn, not the film: it happens with
   the video path switched to plain memory too. WebKit draws with Skia on the GPU and uses multisampling
   where the driver offers it; with `WEBKIT_SKIA_MSAA_SAMPLE_COUNT=0` the same page draws and its film
   plays, and with Skia on the CPU (`WEBKIT_SKIA_ENABLE_CPU_RENDERING=1`) as well. The first is now in
   `web/60-sinopia-web.conf`. The fault itself is in OpenGL over our Vulkan driver (Zink, Mesa 26.0.7, on
   `radv-xclipse`) and is not found yet: which multisampled operation, and why Zink falls back to the
   blitter for it.
2. *A page that copies the film's picture ends its process*: `drawImage(video)` into a canvas, which
   sites do for a glow around the film or for previews. `web-video-test` does it with `&canvas=1`: every
   time, at the first copy. The core says `free(): invalid pointer` in GStreamer's `_mem_free`
   (`gstglbasememory.c`), and one line of `gst-launch-1.0` does the same without a browser, each time
   with a different end (invalid pointer, segmentation fault, bus error):

       gst-launch-1.0 filesrc location=film.mp4 ! qtdemux ! h264parse ! v4l2h264dec ! glupload ! \
           'video/x-raw(memory:GLMemory),format=RGBA,texture-target=2D' ! gldownload ! \
           video/x-raw,format=RGBA ! videoconvert ! video/x-raw,format=BGRA ! fakesink

   Three things line up. EGL here lists NV12 and the other video formats with no modifiers (above, and
   `gpu/dmabuf-formats`), so it never gets to say that such a buffer may only be sampled as an external
   texture, which is what Mesa says where it has modifiers to say it about. GStreamer, with no
   word on it, takes the buffer as an ordinary RGBA texture ("no modifier info; consider only linear is
   supported", `gstglcontext_egl.c`). Sampling that texture works, which is why films show; reading it
   back, which is what a copy needs, writes outside the memory it was given. With the texture declared
   external in the same line (`texture-target=external-oes ! glcolorconvert`) the read-back is right,
   picture checked, and a film from software in place of the decoder is right either way.
   There is a way round it in WebKit, `WEBKIT_GST_DISABLE_GL_SINK=1`: frames go to the page through plain
   memory, the copy works, and it costs. H.264 1080p60 still shows 60 frames a second with the page's
   process at 116% of a core in place of 46%; HEVC 2160p60 falls to 35 a second at 153%; VP9 1080p30 keeps
   30 at 98%. It was not switched on.

   **Remedied in GStreamer** (same day). `video/patch/gstgl-yuv-dmabuf-external-only.patch`: where the
   library builds its list of dma-buf formats, a format that EGL lists with no modifier gets the implicit
   one recorded once, marked external-only unless GStreamer knows the format as RGB or grey. (The library
   made that modifier up in four places, always as fit for a 2D texture, while its own debug table already
   printed "external only" for such formats.) `video/gstgl.sh` rebuilds the distribution's own source
   package with the patch, inside Leap 16.1 for arm64 in a container, with the compiler flags read from
   the debug information of the distribution's build; the library exports the same 433 symbols, asks for
   the same ones and is marked for BTI and PAC like the original. `video/gstgl-install.sh` puts the one
   package, `libgstgl-1_0-0`, on the tablet (release `.sinopia1`). With it the uploader takes the decoder's
   frames plane by plane ("Dmabuf") and `glcolorconvert` makes the RGBA picture: the line above with
   `glcolorconvert` after `glupload` ends well, the picture read back is right (checked), and in GNOME Web
   the canvas page runs with no core left: H.264 1080p60 with four copies a second shows 54 frames a
   second with all the browser's processes at 109% of a core (78% without the copies), HEVC 2160p60 52 at
   136% (82% without). The line above as it is, with no `glcolorconvert`, now fails to link, which is the
   honest answer. To keep in mind: an update of the distribution's package takes ours away, and the fault
   with it comes back (`docs/todo.md`).
3. *YouTube stops by itself.* Embedded in a page of ours, or on its own page past the cookie question,
   the film plays through the hardware decoder (VP9, 854×480, it never asks for more) and after 30 to
   50 seconds the player gives up: "Something went wrong. Refresh or try again later", error 5 through its
   interface. WebKit's log shows the page fetching nothing more after the first half minute and then
   closing its media source itself, with twenty seconds still buffered and the decoder healthy. This looked
   like WebKit bug 289194 (YouTube answering 403 to WebKitGTK by its User-Agent), **but Firefox and
   Chromium stop at the same place**: the same embedded film (`web-video-test`, `?youtube=`) ends with
   error 5 at 45.8 s in Firefox and at 43.5 s in Chromium, at "hd720" in both. So it is not the browser
   engine; what the three runs share is this tablet, this network and a page served from 127.0.0.1 with
   nobody signed in. Not looked into further. To be tried by hand, on YouTube's own page.

**Other browsers** (2026-12-29). Firefox 153.9 ESR and Chromium 159 are the distribution's packages,
Ladybird 2026.52.1 is the project's own AppImage for arm64 (checksum as published); none was installed:
each was unpacked into memory (`/tmp`), run from there and removed. `video/web-video-bench` runs a browser
on one page of `web-video-test` and adds what a page cannot know: the processor time of all the browser's
processes, the compositor's, and whether one of them holds the hardware decoder. Frames shown per second,
and the browser's processes in percent of one core (the count loses the last second of each round of a
film, so 56 stands for 60 and 27 for 30):

| Film | GNOME Web 48.5 (WebKitGTK 2.54.3) | Firefox 153.9 ESR | Chromium 159 |
|---|---|---|---|
| H.264 720p30 | 27, 64%, hardware | 30, 131% | 29, 128% |
| H.264 1080p60 | 56, 78%, hardware | none: every frame dropped, 125% | decode error |
| H.264 2160p30 | 27, 61%, hardware | none: every frame dropped, 94% | decode error |
| VP9 1080p30 | plays (the page counted 40 a second, not explained), 58%, hardware | 30, 125% | 29, 157% |
| AV1 1080p30 | 25, 205%, software | 30, 146% | 29, 167% |
| HEVC 1080p30 | 27, 60%, hardware | not supported | not supported |
| HEVC 2160p60 | 56, 82%, hardware | not supported | not supported |
| Film copied into a canvas | works with the rebuilt library | works | works |
| YouTube embedded | stops at 43 to 50 s | stops at 45.8 s | stops at 43.5 s |
| Pages drawn by | the GPU | the GPU (WebRender) | the GPU |

- *Firefox* starts and draws with the GPU (about:support: "Compositing: WebRender", renderer Zink on
  RADV). It decodes in software only: its table has "Hardware Decoding: Unsupported" for every format and
  no HEVC at all, although its own probe sees the decoder (`v4l2test -d /dev/video6`: supported, H264 VP80
  VP90 HEVC). VP9 and AV1 at 1080p30 are whole; H.264 above 720p shows nothing, every frame late
  (probably its OpenH264 plugin, the profile downloads one: Leap's FFmpeg has no H.264). With WebRender
  on the CPU instead (`gfx.webrender.software`) the same, at 228% for 720p. Its User-Agent says x86_64.
  One profile stopped starting (exit 0, no message) after several forced stops; a new one was fine.
- *Chromium* starts as an ordinary user with no switch about its sandbox, draws with the GPU (its GPU process loads Zink and RADV, not
  SwiftShader), decodes in software (it tries VA-API only, and there is none). VP9, AV1 and H.264 720p
  are whole; H.264 1080p60 and 2160p30 end with "PIPELINE_ERROR_DECODE". It moves its processes to a
  control group of its own, which the measuring tool follows.
- *Ladybird* starts, shows its window and loads our test page, scripts included, but plays nothing
  ("The media server is gone") and a page of Wikipedia ends in "This tab crashed". Its log: "Unable to
  map font catalog: mmap: Operation not permitted" and "Refusing a malformed shared memory payload".
  At the time a short Python test with `memfd_create` and `F_SEAL_WRITE` gave EPERM for a shared
  read-only mapping and succeeded for a private one. The report predates the move to 6.6.165.
  [The Ladybird study](ladybird-study.md) traces the two mapping paths and the separate fixes
  in Linux and Ladybird. Playback on the updated kernel still needs testing.

For films, then, GNOME Web is the one browser here that uses the hardware, and the only one that plays
1080p60, 4K and HEVC. Firefox and Chromium are usable for pages, and for films up to 1080p30 in VP9 or AV1
at well over one core.

Reading the 5 GB core of a page's process with gdb on the tablet filled the slow card's queue for ten
minutes and made the journal service miss its watchdog twice. `sinopia-backtrace` now cuts the stacks and
keeps gdb off the network; the names of the frames came from openSUSE's debuginfod, on the laptop, from the
build ids.

**Not tried**: 10 bit and HDR, interlaced streams, VP8, the encoders, sound together with the pictures in a
browser, and nobody has watched a film yet: all of the above is counted, or seen in screenshots, not
watched. A change of size inside a stream was seen only as the browser does it, with a new decoder.

**The module has to be the one loaded at boot.** Swapping it in afterwards, as was done for Bluetooth, does not
work: the stock driver can be unloaded, but its second probe fails ("failed to get drm register mem region") and
the first program that opens the node, udev's `v4l_id`, takes the kernel down. Tried on 2026-12-29: panic and
reboot, nothing lost. The probe carries our build and puts it over the stock one before the modules are loaded
(`sonda/super.sh`, `docs/boot-probe.md` section 20). Android keeps the stock module.

Every time GStreamer rebuilds its list of devices it also asks Samsung's camera nodes what they are, and each
answer leaves a warning with a full trace in the kernel log (`v4l_querycap`, 262 in one boot): the camera driver
does not fill in its capabilities. Harmless, noisy, and slow the first time (3 s).

### 4.12 Smoothness: the compositor and Samsung's scheduler

2026-12-29. The panel runs at 90 Hz, and the first measure in a session said the desktop did not: a trivial
OpenGL program in a window (`es2gears_wayland`, which draws as often as the compositor lets it) got 57 to 75
frames a second, not 90. GNOME's video player, given a film at 60, had frames replaced before they were drawn
(4.11).

The graphics processor was not the limit. GNOME Shell's drawing thread was busy 40 to 60% of the time, and it
was doing that on whatever core it happened to be, slow ones included, at a middling frequency (1.4 of 1.95 GHz
on the slow cores, the fastest core mostly at its lowest step). The frequencies are set by Samsung's scheduler
(EMS, governor `energy_aware`), which on Android favours the programs in front through the groups Android puts
them in (`/sys/kernel/ems/emstune/cur_set`: columns `fg`, `ta`, ...). Here everything is in the first column
and nothing is favoured. What was tried, each for 10 seconds:

| Change | Frames a second |
|---|---|
| None | 57 to 75 |
| EMS mode "performance" or "balance" (`emstune/req_mode`) | 65 to 75 |
| The shell confined to the fast cores (`taskset`, cores 4 to 7, or 7 alone) | 55 to 67 |
| The shell's threads with a floor on their utilisation (`uclampset -m`): 128 | 75 to 78 |
| 256 or 384 | 79 to 81 |
| 512 | 85 to 88 |
| 768 or 1024 | 86 to 88 |

The floor (the kernel's utilisation clamp, a standard Linux interface that Samsung's scheduler honours) is what
works: it tells the scheduler to treat the thread as at least half the load of the fastest core, which sends
it to a fast core at a fair frequency. `session/50-sinopia-cpu.conf` sets it to 512 on every thread of GNOME
Shell when the shell starts, for every user (a user may set it on its own programs). After a restart of the
session: 46 threads with the floor, 85 to 89 frames a second, and in the video player 6 frames of 600 replaced
at 1080p at 60 (159 before) and 30 of 600 at 4K at 60 (291 before).

Not done: the programs themselves get nothing, so a heavy one still runs slow where Android would push it; the
last frames to 90; what it costs in battery, which cannot be read with the cable in (the floor only counts while
the shell is drawing); the times of single frames, which a count per second hides. And nobody has yet said how
it feels in the hand.

## 5. Proposed order

1. **Rotation**: turn the tablet in the hands and see whether the screen follows the right way (4.1).
2. **Audio and Bluetooth**: listen to the speakers (left, right, volume) and pair a device (4.2, 4.3). Then
   microphones and the speaker protection at high volume.
3. Tests with no further work: suspend, USB host mode, GNOME's on-screen keyboard, pen and palm in GNOME, video.
4. Modem, GPS, cameras, fingerprint: only if the Android-container route is studied.
