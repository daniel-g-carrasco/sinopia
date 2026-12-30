# Shared by build.sh and rootfs.sh: source it with ". ./fetch.sh".

# fetch <url> <sha256> <file>: downloads once, checks the sum every time
fetch() {
    [ -f "$3" ] || curl -sS -f -L -o "$3" "$1"
    echo "$2  $3" | sha256sum -c --quiet -
}
