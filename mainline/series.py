"""Download the Exynos8855 threads and apply only the pinned diffs.

Usage: python3 -I mainline/series.py BUILD_DIRECTORY
"""
import gzip
import hashlib
import mailbox
import re
import subprocess
import sys
from contextlib import closing
from pathlib import Path

ARCHIVE = "https://lore-kernel.gnuweeb.org/linux-samsung-soc"
# Thread replies and mail headers change. Pin the ordered patches themselves.
SERIES = (
    # Only the SYSREG binding (01/14) from v3. It was split out before v5.
    ("sysreg", 3, 1, "ca6f56bb50e460e341da86acd67094d0b31a6b59d1e9952ee8664aa076ee6053",
     ["20261113110612.3265841-2-raghav.s@samsung.com"]),
    ("clocks", 5, 14, "f2c49869a4b09de1ade4512bb33a9216db109e43e695feb8c109b01e7f8a61f8",
     ["20261210065023.3056582-1-raghav.s@samsung.com"]),
    ("dwc3", 5, 2, "d3855af51289917dbd4c88b84493ad94968a1ad2e66677d2bdd3dbeb3716e9cf",
     ["20261105121401.1661711-1-selvarasu.g@samsung.com"]),
    ("watchdog", 3, 2, "1de56d0ff9d3fe6900b5cb76064b78413093ed3c273cf3646425d6f5bdd73f04",
     ["360067785.01791340382096.JavaMail.epsvc@epcpadp2new",
      "20261006161700.2185432-2-alim.akhtar@samsung.com"]),
)


def collect(directory, name, version, count, threads):
    patches = {}
    for index, thread in enumerate(threads):
        path = directory / f"{name}-{index}.mbox"
        data = subprocess.check_output(["curl", "-fsSL", "--retry", "2",
                                        f"{ARCHIVE}/{thread}/t.mbox.gz"])
        with path.open("xb") as stream:
            stream.write(gzip.decompress(data))
        with closing(mailbox.mbox(path, create=False)) as messages:
            for mail in messages:
                match = re.match(rf"^\[PATCH v{version} (\d+)/", mail["Subject"] or "")
                if not match or not 1 <= int(match[1]) <= count:
                    continue
                body = mail.get_payload(decode=True)
                diff = body[body.index(b"diff --git "):].split(b"\n-- \n")[0]
                patches[int(match[1])] = diff + b"\n"
    return b"".join(patches[i] for i in range(1, count + 1))


def main(directory):
    for name, version, count, digest, threads in SERIES:
        diff = collect(directory, name, version, count, threads)
        if hashlib.sha256(diff).hexdigest() != digest:
            raise SystemExit(f"{name}: patch checksum mismatch")
        subprocess.run(["git", "apply", "-"], cwd=directory / "src", input=diff, check=True)
        print(f"Applied {name} v{version} ({count})", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
