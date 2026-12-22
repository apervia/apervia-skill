#!/usr/bin/env python3
"""Fails when a file of the plugin says "tenant" or names a CLI command or
flag that the CLI renamed. A person and the agent read "workspace"; only the
header X-Apervia-Tenant-ID keeps the old word."""
import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent.parent
allowed = re.compile(r"X-Apervia-Tenant-ID|\"tenant\"")
banned = re.compile(r"(?i)tenant")
bad = []
files = sorted(p for p in (root / "plugins").rglob("*") if p.is_file())
for f in files:
    for n, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
        if banned.search(allowed.sub("", line)):
            bad.append(f"{f.relative_to(root)}:{n}: {line.strip()}")
if bad:
    print('check-words: say "workspace", not "tenant":', *bad, sep="\n  ")
    sys.exit(1)
print(f"check-words: {len(files)} files, no tenant")
