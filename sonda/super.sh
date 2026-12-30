#!/system/bin/sh
# Android's logical partitions for the probe. The "super" partition holds
# system, vendor, vendor_dlkm and the others; its metadata (liblp format,
# AOSP system/core/fs_mgr/liblp/include/liblp/metadata_format.h) says where
# each one lies. Everything here is read only.
#
#   super.sh list [device]   the device-mapper table of every partition
#   super.sh mount           maps and mounts the partitions of $MOUNTS where
#                            Android has them (erofs, read only)
#   super.sh modules         loads the kernel modules of system_dlkm and
#                            vendor_dlkm the way Android does, with ours
#                            from $REPLACEMENTS in place of the stock ones
#   super.sh wifi            turns the Wi-Fi interface on and lists the
#                            networks in range

SUPER=/dev/by-name/super
SLOT=0                          # metadata slot: 0 holds the _a partitions
WORK=/sonda/super
MOUNTS="vendor_a:/vendor vendor_dlkm_a:/vendor_dlkm system_dlkm_a:/system_dlkm"
# The modules.dep files name the modules by these paths; in Android both are
# symbolic links. /vendor/lib/modules comes with the vendor partition.
SYSTEM_MODULES_LINK=/system/lib/modules
MODULE_DIRS="/system_dlkm/lib/modules /vendor_dlkm/lib/modules"
REPLACEMENTS=/sonda/modules     # our builds of stock modules (see build.sh)
WIFI_INTERFACE=wlan0
WIFI_START_S=6                  # the driver loads its firmware when the interface comes up
WIFI_ADDRESS=/sys/wifi/mac_addr
EFS=/dev/by-name/efs
EFS_MNT=/mnt/sonda-efs
EFS_WIFI_ADDRESS=wifi/.mac.info

LP_RESERVED=4096
LP_GEOMETRY_SIZE=4096
LP_GEOMETRY_MAGIC=1634485351    # 0x616c4467
LP_HEADER_MAGIC=1095520304      # 0x414c5030
LP_NAME_SIZE=36
LP_LINEAR=0
LP_ZERO=1

numbers() {
    # numbers <file> <offset> <count> <size>: unsigned little-endian integers
    od -An -tu"$4" -j "$2" -N $(($3 * $4)) "$1"
}

# shellcheck disable=SC2046 # od returns rows of whitespace-separated integers.
tables() (
    set -f
    # Writes $WORK/<name>.table for every partition that has extents and
    # prints the names. The optional second argument selects one partition.
    device=$1
    wanted=${2:-}
    metadata=$WORK/metadata.bin
    mkdir -p "$WORK"
    set -- $(numbers "$device" $LP_RESERVED 1 4)
    [ "$1" = $LP_GEOMETRY_MAGIC ] || { echo "super: no geometry in $device" >&2; return 1; }
    set -- $(numbers "$device" $((LP_RESERVED + 40)) 2 4)
    size=$1
    start=$((LP_RESERVED + 2 * LP_GEOMETRY_SIZE + size * SLOT))
    [ $SLOT -lt "$2" ] && [ $((start % 4096)) = 0 ] && [ $((size % 4096)) = 0 ] ||
        { echo "super: unexpected geometry: size $size, slots $2" >&2; return 1; }
    dd if="$device" of="$metadata" bs=4096 skip=$((start / 4096)) count=$((size / 4096)) 2> /dev/null

    set -- $(numbers "$metadata" 0 3 4)
    [ "$1" = $LP_HEADER_MAGIC ] || { echo "super: no metadata in slot $SLOT" >&2; return 1; }
    header=$3
    set -- $(numbers "$metadata" 80 6 4)
    partitions=$((header + $1)) partition_count=$2 partition_size=$3
    extents=$((header + $4)) extent_size=$6

    i=0
    while [ "$i" -lt "$partition_count" ]; do
        at=$((partitions + i * partition_size))
        i=$((i + 1))
        name=$(dd if="$metadata" bs=1 skip=$at count=$LP_NAME_SIZE 2> /dev/null | tr -d '\000')
        [ -z "$wanted" ] || [ "$name" = "$wanted" ] || continue
        case $name in ''|*[!A-Za-z0-9_-]*) return 1 ;; esac
        set -- $(numbers "$metadata" $((at + LP_NAME_SIZE)) 4 4)
        first=$2 count=$3
        [ "$count" -gt 0 ] || continue
        : > "$WORK/$name.table"
        sector=0
        j=0
        while [ "$j" -lt "$count" ]; do
            at=$((extents + (first + j) * extent_size))
            j=$((j + 1))
            sectors=$(numbers "$metadata" $at 1 8)
            kind=$(numbers "$metadata" $((at + 8)) 1 4)
            physical=$(numbers "$metadata" $((at + 12)) 1 8)
            source=$(numbers "$metadata" $((at + 20)) 1 4)
            sectors=$((sectors)) kind=$((kind)) physical=$((physical)) source=$((source))
            if [ $kind = $LP_LINEAR ] && [ $source = 0 ]; then
                echo "$sector $sectors linear $device $physical"
            elif [ $kind = $LP_ZERO ]; then
                echo "$sector $sectors zero"
            else
                echo "super: $name: extent kind $kind on device $source not handled" >&2
                return 1
            fi >> "$WORK/$name.table"
            sector=$((sector + sectors))
        done
        echo "$name"
    done
)

list() {
    for name in $(tables "${1:-$SUPER}"); do
        echo "$name:"
        cat "$WORK/$name.table"
    done
}

mount_all() {
    tables $SUPER > /dev/null || return
    for entry in $MOUNTS; do
        name=${entry%%:*}
        point=${entry##*:}
        if [ ! -e "/dev/mapper/$name" ]; then
            dmsetup create "$name" --readonly "$WORK/$name.table"
            echo "super: dmsetup create $name rc=$?"
        fi
        grep -q " $point " /proc/mounts && continue
        mount -t erofs -o ro "/dev/mapper/$name" "$point"
        echo "super: mount $name on $point rc=$?"
    done
    if [ ! -e $SYSTEM_MODULES_LINK ]; then
        mkdir -p ${SYSTEM_MODULES_LINK%/*}
        ln -s /system_dlkm/lib/modules $SYSTEM_MODULES_LINK
    fi
}

replace_modules() {
    # replace_modules <directory>: puts each module of $REPLACEMENTS over the
    # stock one of the same name, so that modprobe loads ours, with the stock
    # dependencies and at the stock moment. Nothing is written: it is a
    # mount, and the partitions stay read only.
    for file in "$REPLACEMENTS"/*.ko; do
        stock=$1/${file##*/}
        [ -e "$file" ] && [ -e "$stock" ] || continue
        grep -q " $stock " /proc/mounts && continue
        mount -o bind "$file" "$stock"
        echo "super: ${file##*/} replaced in $1 rc=$?"
    done
}

load_modules() {
    # Same order and options as Android's /vendor/bin/init.insmod.sh.
    for dir in $MODULE_DIRS; do
        replace_modules "$dir"
        modprobe -s -b -d "$dir" --all="$dir/modules.load"
        echo "super: modprobe $dir rc=$?, $(loaded_modules) modules loaded"
    done
    make_nodes
}

wifi_address() {
    # The tablet's own Wi-Fi address is a file of Android's EFS partition,
    # which Android hands to the driver; without it the driver uses a made
    # up one, the same on every tablet. The partition also holds what makes
    # the modem this modem: locked read only before it is mounted, and
    # mounted without replaying its journal. The address is never logged.
    blockdev --setro $EFS
    mkdir -p $EFS_MNT
    mount -t ext4 -o ro,noload $EFS $EFS_MNT || return
    address=
    [ -r $EFS_MNT/$EFS_WIFI_ADDRESS ] && read -r address < $EFS_MNT/$EFS_WIFI_ADDRESS
    umount $EFS_MNT
    [ -n "$address" ] || { echo "super: no Wi-Fi address in EFS"; return 1; }
    # For the firmware, and for the interface, which already exists.
    echo "$address" > $WIFI_ADDRESS
    ifconfig $WIFI_INTERFACE hw ether "$address"
    echo "super: Wi-Fi address set rc=$?"
}

wifi() {
    # The driver is among the modules of vendor_dlkm.
    wifi_address
    ifconfig $WIFI_INTERFACE up
    echo "super: $WIFI_INTERFACE up rc=$?"
    sleep $WIFI_START_S
    iw dev $WIFI_INTERFACE scan | grep -E '^BSS|SSID:|signal:|freq:'
}

# The running system can use the same read-only parser without the probe PATH,
# common.sh or the boot actions. The caller supplies its own scratch directory.
if [ "${S10FE_SUPER_LIBRARY:-0}" = 1 ]; then
    return 0
fi
export PATH=/sonda/bin:/system/bin
# shellcheck source=sonda/common.sh
. /sonda/common.sh

case ${1:-} in
    list) list "${2:-}" ;;
    mount) mount_all ;;
    modules) load_modules ;;
    wifi) wifi ;;
    *) echo "usage: $0 list [device] | mount | modules | wifi"; exit 2 ;;
esac
