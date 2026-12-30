"""Check the linked payload in the container and the packaged image on the host."""
import argparse
import re
import struct
import subprocess
import sys
from pathlib import Path


def check_embedded():
    image = Path("Image").read_bytes()
    symbols = {}
    for line in subprocess.check_output(["llvm-nm", "out/vmlinux"], text=True).splitlines():
        fields = line.split()
        if len(fields) == 3:
            address, _, name = fields
            symbols[name] = int(address, 16)

    for name, file in (("sinopia_fdt", "gts10fe.dtb"), ("__initramfs_start", "init.cpio")):
        offset = symbols[name] - symbols["_text"]
        blob = Path(file).read_bytes()
        if not blob or offset < 0 or not image.startswith(blob, offset):
            raise SystemExit(f"Wrong or missing {file} at {name}")
        print(f"{file} at Image + {offset:#x}, {len(blob)} bytes")

    fdt = symbols["sinopia_fdt"]
    if (fdt % 8 or fdt < symbols["__start_rodata"] or
            fdt + Path("gts10fe.dtb").stat().st_size > symbols["__inittext_begin"]):
        raise SystemExit("DTB outside the early read-only mapping or misaligned")


def defines(path):
    return {name: int(value, 0) for name, value in
            re.findall(r"^#define[ \t]+(\w+)[ \t]+(0x[0-9a-f]+|[0-9]+)$", path.read_text(), re.M)}


def check_boot(path, template):
    project = Path(__file__).resolve().parent
    sys.path.insert(0, str(project.parent / "tools"))
    from s10fe_img import BOOT_PARTITION_SIZE, check_boot_image

    output = path.parent
    image = (output / "Image").read_bytes()
    boot = path.read_bytes()
    if len(boot) != BOOT_PARTITION_SIZE:
        raise SystemExit("Wrong BOOT_A image size")
    check_boot_image(boot, template.read_bytes(), image)

    hardware = defines(project / "board.h")
    trial = defines(output / "trial.h")
    span, = struct.unpack_from("<Q", image, 16)
    if not len(image) <= span <= hardware["LOADER_INITRD_START"] - hardware["IMAGE_LOAD_ADDR"]:
        raise SystemExit("Image span overlaps the observed loader initrd")

    dtb = output / "gts10fe.dtb"
    if not 0 < dtb.stat().st_size <= 2 * 1024 * 1024:
        raise SystemExit("DTB exceeds the arm64 boot protocol limit")

    def get(node, prop, kind):
        return subprocess.check_output(["fdtget", "-t", kind, str(dtb), node, prop],
                                       text=True).strip()

    def expect(node, prop, *values):
        if isinstance(values[0], str):
            found = get(node, prop, "s")
            expected = " ".join(values)
        else:
            found = tuple(int(value, 16) for value in get(node, prop, "x").split())
            expected = values
        if found != expected:
            raise SystemExit(f"{node}/{prop}: got {found!r}, expected {expected!r}")

    soc = "/soc@0"
    pmu = f"{soc}/system-controller@{hardware['PMU_BASE']:x}"
    expect(pmu, "compatible", "samsung,exynos991-pmu", "syscon", "simple-mfd")
    expect(pmu, "reg", hardware["PMU_BASE"], hardware["PMU_SIZE"])
    mode = pmu + "/reboot-mode"
    expect(mode, "compatible", "syscon-reboot-mode")
    expect(mode, "offset", hardware["INFORM3"])
    expect(mode, "mode-download", hardware["INFORM3_DOWNLOAD"])
    expect(mode, "samsung,normal-boot-field", hardware["INFORM2"],
           hardware["INFORM2_NORMAL_MASK"], hardware["INFORM2_NORMAL_VALUE"])
    reset = pmu + "/reboot"
    expect(reset, "compatible", "syscon-reboot")
    expect(reset, "offset", hardware["PMU_SWRESET"])
    expect(reset, "value", hardware["PMU_SWRESET_VALUE"])
    expect(reset, "priority", hardware["PMU_RESET_PRIORITY"])
    wdt = f"{soc}/watchdog@{hardware['WDT_BASE']:x}"
    expect(wdt, "compatible", "samsung,exynos8855-wdt")
    expect(wdt, "reg", hardware["WDT_BASE"], hardware["WDT_SIZE"])
    expect(wdt, "interrupts", 0, hardware["WDT_IRQ"], 4)
    expect(wdt, "samsung,cluster-index", hardware["WDT_CLUSTER"])
    expect(wdt, "samsung,syscon-phandle", int(get(pmu, "phandle", "x"), 16))
    expect(wdt, "clock-names", "watchdog", "watchdog_src")
    oscillator = "/clock-watchdog"
    peris = f"{soc}/clock-controller@10030000"
    clock_ids = defines(output / "src/include/dt-bindings/clock/samsung,exynos8855.h")
    expect(oscillator, "clock-frequency", hardware["WDT_SOURCE_HZ"])
    expect(wdt, "clocks", int(get(peris, "phandle", "x"), 16),
           clock_ids["CLK_GOUT_PERIS_WDT0_PERIS_PCLK"], int(get(oscillator, "phandle", "x"), 16))
    status = "okay" if trial["TRIAL_WATCHDOG"] else "disabled"
    clock_nodes = (peris, f"{soc}/clock-controller@13900000", f"{soc}/syscon@10020000")
    for node in (wdt, *clock_nodes):
        get(node, "compatible", "s")
        found = subprocess.check_output(["fdtget", "-d", "okay", str(dtb), node, "status"],
                                        text=True).strip()
        if found != status:
            raise SystemExit(f"{node}: expected status {status}")
    if "s3c2410_wdt.tmr_atboot=1" not in get("/chosen", "bootargs", "s").split():
        raise SystemExit("Missing watchdog boot handoff")
    print(f"BOOT_A: {len(boot)} bytes, Image span {span:#x}, watchdog {status}, "
          f"return at tick {trial['TRIAL_RETURN_S']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boot", type=Path, help="check the packaged boot image and its DTB")
    parser.add_argument("--template", type=Path)
    args = parser.parse_args()
    if args.boot is None:
        check_embedded()
    else:
        if args.template is None:
            parser.error("--boot requires --template")
        check_boot(args.boot, args.template)
