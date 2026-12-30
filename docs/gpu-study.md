# Study of the GPU (2026-12-28)

Question: can the Tab S10 FE's GPU (Samsung Xclipse 540, AMD design) be used from Linux, without Android's drivers?

## 1. Short answer

Yes for Vulkan, tested: the free RADV driver, in the `JimVulkan/radv-xclipse` adaptation, built by us for Linux
(arm64, glibc), recognises the GPU and draws. Off screen, at the panel's resolution, `vkmark` makes between 600 and
1160 frames per second; drawing on the CPU made between 7 and 16 (`docs/boot-probe.md`, section 18).

Yes for OpenGL too, with no other code: Zink (OpenGL translated into Vulkan, part of Mesa) on top of that driver gives
OpenGL 4.6 and OpenGL ES 3.2, and a compositor (weston) with an OpenGL program inside draws correctly (section 6).

And it reaches the panel: GNOME 48 on openSUSE Leap 16.1 draws with the GPU on the tablet, without
stripes (section 9). Getting there took finding the cause of the stripes (section 5) and fixing Samsung's display
driver (section 8).

## 2. What is in the tablet

- Kernel driver: `sgpu`, a vendor module, derived from `amdgpu`. To the tools it presents itself as
  "amdgpu 3.49.0"; it uses the same calls (`DRM_AMDGPU_*`) plus some of its own (`DRM_SGPU_*`). Samsung publishes
  the sources with those of the kernel (`exynos/external-modules/sgpu`).
- Nodes: `/dev/dri/card0` and `/dev/dri/renderD128` are the GPU; `/dev/dri/card1` is the display (`exynos-drm`), with
  the `DSI-1` panel. They are two separate devices: the one that draws is not the one that shows, as in a laptop with
  two graphics cards.
- In Android the libraries are closed (`vulkan.samsung.so`, `libEGL_samsung.so`, `libGLESv2_samsung.so`). They are not
  used here.

## 3. The Vulkan driver

`JimVulkan/radv-xclipse` (MIT license, like Mesa) is the RADV of Mesa 27.0.0-devel adapted to Xclipse GPUs. The tablet's
540 (codename "ARIEL") is listed there as written but never tested by the author, who does not have the device.

Built on the laptop, inside a Debian 13 container that compiles for arm64:

```sh
gpu/radv.sh
```

The script downloads the sources at commit `1fb017b` (version 1.9.5 of 2026-12-08) into
`~/scratch/work/s10fe-gpu/radv-xclipse` (`S10FE_GPU_WORK` to change the place) and runs the project's `build-glibc.sh`
with `gpu/aarch64-debian.ini`. Out comes a 5.7 MB archive with `libvulkan_radeon.so` and the file that presents it
to Vulkan (`radeon_xclipse_icd.aarch64.json`, which looks for it in `/usr/lib/xclipse`).

The library wants glibc: on Alpine (musl) it does not load. The tests were done in a Debian 13 container
of the ordinary user `prova`, with Podman, giving the container only the `/dev/dri/renderD128` node:

```sh
podman run --rm --device /dev/dri/renderD128 -v <driver directory>:/usr/lib/xclipse:ro \
    -e VK_ICD_FILENAMES=/usr/lib/xclipse/radeon_xclipse_icd.aarch64.json <image> vulkaninfo --summary
```

## 4. Outcome on the tablet

Our kernel, test probe, Alpine on the card, user `prova`.

`vulkaninfo --summary`:

```
apiVersion         = 1.4.368
vendorID           = 0x144d
deviceID           = 0x2300100
deviceType         = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
deviceName         = AMD Radeon Graphics (RADV ARIEL)
driverInfo         = Mesa 27.0.0-devel (git-1fb017bd6f)
```

Debian's `vkmark` 2025.01, `--winsys headless -s 1440x2304`, one scene at a time (5 seconds, 3 for `clear`):

| Scene | Frames per second |
|---|---|
| `clear` | 1136 |
| `vertex` | 827 |
| `texture` | 617 |
| `shading` | 630 |
| `cube` | 1162 |
| `effect2d` | 745 |
| `desktop` | 722 |

Every run exited with 0. In the kernel log no `sgpu` errors, no hangs, no resets. The driver
warns that the kernel's interface version (3.49) is older than the one it expects (3.59) and goes on.

Limits of this test:

- it is off screen: nobody looked at any picture, so it says that the GPU works and how fast, not that what
  it draws is right;
- the numbers with no screen to wait for are not those a session will show;
- a single series of runs, with the tablet cool.

## 5. The stripes on the panel: the cause

In the sources of the display driver (`exynos/soc-series/s-android15/drivers/dpu`):

- `exynos_drm_dpp.c`, `dpp_convert_plane_state_to_config()`: `config->src.f_w = fb->width;`
- `cal_sl/dpp_reg.c`: `dma_write(id, RDMA_SRC_WIDTH, IDMA_SRC_WIDTH(src->f_w));`

As the width of a row in memory the hardware receives the declared width of the framebuffer. The row pitch
(`pitches[0]`) is only used to compute how big the memory is (`exynos_drm_fb.c`) and then nobody looks at it again. So:

- a framebuffer 1440 wide with rows of 1440 pixels (pitch 5760) looks right: it is the case of the dumb buffers that
  drawing on the CPU with pixman uses;
- a framebuffer 1440 wide with rows of 1472 pixels (pitch 5888) shows up as skewed stripes: it is what allocators that
  align rows to 64 pixels give, like the one of Mesa on the CPU tried in section 18 of the probe.

Ways out, from the least to the most invasive:

1. the compositor draws with the GPU and copies the result into a dumb buffer of the display (pitch 5760): it is what
   GNOME already does with screens that have no GPU of their own (DisplayLink, for example);
2. declare the framebuffer as wide as the row in memory (1472) and show only the 1440 part: it requires
   changing the compositor;
3. fix the driver (`f_w` from the row pitch): two lines, but it is a vendor module, to be rebuilt and
   loaded in place of the stock one.

## 6. OpenGL: Zink on top of the Vulkan driver

`JimVulkan/radeonsi-xclipse`, the direct OpenGL driver, is made for Android (it builds with the NDK, uses Android's
buffers) and claims to work only on the Xclipse 920 and 530: it is not a ready road. Zink, instead, is already in every
recent Mesa. In the same Debian 13 container (Mesa 25.0.7), with `MESA_LOADER_DRIVER_OVERRIDE=zink`:

- `eglinfo -B -p surfaceless`: `OpenGL core profile version: 4.6`, `OpenGL ES 3.2`,
  `renderer: zink Vulkan 1.4(AMD Radeon Graphics (RADV ARIEL) (MESA_RADV))`;
- weston 14 without a screen (`--backend=headless --renderer=gl`, 1440×2304) uses the same renderer and declares
  `dmabuf support: modifiers`; inside it, `glmark2-es2-wayland` in a full-size window:

| Scene | Frames per second |
|---|---|
| `build` | 654 |
| `texture` | 543 |
| `shading` | 524 |
| `refract` | 41 |
| `terrain` | 69 |

A screenshot of weston with `glmark2` running (`weston-screenshooter`), copied to the laptop and looked at: desktop,
bar and shaded model are correct. Here the screenshot proves what is needed: that the picture made by the GPU,
passed from the program to the compositor without copies and composed again by the GPU, is right. It says nothing about
the panel.

## 7. From the GPU to the panel: what does not fit

Tried with unmodified programs, in the container, with the session stopped:

| Test | Outcome |
|---|---|
| `kmscube` on the display (`/dev/dri/card1`) with Zink | Mesa finds no Vulkan GPU for that node and falls back to the CPU (`llvmpipe`); then `failed to set mode: Invalid argument` |
| sway 1.10 (wlroots 0.18) with `WLR_RENDER_DRM_DEVICE=/dev/dri/renderD128` | the renderer starts on the GPU (`GL renderer: zink … RADV ARIEL`), but it allocates the buffers on the display without a modifier and Zink refuses them: `display server doesn't support DRI3 modifiers and driver can't handle INVALID<->LINEAR` |

What lies underneath, read with `modetest` and in the sources:

- the display has a render node too (`renderD129`), so compositors do not recognise it as "screen only"
  and do not go looking for the GPU by themselves;
- the display's planes declare only Samsung modifiers in `IN_FORMATS` (`COLORMAP`, `PROTECTION`): the linear
  one, which the driver accepts, is not in the list. A compositor that chooses from there finds none and falls back to
  "no modifier";
- the ignored row pitch (section 5).

They all follow from a driver written for a single client, Android's compositor.

## 8. The fixed display driver

Two changes to `exynos-drm.ko`, in `kernel/patch/`:

- `video-pitch-and-linear.patch`: for linear RGB buffers the row length comes from the pitch; the linear
  modifier goes into `IN_FORMATS`;
- `video-dqe-class-name.patch`: fixes a bug that makes the kernel panic when a system with udev starts
  (`docs/boot-probe.md`, section 19).

```sh
kernel/modules.sh video kernel/patch/video-pitch-and-linear.patch kernel/patch/video-dqe-class-name.patch
```

The rebuilt module has the same version and the same 421 symbol requests, with the same checksums, as the stock
one; of the 50 symbols it exports, the 20 used by other stock modules have the same checksum. `sonda/build.sh`
strips its debug information (7.0 MB → 1.6 MB; the stock one is 1.5 MB) and `sonda/ramdisk.spec` puts it
in `/lib/modules/exynos-drm.ko`, in place of the one that comes from `vendor_boot`. Android is not touched: it uses
its own modules.

## 9. GNOME on the panel with the GPU

`btrfs` kernel, probe with the fixed display driver, openSUSE Leap 16.1 as PID 1 with the `gnome_basic` pattern
(GNOME 48.8, Mesa 26.0.7; `docs/boot-probe.md`, section 19). Of ours there are three files in the system, put there by
`gpu/install.sh`:

| File | What it is for |
|---|---|
| `/usr/lib/xclipse/libvulkan_radeon.so` | the Vulkan driver of section 3 |
| `/etc/vulkan/icd.d/radeon_xclipse_icd.aarch64.json` | presents it to Vulkan |
| `/usr/share/drirc.d/10-xclipse.conf` | tells Mesa to use Zink for the GPU |

The third is needed because the kernel driver presents itself as `amdgpu`: Mesa would load its own `radeonsi`, which
does not know this GPU (`amdgpu: ac_query_gpu_info failed`), and would fall back to the CPU. With that file `eglinfo`
gives `zink Vulkan 1.4(AMD Radeon Graphics (RADV ARIEL))` on every platform, GBM included, without environment
variables. (openSUSE's Mesa reads `/usr/share/drirc.d/`, not `/etc/drirc`.)

With GDM started, from the log of `gnome-shell`:

```
Added device '/dev/dri/card0' (amdgpu) using non-atomic mode setting.
Added device '/dev/dri/card1' (exynos-drmdpu) using atomic mode setting.
Created gbm renderer for '/dev/dri/card0'
Created gbm renderer for '/dev/dri/card1'
Integrated GPU /dev/dri/card0 selected as primary
```

GNOME treats the tablet as a laptop with two graphics cards: it draws with the GPU and shows with the display. On the
display's primary plane (`/sys/kernel/debug/dri/1/state` and `framebuffer`) there is a framebuffer of `gnome-shell`,
1440×2304, format `AR30`, linear modifier, **pitch 5888**: it is the GPU's buffer, shown without copies. It is the
case that gave the stripes with the stock driver.

**On the panel it looks right**: a photograph shows GNOME Settings and the notification panel, straight
lines, sharp text. At rest the CPU is at 3%.

Found in this test:

- with scale 2 (the one GNOME chose) the screen is 720 logical pixels wide and GNOME's panels do not fit:
  the calendar comes out cut on the left. With fractional scaling on (`scale-monitor-framebuffer`) and scale
  1.5 the screen is 960×1536;
- GNOME says that NetworkManager is not running: the test system does not have it, Alpine still holds the network;
- overwriting the Vulkan driver in place while the session is on brings `gnome-shell` down (`gpu/install.sh`
  now copies and then swaps);
- one error line from Zink at start (`vkCreateImage failed
  (VK_ERROR_INVALID_DRM_FORMAT_MODIFIER_PLANE_LAYOUT_EXT)`): a refused import, after which GNOME chooses
  the path without copies. Not looked into further.

Since then: frames per second in a session were measured, and the compositor moved to the fast cores
(`docs/hardware.md`, 4.12); video in 4.11. Not tested at the time: how smooth it is, applications, video, the
on-screen keyboard, GNOME turning the screen off and on again, rotation, power consumption.
