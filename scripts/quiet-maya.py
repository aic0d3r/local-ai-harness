#!/usr/bin/env python3
"""stdin -> stdout: Maya's setup output without the parts the harness already shows (banner, curl commands, manual-download
hints). Splits on \\n and \\r so download/build progress still updates in place; the full text goes to the log via tee."""
import os, sys

DROP = ("Project Maya v", "curl -L", "mkdir -p", "The exact commands", "You can also run them yourself", "again.",
        "Files you downloaded with another program", "by size and sha256", "Source: https://")


def keep(seg):
    t = seg.strip()
    return bool(t) and not t.startswith(DROP)


buf = b""
while chunk := os.read(0, 4096):
    buf += chunk
    while (i := min((buf.find(c) for c in (b"\n", b"\r") if c in buf), default=-1)) >= 0:
        seg, buf = buf[:i + 1], buf[i + 1:]
        if keep(seg.decode(errors="replace")):
            sys.stdout.write(seg.decode(errors="replace")); sys.stdout.flush()
if buf and keep(buf.decode(errors="replace")):
    sys.stdout.write(buf.decode(errors="replace"))
