#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Filter tablet text before recording or showing it on the workstation."""
import argparse
import ipaddress
import json
import os
import re
import sys
import time

CONTROL = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]|[\x00-\x1f\x7f]")
KEYS = (
    r"ssid|bssid|serial(?:[ _-]*(?:number|no))?|imei|imsi|bluetooth|hostname|authorization|cookie|token|password|"
    r"machine[-_]?id|device[-_]?id|user(?:name)?"
)
PRIVATE = re.compile(
    r"(?i)\b(?:" + KEYS + r")\b(?:\s*[:=]\s*|\s+).*"
    r"|(?:https?|file|blob|data):[^\s]+|[\w.+-]+@[\w.-]+"
    r"|/(?:home|var/home|run/user|root)/[^\s]+"
    r"|\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b|\b(?:\d{1,3}\.){3}\d{1,3}\b"
    r"|\b[0-9a-f]{8}-[0-9a-f-]{27,}\b|\b[0-9a-f]{12,}\b|\b0x[0-9a-f]{6,}\b"
    r"|(?<!\d)\d{10,}(?!\d)"
    r"|\b(?:pid|uid|gid)[ =:]+\d+|\[\d+\]"
)
JSON_PRIVATE = re.compile(r'(?i)("(?:(?:' + KEYS + r'))"\s*:\s*)"(?:[^"\\]|\\.)*"')
STRUCTURED_KEYS = re.compile(KEYS, re.I)

IPV6 = re.compile(r"(?<![\w:])[0-9A-Fa-f:]*:[0-9A-Fa-f:.]+(?:%[\w.-]+)?")
SENSITIVE_NAME = re.compile(r"\d{10,}|(?i:serial|imei|imsi)")


def mask_address(match):
    value = match[0]
    try:
        # Keep punctuation such as the final sentence period.
        ipaddress.IPv6Address(value.rstrip("."))
    except ValueError:
        return value
    return "<hidden>"


def redact(line, identities):
    text = CONTROL.sub("", line)
    for value in identities:
        if value:
            text = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", "<hidden>", text)
    text = JSON_PRIVATE.sub(r'\1"<hidden>"', text)
    text = IPV6.sub(mask_address, text)
    return PRIVATE.sub("<hidden>", text)


def redact_object(value, identities):
    if isinstance(value, dict):
        return {redact(key, identities): "<hidden>" if STRUCTURED_KEYS.fullmatch(key)
                else redact_object(element, identities) for key, element in value.items()}
    if isinstance(value, list):
        return [redact_object(element, identities) for element in value]
    if isinstance(value, str):
        return redact(value, identities)
    if type(value) in (int, float) and redact(str(value), ()) != str(value):
        return "<hidden>"
    return value


def structured(text, identities):
    try:
        value = json.loads(text)
    except ValueError:
        return "\n".join(redact(line, identities) for line in text.splitlines())
    return json.dumps(redact_object(value, identities), ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stamp", action="store_true")
    parser.add_argument("--format", choices=("text", "json", "jsonl"), default="text")
    parser.add_argument("--check-name")
    parser.add_argument("identities", nargs="*")
    args = parser.parse_args()
    if args.check_name is not None:
        return int(SENSITIVE_NAME.search(args.check_name) is not None or
                   redact(args.check_name, ()) != args.check_name)
    identities = [*args.identities, os.uname().nodename, os.getenv("USER")]
    if args.format == "json":
        print(structured(sys.stdin.buffer.read().decode(errors="replace"), identities))
        return 0
    transform = structured if args.format == "jsonl" else redact
    for line in sys.stdin.buffer:
        prefix = f"{time.time():.6f} " if args.stamp else ""
        print(prefix + transform(line.decode(errors="replace").rstrip("\r\n"), identities), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
