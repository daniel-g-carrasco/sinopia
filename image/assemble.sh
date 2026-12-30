#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Assemble the target tree inside the arm64 build container. Run via build.sh.
set -eu
export LC_ALL=C ZYPP_CURL2=1 ZYPP_PCK_PRELOAD=1 ZYPP_SINGLE_RPMTRANS=1

root=/out/root
mkdir "$root" "$root/dev" "$root/etc" "$root/proc" "$root/run" "$root/sys" "$root/vendor"
# SUSE's RPM scriptlets need procfs for systemd-sysusers and permctl. These
# are the container's own mounts. Drop them before writing the archive.
mount --rbind /proc "$root/proc"
mount --rbind /dev "$root/dev"
# Bootstrap the target with the signed arm64 repositories from the official image.
# Let libzypp keep enforcing package signatures in the target database.
mkdir -p "$root/etc/zypp"
cp -R /etc/zypp/repos.d "$root/etc/zypp/"
# Use the container's trusted openSUSE keys for the first install.
for key in /usr/lib/rpm/gnupg/keys/*.asc; do
    rpm --root "$root" --import "$key"
done
set -f
blocked='kernel-* grub* systemd-boot* sdbootutil* shim* u-boot* uefi_mbr efibootmgr syslinux*'
# Keep these locks in the installed system so later updates cannot pull a boot stack in.
# shellcheck disable=SC2086
zypper --root "$root" addlock $blocked
zypper --root "$root" --non-interactive --gpg-auto-import-keys refresh

set --
while IFS= read -r package; do
    case $package in ''|'#'*) continue ;; esac
    set -- "$@" "$package"
done < /src/image/packages
# Fetch packages before RPM starts installing them. Limit parallel connections
# in the build configuration used while the target has no zypp.conf of its own.
printf '[main]\ndownload.max_concurrent_connections = 4\n' > /tmp/sinopia-zypp.conf
ZYPP_CONF=/tmp/sinopia-zypp.conf \
    zypper --root "$root" --non-interactive install --download-in-advance --no-recommends "$@"

# On a fresh root the passt RPM may try to load its modules before
# container-selinux has installed theirs in the post-transaction script.
policy=/usr/share/selinux/packages/targeted
if [ -f "$root$policy/pasta.pp" ] && [ ! -d "$root/etc/selinux/targeted/active/modules/200/pasta" ]; then
    chroot "$root" semodule -n -s targeted -X 200 -i \
        "$policy/passt.pp" "$policy/passt-repair.pp" "$policy/pasta.pp" "$policy/pesto.pp"
fi

DEFER_WEBKIT_BTI=1 sh /src/install.sh "$root"
sh /src/image/setup-boot.sh "$root"
if [ -d /gpu-driver ]; then
    sh /src/gpu/install.sh /gpu-driver "$root"
fi
# MicroOS turns the SSH server on. A tablet that joins other people's networks keeps it off.
install -D -m 644 /src/image/50-sinopia.preset "$root/usr/lib/systemd/system-preset/50-sinopia.preset"
systemctl --root="$root" preset sshd.service
# The policy has not been tried on Samsung's kernel: the first start on the tablet was with
# SELinux off (docs/image.md, section 6).
sed -i 's/^SELINUX=.*/SELINUX=disabled/' "$root/etc/selinux/config"
install -D -m 755 /src/image/sinopia-flatpaks "$root/usr/libexec/sinopia-flatpaks"
install -D -m 644 /src/image/flatpaks "$root/usr/share/sinopia/flatpaks"
for unit in sinopia-flatpaks.service sinopia-flatpaks.timer; do
    install -D -m 644 "/src/image/$unit" "$root/usr/lib/systemd/system/$unit"
done
# This adds the signed remote configuration only. The timer installs applications.
curl -fsSL --retry 3 https://dl.flathub.org/repo/flathub.flatpakrepo -o "$root/tmp/flathub.flatpakrepo"
chroot "$root" flatpak remote-add --system --if-not-exists flathub /tmp/flathub.flatpakrepo
rm "$root/tmp/flathub.flatpakrepo"
systemctl --root="$root" enable NetworkManager.service gdm.service sinopia-flatpaks.timer
systemctl --root="$root" set-default graphical.target
# The deployment supplies mounts and a first-boot machine identity.
truncate -s 0 "$root/etc/fstab"
truncate -s 0 "$root/etc/machine-id"
rm -f "$root/run/.containerenv" "$root/etc/hostname" "$root/var/lib/systemd/random-seed"
zypper --root "$root" --non-interactive clean --all
umount -R "$root/dev"
umount -R "$root/proc"

rpm --root "$root" -qa --qf '%{NAME}\t%{EPOCHNUM}:%{VERSION}-%{RELEASE}\t%{ARCH}\n' > /out/packages.unsorted
sort /out/packages.unsorted > /out/packages.tsv
rm /out/packages.unsorted
while read -r package _; do
    for pattern in $blocked; do
        # Match the same globs passed to zypper addlock.
        # shellcheck disable=SC2254
        case $package in
        $pattern)
            printf 'Unexpected kernel or bootloader RPM: %s\n' "$package" >&2
            exit 1
            ;;
        esac
    done
done < /out/packages.tsv

export ZSTD_NBTHREADS=4
tar --zstd --numeric-owner --xattrs --xattrs-include='*' --xattrs-exclude=security.selinux --acls --sparse -cf /out/rootfs.tar.zst -C "$root" .
tree_bytes=$(du -sb "$root")
archive_bytes=$(stat -c '%s' /out/rootfs.tar.zst)
printf 'Root apparent bytes: %s\nArchive bytes: %s\n' "${tree_bytes%%[!0-9]*}" "$archive_bytes" > /out/sizes.txt
