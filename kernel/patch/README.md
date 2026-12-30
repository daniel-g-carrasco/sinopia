# Kernel patches and configuration

The patches here and in [uprev](../uprev/) modify Samsung's SM-X526B
Android 15 kernel and drivers. The [source inventory](../../docs/kernel-study.md#2-the-sources)
identifies the three Samsung releases used to reconstruct X526BXXS4AYH3.
For the 6.6.165 changes, [the merge notes](../../docs/kernel-study.md#13-moving-up-to-android-66165-2026-12-29)
and [uprev.sh](../uprev.sh) identify both Android common revisions.

Sinopia's kernel changes are licensed under [GPL version 2 only](../../LICENSES/GPL-2.0-only.txt).
Upstream copyrights and notices remain in effect. The generated
[config-AYH3](../config-AYH3) is the text configuration from the stock
6.6.50 kernel's `/proc/config.gz`. We keep this GPL-2.0-only kernel configuration
byte for byte for build comparisons. The [fragments](../fragments/) list the
options that Sinopia changes when building a variant.

[variant.sh](../variant.sh) applies the selected patches and fragments.
