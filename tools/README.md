# s10fe_img.py

Builds the two images that start our own `init` on the Galaxy Tab S10 FE 5G instead of Android's, and packs them for
Odin. It works on files only: it never talks to a device.

Requirements: Python 3 (standard library only) and the `lz4` command. The stock images come from the Samsung firmware
package; they cannot be redistributed and are not part of this repository.

## Commands

| Command | What it does |
|---|---|
| `info <image>` | Shows type, size, SHA-256 and header fields of an image |
| `ramdisk --spec <file> -o <output> [--compress lz4\|none]` | Builds a ramdisk from a description |
| `init-boot --template <stock init_boot> (--spec <file> \| --ramdisk <file>) -o <output>` | Builds an `init_boot` image |
| `boot --template <stock boot> --kernel <Image> -o <output>` | Builds a `boot` image |
| `vbmeta-disable <stock vbmeta> -o <output>` | Copies a `vbmeta` image with verification disabled |
| `tar -o <output.tar> <image>... [--allow <name>]` | Packs images into an archive for Odin |

`python3 tools/s10fe_img.py <command> --help` lists the options. For every command that writes:

- an existing file is never overwritten, and there is no option to force it;
- the result is read back and checked before it gets its final name, then its size and SHA-256 are printed;
- the same inputs give the same bytes (for LZ4, with the same `lz4` version);
- any error goes to standard error, with a non-zero exit status.

`init-boot` takes the header from the stock image, puts the ramdisk behind it and fills the rest of the partition with
zeros, which also erases the old signatures. The template must be the complete stock image. `--ramdisk` accepts only the
legacy LZ4 format (`lz4 -l`), the one used by the stock image; the usual `.lz4` frame format is refused.

`boot` does the same with a kernel: the header of the stock image, then the kernel (an uncompressed arm64 `Image`, as
in the stock image) and zeros up to the partition size.

`tar` accepts only the images built here. `--allow` adds a name, but bootloader, modem, partition table and similar
names are always refused; `tar --help` prints the exact lists. Names are matched against the file name, so keep the
images called `init_boot.img` and `vbmeta.img` and use directories to tell versions apart.

## Ramdisk description

A text file with the syntax of the Linux kernel's `usr/gen_init_cpio.c`, one entry per line:

```
# comment
dir   <name> <mode> <uid> <gid>
file  <name> <source> <mode> <uid> <gid>
nod   <name> <mode> <uid> <gid> <b|c> <major> <minor>
slink <name> <target> <mode> <uid> <gid>
```

Modes are octal, the other numbers decimal. Fields are separated by blanks, so names cannot contain them. Names are
relative (`dev/null`, not `/dev/null`) and a directory comes before its contents. A relative `<source>` starts from the
directory of the description. `pipe`, `sock`, hard links and variables are not supported.

The tool does not require an `init` entry, but the kernel does: without an executable `init` the ramdisk cannot boot.
See [`tests/data/ramdisk.spec`](../tests/data/ramdisk.spec) for an example; its `init` is a placeholder for the tests,
not something to boot.

## Complete example

From the root of the repository, with the stock images in `$S10FE_FIRMWARE_DIR`:

```sh
mkdir -p out/probe
python3 tools/s10fe_img.py info "$S10FE_FIRMWARE_DIR/init_boot.img"
python3 tools/s10fe_img.py init-boot --template "$S10FE_FIRMWARE_DIR/init_boot.img" \
    --spec tests/data/ramdisk.spec -o out/probe/init_boot.img
python3 tools/s10fe_img.py vbmeta-disable "$S10FE_FIRMWARE_DIR/vbmeta.img" -o out/probe/vbmeta.img
python3 tools/s10fe_img.py info out/probe/init_boot.img
python3 tools/s10fe_img.py info out/probe/vbmeta.img
python3 tools/s10fe_img.py tar -o out/probe.tar out/probe/init_boot.img out/probe/vbmeta.img
```

To inspect a ramdisk on its own:

```sh
python3 tools/s10fe_img.py ramdisk --spec tests/data/ramdisk.spec -o out/ramdisk.lz4
lz4 -dc out/ramdisk.lz4 | cpio -itv
```

## Going back to stock

Write the two unmodified stock images back, always together: the stock `vbmeta` turns verification on again and does not
match a modified `init_boot`. This is the way back right after a first flash that does not boot. Once Android has
run with the modified images, do not write the two stock ones back on their own: the tablet may no longer boot, and
the whole firmware has to be written again with a data wipe (`docs/first-flash.md`, sections 2 and 5). Prepare the
archive before writing anything else:

```sh
python3 tools/s10fe_img.py tar -o out/stock.tar \
    "$S10FE_FIRMWARE_DIR/init_boot.img" "$S10FE_FIRMWARE_DIR/vbmeta.img"
```

## Tests

```sh
S10FE_FIRMWARE_DIR=<directory> python3 -B -m unittest discover -s tests -v
```

Without the variable the tests that need the stock images are skipped.
