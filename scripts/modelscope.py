#!/usr/bin/env python3
"""modelscope.py HF-DOWNLOAD-ARGS: fetch an `hf download` (REPO [FILE...] [--include PAT] [--revision REV] --local-dir DIR)
from ModelScope's copy of the repo (www.modelscope.ai), for when Hugging Face's file server stalls (measured 2026-12-04:
0.03 MB/s there, 12-32 MB/s here). lib-hf.sh's hf_dl calls it with the arguments it gave hf.

Only files whose SHA-256 on ModelScope equals the one Hugging Face lists at the pinned revision are fetched; ModelScope is
trusted for bytes, never for hashes. They go into hf's own partial file (either side resumes the other's bytes), are hashed
again, and are moved into place with hf's metadata, so hf counts them as done and fetches only what ModelScope lacks.
Exit 0: every file ModelScope has is in place; 2: ModelScope has none of them; 1: a download or hash failure. Stdlib only."""
import base64, fnmatch, hashlib, importlib.util, json, os, sys, time, urllib.parse, urllib.request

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
    """hf's selection: the named files, else what --include matches (all without one), minus --exclude"""
    pick = [p for p in paths if p in files] if files else [p for p in paths if not inc or any(fnmatch.fnmatch(p, g) for g in inc)]
    return [p for p in pick if not any(fnmatch.fnmatch(p, g) for g in exc)]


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
        if have >= size:
            return have == size
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "local-ai-harness", "Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=30) as r, open(dst, "ab" if r.status == 206 else "wb") as f:
                while chunk := r.read(1 << 23):
                    f.write(chunk)
                    show()
        except OSError as e:
            sys.stderr.write(f"\r\033[K  ! ModelScope: {e}; resuming\n")
            time.sleep(3)
    return os.path.exists(dst) and os.path.getsize(dst) == size


def main(argv):
    repo, files, inc, exc, rev, d = parse(argv)
    if not (repo and d):
        print(__doc__, file=sys.stderr)
        return 1
    vh = load("verify-hf")
    try:
        hf = vh.listing(repo, rev, HF)
        commit = get(f"{HF}/api/models/{repo}/revision/{urllib.parse.quote(rev, safe='')}")["sha"]
        ms = {f["Path"]: f for f in (get(f"{MS}/api/v1/models/{repo}/repo/files?Revision=master&Recursive=true").get("Data") or {}).get("Files") or []}
    except (OSError, ValueError, KeyError) as e:
        print(f"  ModelScope: could not compare file lists ({e}); staying on Hugging Face", file=sys.stderr)
        return 2
    # shortcut: one page of ModelScope's file list (all 84 files of the biggest repo here); page it if a repo outgrows that
    todo = [p for p in wanted(sorted(hf), files, inc, exc)
            if hf[p]["sha256"] and (ms.get(p) or {}).get("Sha256") == hf[p]["sha256"]
            and not (os.path.isfile(os.path.join(d, p)) and os.path.getsize(os.path.join(d, p)) == hf[p]["size"])]
    if not todo:
        return 2
    prog = load("hf-progress")
    parts = {p: partial(d, p, hf[p]["sha256"]) for p in todo}
    total = sum(hf[p]["size"] for p in todo)
    start, seen, last, finished = time.monotonic(), [], [0.0], [0]

    def show():  # the same line as hf-progress.py, every 2 s on a terminal
        now = time.monotonic()
        if now - last[0] < 2 or not sys.stderr.isatty():
            return
        done = finished[0] + sum(os.path.getsize(f) for f in parts.values() if os.path.exists(f))
        seen.append((now, done))
        del seen[:-6]
        rate = (seen[-1][1] - seen[0][1]) / (seen[-1][0] - seen[0][0]) if len(seen) > 1 else 0
        sys.stderr.write(f"\r{prog.line(done, total, rate)}\033[K")
        last[0] = now
    for p in todo:
        url = f"{MS}/models/{repo}/resolve/master/{urllib.parse.quote(p)}"
        if not fetch(url, parts[p], hf[p]["size"], show):
            sys.stderr.write(f"\r\033[K  ! ModelScope: {p} did not complete; hf resumes it\n")
            return 1
        sys.stderr.write(f"\r\033[K  checking {os.path.basename(p)} against Hugging Face's SHA-256 ...\n")
        if vh.sha256(parts[p], hf[p]["size"]) != hf[p]["sha256"]:
            os.remove(parts[p])  # bad bytes: hf starts this file over
            sys.stderr.write(f"  ! {p}: ModelScope's bytes do not match Hugging Face's SHA-256; deleted, hf fetches it again\n")
            return 1
        dst = os.path.join(d, p)
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        os.replace(parts[p], dst)
        finished[0] += hf[p]["size"]
        with open(os.path.join(os.path.dirname(parts[p]), os.path.basename(p) + ".metadata"), "w") as f:
            f.write(f"{commit}\n{hf[p]['sha256']}\n{time.time()}\n")  # hf's metadata: this commit and etag are done
    mins = (time.monotonic() - start) / 60
    sys.stderr.write(f"  \u2713 {total / 1e9:.1f} GB from ModelScope in {mins:.0f} min, SHA-256 checked against Hugging Face\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
