#!/usr/bin/env python3
"""hf-progress.py DIR TOTAL: one progress line on stderr for an `hf download --quiet --local-dir DIR`, redrawn every 2 s
until SIGTERM. hf's own output is two bars, a total marked "incomplete" and a per-file bar at 0 until a whole shard lands.
TOTAL is hf's --dry-run figure ("36.2G": what is still to fetch, partial files counted whole). Done = what DIR grew by
plus the partial files already there (the HTTP path appends to them), so a resumed download starts where it stopped."""
import collections, os, re, signal, sys, time


def size(d, partial=False):
    n = 0
    for r, _, fs in os.walk(d):
        for f in fs:
            if not partial or f.endswith(".incomplete"):
                try:
                    n += os.path.getsize(os.path.join(r, f))
                except OSError:
                    pass  # hf renamed it (the .incomplete becomes the file) between the listing and the stat
    return n


def gb(s):
    """hf's '36.2G' / '902.8M' (decimal units) -> bytes; None when it is not one."""
    m = re.fullmatch(r"([\d.]+)\s*([KMGT]?)B?", s.strip())
    return m and float(m.group(1)) * 1000 ** " KMGT".index(m.group(2) or " ")


def left(s):
    if s < 60:
        return "<1 min left"
    m = int(s // 60) + 1
    return f"~{m} min left" if m < 60 else f"~{m // 60} h {m % 60} min left"


def line(done, total, rate, idle=0):
    """idle: seconds without a byte. Past 10 s the line says so: a stalled server is not a speed being measured."""
    speed = (f"no data for {int(idle)} s, hf retries on its own" if idle >= 10 else
             f"{rate / 1e6:.1f} MB/s · {left((total - done) / rate)}" if rate > 0 else "measuring speed")
    return f"  {min(done, total) / 1e9:.1f} / {total / 1e9:.1f} GB · {speed}"


def main(d, total_s):
    total = gb(total_s)
    if not total:
        return 1
    os.makedirs(d, exist_ok=True)
    base = size(d) - size(d, partial=True)  # bytes already in DIR that are not part of this download
    seen = collections.deque(maxlen=6)  # (time, done): the speed over the last ~10 s, not since the start
    state = {"text": ""}
    last, moved = -1, time.monotonic()  # the last count and when it last grew

    def stop(*_):
        sys.stderr.write(f"\r{state['text']}\033[K\n")
        sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    while True:
        done = max(0, size(d) - base)
        now = time.monotonic()
        if done != last:
            last, moved = done, now
        seen.append((now, done))
        (t0, d0), (t1, d1) = seen[0], seen[-1]
        state["text"] = line(done, total, (d1 - d0) / (t1 - t0) if t1 > t0 else 0, now - moved)
        sys.stderr.write(f"\r{state['text']}\033[K")
        sys.stderr.flush()
        time.sleep(2)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        assert gb("36.2G") == 36.2e9 and gb("902.8M") == 902.8e6 and gb("0.0") == 0 and gb("-") is None
        assert line(12.4e9, 36.2e9, 24e6) == "  12.4 / 36.2 GB · 24.0 MB/s · ~17 min left", line(12.4e9, 36.2e9, 24e6)
        assert left(2 * 3600 + 5 * 60) == "~2 h 6 min left" and left(20) == "<1 min left" and line(0, 1e9, 0).endswith("measuring speed")
        assert line(30.8e9, 36.2e9, 0, 25).endswith("no data for 25 s, hf retries on its own") and line(1e9, 2e9, 5e6, 9).endswith("left")
        sys.exit(0)
    sys.exit(main(*sys.argv[1:3]))
