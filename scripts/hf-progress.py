#!/usr/bin/env python3
"""hf-progress.py DIR TOTAL: one progress line on stderr for an `hf download --quiet --local-dir DIR`, redrawn every 2 s
until SIGTERM. hf's own output is two bars, a total marked "incomplete" and a per-file bar at 0 until a whole shard lands.
TOTAL is hf's --dry-run figure ("36.2G": what is still to fetch, partial files counted whole). Done = what DIR grew by
plus the partial files already there (the HTTP path appends to them), so a resumed download starts where it stopped."""
import base64, collections, hashlib, os, re, shutil, signal, sys, time


def scan(d):
    """-> (total_bytes, partial_bytes, done_files, partials {path: size})"""
    total = partial = files = 0
    partials = {}
    for r, ds, fs in os.walk(d):
        in_cache = ".cache" in os.path.relpath(r, d).split(os.sep)
        for f in fs:
            p = os.path.join(r, f)
            try:
                sz = os.path.getsize(p)
            except OSError:
                continue  # hf renamed it (the .incomplete becomes the file) between the listing and the stat
            total += sz
            if f.endswith(".incomplete"):
                partial += sz
                partials[p] = sz
            elif not in_cache:
                files += 1
    return total, partial, files, partials


def parse_manifest(path):
    """hf --dry-run output -> (files_total, {partial_short_prefix: basename})"""
    if not path or not os.path.isfile(path):
        return 0, {}
    ftotal, names = 0, {}
    try:
        for raw in open(path):
            m = re.search(r"Will download (\d+) files?", raw)
            if m:
                ftotal = int(m.group(1))
                continue
            if "\t" in raw and not raw.startswith("file\t"):
                base = os.path.basename(raw.split("\t", 1)[0].strip())
                if base:
                    short = base64.urlsafe_b64encode(hashlib.sha1((base + ".metadata").encode()).digest()).decode()
                    names[short] = base
    except OSError:
        pass
    return ftotal, names


def active_file(prev, cur, names):
    """Name of the currently growing .incomplete file (else most recently modified), or None."""
    grew = [p for p, sz in cur.items() if sz > prev.get(p, -1)]
    pick = max(grew, key=lambda p: cur[p] - prev.get(p, 0)) if grew else None
    if not pick and cur:
        try:
            pick = max(cur, key=lambda p: os.path.getmtime(p))
        except OSError:
            pick = next(iter(cur))
    if not pick:
        return None
    short = os.path.basename(pick).split(".", 1)[0]
    return names.get(short)


def bar(done, total, width=12):
    pct = 0 if total <= 0 else min(100, max(0, int(done * 100 // total)))
    fill = int(round(pct * width / 100))
    return f"{'█' * fill}{'░' * (width - fill)} {pct:2d}%"


def elapsed_s(s):
    s = max(0, int(s))
    if s < 60:
        return f"{s}s"
    m, sec = divmod(s, 60)
    return f"{m}m {sec:02d}s" if m < 60 else f"{m // 60}h {m % 60:02d}m"


def fit(text):
    """Keep single-line progress within terminal width so \\r\\033[K never wraps."""
    cols = shutil.get_terminal_size((120, 24)).columns
    return text if len(text) < cols else text[:max(1, cols - 2)] + "…"


def gb(s):
    """hf's '36.2G' / '902.8M' (decimal units) -> bytes; None when it is not one."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGT]?)B?", s.strip())
    return m and float(m.group(1)) * 1000 ** " KMGT".index(m.group(2) or " ")


def left(s):
    if s < 60:
        return "<1 min left"
    m = int(s // 60) + 1
    return f"~{m} min left" if m < 60 else f"~{m // 60} h {m % 60} min left"


def dur(s):
    """Elapsed seconds -> short human string (never '0 min')."""
    s = max(1, int(round(s)))
    if s < 60:
        return f"{s} s"
    m, sec = divmod(s, 60)
    if m < 5 and sec:
        return f"{m} min {sec} s"
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


def fmt_size(done, total):
    """Format done / total in GB, MB, or KB so small downloads never read '0.0 / 0.0 GB'."""
    d = min(done, total)
    if total >= 1e8:
        return f"{d / 1e9:.1f} / {total / 1e9:.1f} GB"
    if total >= 1e6:
        return f"{d / 1e6:.1f} / {total / 1e6:.1f} MB"
    return f"{d / 1e3:.0f} / {total / 1e3:.0f} KB"


def line(done, total, rate, idle=0, source="Hugging Face", switch_in=None, files=None, elapsed=None, current=None, eta_rate=None):
    """idle: seconds without a byte. switch_in: seconds until ModelScope fallback (None when disabled)."""
    parts = [f"[{source}] {bar(done, total)}", fmt_size(done, total)]
    if files:
        parts.append(f"{files} files")
    if switch_in is not None:
        tail = "switching to ModelScope ..." if switch_in <= 0 else f"switching to ModelScope in {int(switch_in)} s"
        if idle >= 4:
            parts.append(f"no data for {int(idle)} s · {tail}")
        elif rate > 0:
            parts.append(f"{rate / 1e6:.1f} MB/s · {tail}")
        else:
            parts.append(f"measuring speed · {tail}")
    else:
        er = rate if eta_rate is None else eta_rate
        if idle >= 10:
            parts.append(f"no data for {int(idle)} s, hf retries on its own")
        elif rate > 0:
            parts.append(f"{rate / 1e6:.1f} MB/s")
            if elapsed is not None:
                parts.append(elapsed_s(elapsed))
            if er > 0:
                parts.append(left(max(0, total - done) / er))
        else:
            parts.append("measuring speed")
            if elapsed is not None and elapsed >= 2:
                parts.append(elapsed_s(elapsed))
    if current:
        parts.append(current)
    return "  " + " · ".join(parts)


def main(d, total_s, stall_s="0", min_mbs="0", manifest=""):
    total = gb(total_s)
    if not total:
        return 1
    stall, min_bps = int(stall_s), float(min_mbs) * 1e6
    ftotal, names = parse_manifest(manifest)
    os.makedirs(d, exist_ok=True)
    t_all, t_part, base_files, prev_partials = scan(d)
    base = t_all - t_part  # bytes already in DIR that are not part of this download
    seen = collections.deque()  # (time, done): 30 s rolling window so bursty flushes don't distort speed
    state = {"text": ""}
    now0 = time.monotonic()
    last, moved, max_done = -1, now0, t_part
    win_t, win_b, eta_rate = now0, t_part, 0.0

    def stop(*_):
        sys.stderr.write("\r\033[K")
        sys.stderr.flush()
        sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    while True:
        t_all, _, f_now, cur_partials = scan(d)
        done = max(max_done, t_all - base)
        max_done = done
        now = time.monotonic()
        if done != last:
            last, moved = done, now
        seen.append((now, done))
        while len(seen) > 2 and now - seen[0][0] > 30:
            seen.popleft()
        (t0, d0), (t1, d1) = seen[0], seen[-1]
        rate = max(0.0, (d1 - d0) / (t1 - t0)) if t1 - t0 >= 2 else 0.0
        if rate > 0:
            eta_rate = rate if eta_rate <= 0 else 0.7 * eta_rate + 0.3 * rate
        idle = now - moved
        switch_in = None
        if stall > 0:
            wt = now - win_t
            if wt >= stall and (done - win_b) >= wt * min_bps:
                win_t, win_b = now, done
                wt = 0
            # Only apply the throughput floor when the download is large enough to sustain it; tiny updates still trip on idle stalls.
            if idle >= 4 or (total >= stall * min_bps and wt >= 4 and (done - win_b) / wt < min_bps):
                switch_in = max(0, stall - wt)
        files_s = f"{min(max(0, f_now - base_files), ftotal)}/{ftotal}" if ftotal > 0 else None
        cur_name = active_file(prev_partials, cur_partials, names)
        prev_partials = cur_partials
        state["text"] = line(done, total, rate, idle, switch_in=switch_in, files=files_s,
                             elapsed=now - now0, current=cur_name, eta_rate=eta_rate or rate)
        sys.stderr.write(f"\r{fit(state['text'])}\033[K")
        sys.stderr.flush()
        time.sleep(2)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--self-test"]:
        assert gb("36.2G") == 36.2e9 and gb("902.8M") == 902.8e6 and gb("0.0") == 0 and gb("-") is None
        s1 = line(12.4e9, 36.2e9, 24e6, files="5/14", elapsed=533, current="shard.hgn")
        assert s1 == "  [Hugging Face] ████░░░░░░░░ 34% · 12.4 / 36.2 GB · 5/14 files · 24.0 MB/s · 8m 53s · ~17 min left · shard.hgn", s1
        s2 = line(1e9, 2e9, 10e6, source="ModelScope", files="1/3", elapsed=45, current="a.gguf")
        assert s2 == "  [ModelScope] ██████░░░░░░ 50% · 1.0 / 2.0 GB · 1/3 files · 10.0 MB/s · 45s · ~2 min left · a.gguf", s2
        assert left(2 * 3600 + 5 * 60) == "~2 h 6 min left" and left(20) == "<1 min left" and line(0, 1e9, 0).endswith("measuring speed")
        assert line(30.8e9, 36.2e9, 0, 25).endswith("no data for 25 s, hf retries on its own") and line(1e9, 2e9, 5e6, 9).endswith("left")
        assert line(1e9, 2e9, 0, 6, switch_in=4).endswith("no data for 6 s · switching to ModelScope in 4 s")
        assert line(1e9, 2e9, 1.2e6, 0, switch_in=3).endswith("1.2 MB/s · switching to ModelScope in 3 s")
        assert dur(0.2) == "1 s" and dur(45) == "45 s" and dur(80) == "1 min 20 s" and dur(600) == "10 min"
        assert elapsed_s(9) == "9s" and elapsed_s(533) == "8m 53s" and elapsed_s(3665) == "1h 01m"
        assert fmt_size(1.2e6, 5.4e6) == "1.2 / 5.4 MB" and fmt_size(5e3, 24e3) == "5 / 24 KB"
        sys.exit(0)
    sys.exit(main(*sys.argv[1:6]))
