# SPDX-License-Identifier: GPL-3.0-or-later
# shellcheck shell=sh
# shellcheck disable=SC2154,SC2034 # Sourced by android-root.sh.
tee_limit=55
tee_reservation=/run/sinopia-tee-attempt
tee_nodes() {
    nodes='tzdev tziwsock'
    case ${1:-$tee_level} in
        all|tee-driver|tee-vault) nodes="$nodes tziwshmem" ;;
    esac
    echo "$nodes"
}

driver_path=driver/00000000-0000-0000-0000-564c544b4456
vault_path=00000000-0000-0000-0000-564c544b5052

tee_approval() {
    [ "${SINOPIA_TEE_APPROVED:-}" = "$tee_level" ] && return 0
    case $tee_level in
        boot-audit|identity-audit|vault-dry-run|integrity-audit) fail 'select only this audit with a matching SINOPIA_TEE_APPROVED' ;;
        *) fail 'this step requires separate written owner approval and a matching SINOPIA_TEE_APPROVED' ;;
    esac
}

tee_authorize() {
    case $tee_level in
        tee-base|tee) ;;
        tee-driver|tee-vault) tee_approval ;;
        *) fail 'unknown TEE level' ;;
    esac
}

tee_vault_hash() {
    printf '%s  %s\n' 90508a05c485f740e2ea44951d0321372fc7462a6ad3ce8c35c61e1679148573 "$vendor/bin/vaultkeeperd"
}

tee_stock() {
    {
        printf '%s  %s\n' 46a079b820117dc69fba3667eb89775a4d0ae6fe046155e25352ceacd7519b67 "$vendor/bin/tzdaemon" \
            45ebb9c9c6f4c2779311d311d9895f6249aec87e17d266fa8e74486c69b7e1f8 "$vendor/bin/tzts_daemon"
        if [ "$tee_level" = tee-vault ]; then tee_vault_hash; fi
    } | sha256sum --strict -c --status -
}

tee_inputs() {
    # Verify exactly the files projected into the private vendor tree.
    case $tee_level in
        tee-driver|tee-vault)
            printf '%s  %s\n' b145dd6e249582bc3e9f1751f9b894206b4f6f370797328420f0af6a2afe9271 "$vendor/tee/$driver_path" |
                sha256sum -c --status - || fail 'unexpected AYH3 VK driver'
            stat -c %s "$vendor/tee/$driver_path" > "$config/driver-size"
            : > "$config/empty-tee/$driver_path"
            ;;
    esac
    if [ "$tee_level" = tee-vault ]; then
        {
            printf '%s  %s\n' 525b4fec7b86da3988761058cbff55f0751206aa38da7200fb647b1080fc31c2 "$vendor/tee/$vault_path"
            tee_vault_hash
        } | sha256sum -c --status - || fail 'unexpected AYH3 VaultKeeper components'
        : > "$config/empty-tee/$vault_path"
    fi
}

copy_tee_tree() {
    mkdir -m 0700 "$2"
    [ ! -L "$1" ] || fail 'TEE storage is a link'
    if [ -e "$1" ]; then
        [ -d "$1" ] || fail 'invalid TEE storage'
        unsafe=$(find "$1" -xdev ! -type d ! -type f -printf x -quit)
        [ -z "$unsafe" ] || fail 'unexpected link or special file in TEE storage'
        cp -a -- "$1/." "$2/"
        echo 'TEE storage copied'
    else
        echo 'TEE storage absent, starting with empty RAM directory'
    fi
}

tee_stop() {
    # The foreground stage holds the lock through observer shutdown.
    efs_readonly
    [ -f "$work/tee/finished" ] || fail 'TEE completion missing, check diagnostics'
    result=$(cat "$work/tee/finished")
    printf 'TEE supervisor exited with %s, EFS read-only\n' "$result"
    [ "$result" = 0 ]
}

tee_guest() {
    set -- --ro-bind "$repo/modem/android-radio-guest.sh" /trial/radio-guest.sh \
        --ro-bind "$repo/modem/android-tee-guest.sh" /trial/tee-guest.sh \
        --ro-bind "$config/exec" /trial/tee-exec \
        --ro-bind "$config/control" /trial/control \
        --setenv TEE_LEVEL "$tee_level" --setenv SYSTEM_ID "$system_id" \
        --dir /mnt/vendor --dir /mnt/vendor/efs --bind "$config/media/tee" /mnt/vendor/efs/tee \
        --ro-bind "$config/empty-tee" /vendor/tee \
        --tmpfs /vendor/bin --ro-bind "$vendor/bin/tzdaemon" /vendor/bin/tzdaemon
    if [ "$tee_level" != tee-base ]; then
        set -- "$@" --ro-bind "$vendor/bin/tzts_daemon" /vendor/bin/tzts_daemon
    fi
    case $tee_level in
        tee-driver|tee-vault)
            set -- "$@" --ro-bind "$vendor/tee/$driver_path" "/vendor/tee/$driver_path"
            ;;
    esac
    if [ "$tee_level" = tee-vault ]; then
        set -- "$@" --ro-bind "$vendor/tee/$vault_path" "/vendor/tee/$vault_path" \
            --ro-bind "$vendor/bin/vaultkeeperd" /vendor/bin/vaultkeeperd
    fi
    set -- "$@" --remount-ro /vendor/bin
    if [ -e /proc/iccc_ready ]; then
        set -- "$@" --ro-bind "$work/empty" /proc/iccc_ready
    fi
    for node in $(tee_nodes); do
        set -- "$@" --dev-bind "$work/tee-dev/$node" "/dev/$node"
    done
    init_check tee "$@"
}

# shellcheck disable=SC2329 # Subshell EXIT trap.
tee_finish() {
    code=$1
    trap - EXIT
    : > "$config/events-end"
    if ! wait "$events_pid"; then
        echo 'TEE kernel observer failed or saw a protected write'
        code=1
    fi
    if [ ! -s "$config/strace" ] || [ -e "$config/trace-limit" ]; then
        echo 'TEE trace missing or truncated'
        code=1
    fi
    if [ "$code" = 0 ] && ! report_stage_logs --tee-result "$config"; then
        echo 'TEE readiness or clean shutdown not confirmed'
        code=1
    fi
    (efs_readonly) || code=1
    echo "$code" > "$config/finished"
    report_stage_logs --tee "$config"
    exit "$code"
}

tee_observed() (
    trap - EXIT
    timeout -k 1 "$((tee_limit + 12))" python3 -I "$repo/modem/android-radio-report.py" \
        --observe-tee "$config" &
    events_pid=$!
    trap 'tee_finish $?' EXIT
    trap 'exit 1' INT TERM HUP
    wait_events || fail 'TEE requires readable SRPMB memlog and kernel events'
    [ ! -e "$config/control/stop" ] || fail 'TEE cancelled before launch'
    tee_guest
)

tee_stage() {
    tee_authorize
    mounted "$work" && [ -f "$work/init-ok" ] || fail 'run prepare and init first'
    [ ! -e "$work/binder" ] && [ ! -e "$work/services" ] && [ ! -e "$work/radio" ] ||
        fail 'TEE requires a fresh trial without Binder or radio'
    swap_off || fail 'TEE requires swap off'
    # This reservation outlives clean in /run. Never chain two levels.
    mkdir "$tee_reservation" || fail 'one TEE attempt per boot, cold boot required'
    config=$work/tee
    mkdir "$config"
    step=tee-setup
    mkdir "$config/media"
    install -d -m 0711 "$config/control"
    echo "$tee_level" > "$config/level"
    init_shim=$config/init.so
    install -m 0444 "$repo/modem/android-tee-init.so" "$init_shim"
    install -m 0500 "$repo/modem/android-tee-exec" "$config/exec"
    "$config/exec" ids > "$config/ids"
    read -r system_id readproc < "$config/ids"
    install -d -m 0755 "$config/empty-tee" "$config/empty-tee/driver"
    tee_inputs
    install -d -m 0711 "$config/data" "$config/data/vendor"
    mount -t tmpfs -o size=32M,mode=0700,noswap,nosuid,nodev,noexec tmpfs "$config/media"
    step=tee-efs
    copy_efs tee "$config/media" > "$config/copy" 2>&1
    chown -R "$system_id:$system_id" "$config/media/tee"
    chmod 0700 "$config/media/tee"
    install -d -m 0700 -o "$system_id" -g "$system_id" "$config/data/vendor/tee"
    step=tee-devices
    trial_nodes "$work/tee-dev" "$system_id:$system_id" "$(tee_nodes)"
    step=$tee_level
    tee_observed
}

# Keep boot values out of argv, the shell and logs. Only the identity
# comparison delivers the two validated inputs into a private pipe.
# Reject ambiguous sources instead of guessing Android property precedence.
tee_boot_audit() {
    set -- /proc/cmdline
    if [ -e /proc/bootconfig ]; then set -- "$@" /proc/bootconfig; fi
    # shellcheck disable=SC2016 # awk reads kernel fields directly.
    program='
        BEGIN {
            # AYH3 sboot get_kg_state_index and BL X526BXXS4AYH3.
            split("Prenormal Checking Active Locked Completed Error Broken All_zero", kg)
            revision = 4
            required = "em.did em.status"
            n = split(required " flash.locked verifiedbootstate vbmeta.device_state warranty_bit" \
                " hdm_status kg kg.ap kg.bit rp svb.ver ucs_mode hmac_mismatch wb.hs wb.snapQB" \
                " slot_suffix debug_level cp_debug_level force_upload carrierid activatedid", keys)
            for (i=1; i<=n; i++) wanted["androidboot." keys[i]] = keys[i]
            split(required, fields)
            for (i in fields) needed[fields[i]] = 1
        }
        # The AYH3 software mask selects CPM (0x100). Only classify
        # simple masks. A pair joined by a comma needs separate review.
        function hdm(v,    parts, n, j, flags, mask, bit) {
            if (v == "NONE") return "no-entry"
            n = split(v, parts, /[|]/)
            for (j=1; j<=n; j++) {
                if (split(parts[j], flags, /&/) != 2 || !length(flags[1])) return "review"
                mask = flags[2]
                if (mask !~ /^[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]$/) return "review"
                if (substr(mask,1,1) ~ /[13579bBdDfF]/) bit = 1
            }
            return bit ? "cpm-bit-set" : "cpm-bit-clear"
        }
        function category(k, v,    i) {
            if (k == "kg") {
                if (v !~ /^0x[0-7]$/) return "unknown"
                i = substr(v,3) + 0
                return i "-" kg[i+1]
            }
            # SVB has its own version string. Only the decimal RP form
            # carries B. Do not compare ARP or malformed/overflowing fields.
            if (k == "svb.ver") return "not-comparable"
            if (k == "rp") {
                if (v !~ /^(0|[1-9][0-9]*)$/ || length(v)>10 || v+0>2147483647)
                    return "not-comparable"
                return v+0 == revision ? "equal" : (v+0 < revision ? "lower" : "higher")
            }
            if (k == "hdm_status") return hdm(v)
            if (k == "em.did")
                return v ~ /^[A-Za-z0-9._-]+$/ && (length(v)==12 || length(v)==16) ? "length-ok" : "invalid"
            if (k == "em.status") {
                if (v !~ /^0x[0-9a-fA-F]+$/ || length(v)>91) return "invalid"
                if (v ~ /^0x0+$/) return "zero"
                return index(v,"0x1")==1 ? "prefix-match" : "other"
            }
            if (!length(v)) return "empty"
            if (k == "flash.locked" || k == "warranty_bit")
                return v ~ /^0$/ ? "zero" : (v ~ /^1$/ ? "one" : "other")
            if (k == "verifiedbootstate") return v ~ /^orange$/ ? "orange" : "other"
            if (k == "vbmeta.device_state") return v ~ /^unlocked$/ ? "unlocked" : "other"
            if (k == "slot_suffix") return v ~ /^_a$/ ? "slot-a" : "other"
            if (k ~ /^(kg[.]bit|ucs_mode|hmac_mismatch)$/) {
                if (v ~ /^(0x)?0+$/) return "zero"
                return v ~ /^([0-9]+|0x[0-9a-fA-F]+)$/ ? "nonzero" : "other"
            }
            return "present"
        }
        function record(name, value, origin, k) {
            if (!(name in wanted)) return
            k = wanted[name]
            if (++count[k] > 1) { state[k] = "duplicate"; return }
            source[k] = origin
            if (value ~ /^"[^"]*"$/) value = substr(value, 2, length(value)-2)
            if (probe && needed[k]) input[k] = value
            state[k] = category(k, value)
        }
        probe && FILENAME == version && /^ro\.build\.version\.incremental=/ {
            build = substr($0, index($0, "=")+1)
            builds++
            next
        }
        probe && FILENAME == vendor && /^ro\.vendor\.build\.version\.incremental=/ {
            release = substr($0, index($0, "=")+1)
            releases++
            next
        }
        probe && (FILENAME == version || FILENAME == vendor) { next }
        FILENAME == ARGV[1] {
            if (FNR != 1) bad = 1
            rest = $0
            while (length(rest)) {
                sub(/^[ \t]+/, "", rest)
                if (!length(rest)) break
                if (!match(rest, /^([^ \t"]|"[^"]*")+/)) { bad = 1; break }
                token = substr(rest, 1, RLENGTH)
                rest = substr(rest, RLENGTH+1)
                if (token == "--") break
                eq = index(token, "=")
                if (eq) record(substr(token,1,eq-1), substr(token,eq+1), "cmdline")
            }
            next
        }
        {
            eq = index($0, "=")
            if (eq) {
                name = substr($0,1,eq-1)
                value = substr($0,eq+1)
                gsub(/^[ \t]+|[ \t]+$/, "", name)
                gsub(/^[ \t]+|[ \t]+$/, "", value)
                record(name, value, "bootconfig")
            }
        }
        END {
            for (i=1; i<=n; i++) {
                k = keys[i]
                label = count[k] ? state[k] : "missing"
                if (!probe) print k, (count[k]==1 ? source[k] : "-"), label
                if (needed[k] && (count[k]!=1 || label=="invalid")) bad = 1
            }
            # Missing state indicators are normal on AYH3. Still reject
            # explicit contradictions of the previously observed boot.
            if ((count["flash.locked"] && state["flash.locked"]!="zero") ||
                (count["verifiedbootstate"] && state["verifiedbootstate"]!="orange") ||
                (count["vbmeta.device_state"] && state["vbmeta.device_state"]!="unlocked")) bad = 1
            if (bad) exit 1
            if (probe) {
                if (builds!=1 || releases!=1 || build !~ /^[A-Za-z0-9._-]+$/ ||
                    release !~ /^[A-Za-z0-9._-]+$/ || length(build)>91 || length(release)>91) exit 1
                print build
                print release
                print input["em.did"]
                print input["em.status"]
            }
        }
    '
    case $mode in
        boot-audit)
            LC_ALL=C timeout 5 awk "$program" "$@" 2>/dev/null ||
                fail 'boot inputs incomplete, unexpected or ambiguous'
            echo 'boot-audit complete, review required'
            ;;
        identity-audit|vault-dry-run) tee_identity_inputs "$@" ;;
        *) fail 'unexpected inventory mode' ;;
    esac
}

tee_identity_inputs() {
    runtime=$repo/runtime
    version=$runtime/version
    vendor_prop=/vendor/build.prop
    [ -f "$vendor_prop" ] && [ ! -L "$vendor_prop" ] || fail 'vendor version unavailable'
    # A trailing marker requires the producer to have exited successfully.
    {
        LC_ALL=C timeout -k 1 5 awk -v probe=1 -v version="$version" -v vendor="$vendor_prop" \
            "$program" "$@" "$version" "$vendor_prop" 2>/dev/null && printf +
    } | tee_identity_guest >/dev/null 2>&1 || {
        case $? in
            20) fail "$mode: incomplete or ambiguous input" ;;
            21) fail "$mode: build mismatch" ;;
            22) fail "$mode: private property area unavailable" ;;
            23) fail "$mode: system credentials or execution failed" ;;
            24) fail "$mode: private comparison failed" ;;
            25) fail 'vault-dry-run: first read or input checks not confirmed' ;;
            124|137) fail "$mode: timeout" ;;
            *) fail "$mode: guest failed" ;;
        esac
    }
    if [ "$mode" = vault-dry-run ]; then
        echo 'vault-dry-run: system credentials, EM and build verified in vaultkeeperd'
        echo 'first VK read requested, stopped before storage, no TEE'
    else
        echo 'identity-audit system credentials verified, boot inputs and build match'
    fi
}

tee_identity_guest() {
    runtime=$repo/runtime
    mask=/dev/null
    if [ "$mode" = integrity-audit ]; then mask=$runtime/empty; fi
    set -- --ro-bind "$mask" /proc/cmdline
    if [ -e /proc/bootconfig ]; then set -- "$@" --ro-bind "$mask" /proc/bootconfig; fi
    search=/system/lib64
    if [ "$mode" != identity-audit ]; then
        vendor=/vendor
        [ ! -L "$vendor/bin/vaultkeeperd" ] && tee_vault_hash | sha256sum --status -c - || exit 23
        search=$search:/vendor/lib64
        set -- "$@" --dir /vendor --dir /vendor/bin \
            --ro-bind "$vendor/bin/vaultkeeperd" /vendor/bin/vaultkeeperd
        if [ "$mode" = integrity-audit ]; then
            # No device nodes, private property area or source of Ready.
            (cd "$vendor/lib64" && sha256sum --strict --status -c "$runtime/vendor.sha256") || exit 23
            set -- "$@" --dir /dev --dir /vendor/lib64 --ro-bind "$runtime/libs" /system/lib64
            while read -r digest name; do
                [ -n "$digest" ] && [ ! -L "$vendor/lib64/$name" ] || exit 23
                set -- "$@" --ro-bind "$vendor/lib64/$name" "/vendor/lib64/$name"
            done < "$runtime/vendor.sha256"
        else
            set -- "$@" --ro-bind "$runtime/libs" /vendor/lib64
        fi
    fi
    if [ "$mode" != integrity-audit ]; then
        set -- "$@" --dev /dev --dir /dev/__properties__ \
            --ro-bind "$runtime/property_info" /dev/__properties__/property_info \
            --ro-bind "$runtime/libc.so" /system/lib64/libc.so \
            --ro-bind "$runtime/libdl.so" /system/lib64/libdl.so
    fi
    timeout -k 1 24 unshare --user --setgroups allow --map-users=0:0:1 --map-users=1000:1000:1 \
        --map-groups=0:0:1 --map-groups=1000:1000:1 \
        bwrap --unshare-ipc --unshare-pid --unshare-net --unshare-uts --new-session --die-with-parent \
        --clearenv --setenv LD_LIBRARY_PATH "$search" --cap-drop ALL \
        --cap-add CAP_SETUID --cap-add CAP_SETGID --proc /proc \
        --dir /system --dir /system/bin --dir /system/lib64 "$@" --remount-ro /proc \
        --ro-bind "$runtime/linker64" /system/bin/linker64 \
        --ro-bind "$runtime/identity" /system/bin/identity \
        --remount-ro / -- /system/bin/identity
}
