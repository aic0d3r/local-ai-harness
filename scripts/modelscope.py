#!/usr/bin/env python3
"""modelscope.py HF-DOWNLOAD-ARGS: fetch an `hf download` (REPO [FILE...] [--include PAT] [--revision REV] --local-dir DIR)
from ModelScope's copy of the repo (www.modelscope.ai), for when Hugging Face's file server stalls (measured 2026-12-04:
0.03 MB/s there, 12-32 MB/s here). lib-hf.sh's hf_dl calls it with the arguments it gave hf.

Only files whose SHA-256 on ModelScope equals the one Hugging Face lists at the pinned revision are fetched; ModelScope is
trusted for bytes, never for hashes. They go into hf's own partial file (either side resumes the other's bytes), are hashed
again, and are moved into place with hf's metadata, so hf counts them as done and fetches only what ModelScope lacks.
Exit 0: every requested file is in place; 3: ModelScope fetched some files, hf must fetch the rest;
2: ModelScope has none of the needed files; 1: a download or hash failure. Stdlib only."""
import base64, fnmatch, hashlib, http.client, importlib.util, json, os, sys, time, urllib.parse, urllib.request

MS = "https://www.modelscope.ai"
HF = "https://huggingface.co"  # not HF_ENDPOINT: the hashes come from Hugging Face itself, whatever mirror is set
VALUED = {"--revision", "--include", "--exclude", "--local-dir", "--cache-dir", "--token", "--max-workers", "--repo-type", "--format"}
here = os.path.dirname(os.path.abspath(__file__))


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(here, f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def get(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "local-ai-harness"}), timeout=timeout) as r:
        return json.load(r)


def parse(argv):
    """hf download's arguments -> (repo, files, includes, excludes, revision, local_dir)"""
    repo, files, inc, exc, opt, i = None, [], [], [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a in VALUED:
            v = argv[i + 1] if i + 1 < len(argv) else ""
            (inc if a == "--include" else exc if a == "--exclude" else opt.setdefault(a, [])).append(v)
            i += 2
            continue
        if not a.startswith("-"):
            if repo:
                files.append(a)
            else:
                repo = a
        i += 1
    return repo, files, inc, exc, (opt.get("--revision") or ["main"])[-1], (opt.get("--local-dir") or [""])[-1]


def wanted(paths, files, inc, exc):
    """hf's selection: the named files and folders ("tokenizer/"), else what --include matches (all without one), minus --exclude"""
    def hit(p, pats):  # as hf: a pattern ending in / means everything under it
        return any(fnmatch.fnmatch(p, g + "*" if g.endswith("/") else g) for g in pats)
    folders = [f for f in files if f.endswith("/")]
    pick = [p for p in paths if p in files or hit(p, folders)] if files else [p for p in paths if not inc or hit(p, inc)]
    return [p for p in pick if not hit(p, exc)]


def partial(local_dir, path, sha):
    """hf's own partial file for path (huggingface_hub _local_folder: short hash of the metadata name + the etag)"""
    meta = os.path.basename(path) + ".metadata"
    short = base64.urlsafe_b64encode(hashlib.sha1(meta.encode()).digest()).decode()
    return os.path.join(local_dir, ".cache", "huggingface", "download", os.path.dirname(path), f"{short}.{sha}.incomplete")


def fetch(url, dst, size, show):
    """Append to dst from ModelScope until it holds size bytes (Range from what is there; 8 tries)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    for _ in range(8):
        have = os.path.getsize(dst) if os.path.exists(dst) else 0
        if have == size:
            return True
        if have > size:  # oversized/corrupt partial: start this file over instead of failing with HTTP 416
            os.remove(dst)
            have = 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "local-ai-harness", "Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=30) as r, open(dst, "ab" if r.status == 206 else "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    show()
        except (OSError, http.client.HTTPException) as e:
            sys.stderr.write(f"\r\033[K  ! [ModelScope] {e}; resuming\n")
            sys.stderr.flush()
            time.sleep(3)
    return os.path.exists(dst) and os.path.getsize(dst) == size


def hash_file(path, size, name, tag):
    """SHA-256 with live percentage on a terminal so multi-GB shards never look frozen."""
    h, done, last, tty = hashlib.sha256(), 0, 0.0, sys.stderr.isatty()
    if tty:
        sys.stderr.write(f"\r\033[K  {tag} verifying {name} (0%) ...")
        sys.stderr.flush()
    else:
        sys.stderr.write(f"  {tag} verifying {name} ...\n")
    with open(path, "rb") as f:
        while chunk := f.read(1 << 23):
            h.update(chunk)
            done += len(chunk)
            now = time.monotonic()
            if tty and size > 0 and now - last >= 0.5:
                sys.stderr.write(f"\r\033[K  {tag} verifying {name} ({min(100, done * 100 // size)}%) ...")
                sys.stderr.flush()
                last = now
    return h.hexdigest()


def main(argv):
    repo, files, inc, exc, rev, d = parse(argv)
    if not (repo and d):
        print(__doc__, file=sys.stderr)
        return 1
    tty = sys.stderr.isatty()
    if tty:
        sys.stderr.write("\r\033[K  [ModelScope] checking mirror file list ...")
        sys.stderr.flush()
    vh = load("verify-hf")
    try:
        hf = vh.listing(repo, rev, HF)
        commit = get(f"{HF}/api/models/{repo}/revision/{urllib.parse.quote(rev, safe='')}")["sha"]
        ms = {f["Path"]: f for f in (get(f"{MS}/api/v1/models/{repo}/repo/files?Revision=master&Recursive=true").get("Data") or {}).get("Files") or []}
    except (OSError, ValueError, KeyError) as e:
        sys.stderr.write(f"\r\033[K  [ModelScope] could not compare file lists ({e}); using Hugging Face\n")
        return 2
    # shortcut: one page of ModelScope's file list (all 84 files of the biggest repo here); page it if a repo outgrows that
    want = wanted(sorted(hf), files, inc, exc)
    need = [p for p in want if not (os.path.isfile(os.path.join(d, p)) and os.path.getsize(os.path.join(d, p)) == hf[p]["size"])]
    if not need:
        if tty:
            sys.stderr.write("\r\033[K")
            sys.stderr.flush()
        return 0
    todo = [p for p in need if hf[p]["sha256"] and (ms.get(p) or {}).get("Sha256") == hf[p]["sha256"]]
    missing = [p for p in need if p not in set(todo)]
    if not todo:
        if tty:
            sys.stderr.write("\r\033[K")
            sys.stderr.flush()
        return 2
    prog = load("hf-progress")
    parts = {p: partial(d, p, hf[p]["sha256"]) for p in todo}
    total = sum(hf[p]["size"] for p in todo)
    start, seen, last, finished, cur, cur_name, eta_rate = time.monotonic(), [], [0.0], [0], [1], [""], [0.0]

    def show(force=False):  # the same line as hf-progress.py, 30 s rolling window on a terminal
        now = time.monotonic()
        if not tty or (not force and now - last[0] < 2):
            return
        done = finished[0] + sum(os.path.getsize(f) for f in parts.values() if os.path.exists(f))
        seen.append((now, done))
        while len(seen) > 2 and now - seen[0][0] > 30:
            seen.pop(0)
        rate = max(0.0, (seen[-1][1] - seen[0][1]) / (seen[-1][0] - seen[0][0])) if seen[-1][0] - seen[0][0] >= 2 else 0.0
        if rate > 0:
            eta_rate[0] = rate if eta_rate[0] <= 0 else 0.7 * eta_rate[0] + 0.3 * rate
        files_s = f"{cur[0]}/{len(todo)}" if len(todo) > 1 else None
        text = prog.line(done, total, rate, source="ModelScope", files=files_s,
                         elapsed=now - start, current=cur_name[0], eta_rate=eta_rate[0] or rate)
        sys.stderr.write(f"\r{prog.fit(text)}\033[K")
        sys.stderr.flush()
        last[0] = now
    for idx, p in enumerate(todo, 1):
        cur[0], cur_name[0] = idx, os.path.basename(p)
        show(force=True)
        url = f"{MS}/models/{repo}/resolve/master/{urllib.parse.quote(p)}"
        if not fetch(url, parts[p], hf[p]["size"], show):
            sys.stderr.write(f"\r\033[K  ! [ModelScope] {p} did not complete; hf resumes it\n")
            return 1
        tag = f"[ModelScope {idx}/{len(todo)}]" if len(todo) > 1 else "[ModelScope]"
        if hash_file(parts[p], hf[p]["size"], os.path.basename(p), tag) != hf[p]["sha256"]:
            os.remove(parts[p])  # bad bytes: hf starts this file over
            sys.stderr.write(f"\r\033[K  ! {p}: ModelScope's bytes do not match Hugging Face's SHA-256; deleted, hf fetches it again\n")
            return 1
        dst = os.path.join(d, p)
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        os.replace(parts[p], dst)
        finished[0] += hf[p]["size"]
        with open(os.path.join(os.path.dirname(parts[p]), os.path.basename(p) + ".metadata"), "w") as f:
            f.write(f"{commit}\n{hf[p]['sha256']}\n{time.time()}\n")  # hf's metadata: this commit and etag are done
    sys.stderr.write(f"\r\033[K  \u2713 {total / 1e9:.1f} GB from ModelScope in {prog.dur(time.monotonic() - start)} (SHA-256 verified against Hugging Face)\n")
    if missing:
        sys.stderr.write(f"  [ModelScope] fetched {len(todo)}/{len(need)} file(s); resuming remaining {len(missing)} on Hugging Face\n")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
