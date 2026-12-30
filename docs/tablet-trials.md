# Reproducing the tablet trials

Run the commands below from the Sinopia checkout on the laptop, with the tablet
connected by cable. In the laptop's `~/.config/s10fe-linux/`, keep the SSH
private key as `sonda_ed25519` and the cable address alone on one
newline-terminated line in `tablet-host`. The user name is root. The address and
key are shared with `tools/flash.sh`, which uses the probe address from
`sonda/usb-network.sh` if `tablet-host` is absent. Keep both files outside Git.

```sh
tools/tablet-run.sh prepare
tools/tablet-run.sh copy /path/to/local/kit
```

`prepare` enters PID 1's mount namespace, sets EFS read-only using
`blockdev`, verifies the read-only flag and requires the system to report
`running`. Repeat it and copy the delivery after a reboot. The copy checks the
archive hash after transfer and checks `SHA256SUMS` inside a delivery. It
rejects an existing target in `/run`. To pick another fresh target, pass its
name after the local source and use that path in the area-specific command.

## Running any trial kit

| Command | Result |
|---|---|
| `tools/tablet-run.sh copy /path/to/kit` | Copies the kit under a new name in `/run`. A regular package file is also supported. |
| `tools/tablet-run.sh run 90 /run/kit/check.sh stage1 'one argument'` | Starts the executable with its original arguments and the executable's directory as the working directory. Systemd starts a detached service with a separate mount namespace. The inner deadline is 90 s and the laptop waits for the atomic result file. |
| `tools/tablet-run.sh collect sinopia-job.ID` | Collects a completed job again into a fresh laptop directory. Use the ID printed by `run` if interrupted. A tablet reboot clears the job in `/run`. |
| `tools/tablet-run.sh kernel '5 minutes ago'` | Prints the filtered kernel journal for the current boot from that time onward. The collector uses the tablet's launch timestamp for each job. |
| `tools/tablet-run.sh reboot` | Requests an ordinary reboot. |
| `tools/tablet-run.sh download` | Requests download mode through the same command selection used by the flasher. |

Use `run --filtered-journal` when the kit provides its own filtered journal
events. The job retains this choice if you call `collect` later.

The kit can write optional text reports to `TABLET_REPORT_DIR`. The collector
takes regular files directly under that directory, smaller than 16 MiB, with
simple names and suffixes `.txt`, `.log`, `.json`, `.jsonl`, `.tsv`,
`.csv` or `.md`. It also collects the job's standard output, standard error,
exit code and kernel messages. The laptop saves the filtered material in a new
directory under `~/scratch/work/s10fe-tablet/`. Exit status 124 reports a trial
deadline. Mount changes made by the transient system service stay inside its
mount namespace. The trial runs as root, so launch only scripts you intend to
trust. Partition writes are handled by `tools/flash.sh`. [systemd-run manual](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html) · [Mount namespace settings](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#PrivateMounts=)

## Trial areas

| Area | Trial table |
|---|---|
| Android, radio and secure world | [Android trials](android-trials.md#r21--tablet) |
| Cameras | [Camera trials](camera-trials.md#diagnostic-test-matrix) |
| Video and browsers | <a id="named-video-trials"></a>[Video trials](video-trials.md#named-video-trials) |
| Brightness and unlock | <a id="desktop-feel-trials"></a>[Desktop trials](desktop-feel.md#desktop-feel-trials), <a id="adaptive-brightness-preview"></a>[adaptive brightness](desktop-feel.md#adaptive-brightness-preview) and <a id="unlock-comparisons"></a>[unlock comparisons](desktop-feel.md#unlock-comparisons) |
