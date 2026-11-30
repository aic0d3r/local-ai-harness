#!/usr/bin/env python3
"""Build the abliterated CIRU model folder from the stock one: SC117's refusal edit is 20 BF16 tensors
(model.llm.layers.4..23.attn.wo_ud.weight), the rest of Inkling 2 Mini untouched (experts, CIRU's fitted layers,
vision tower, MTP head). CIRU stores those 20 byte-identical to Thinking Machines' release, so the edit is a byte copy:
fetch the 20 tensors (~283 MB) from SC117's BF16 GGUF with Range requests, check each against its pinned sha256, write
them into a copy of the stock safetensors. Every other file is hard-linked from the stock folder (copied across disks).
  scripts/ciru-abliterate.py STOCK_DIR DEST_DIR
Stdlib only. Exits 1 on any mismatch; DEST_DIR appears only when the result checks out (docs/ENGINES.md#abliterated-models)."""
import hashlib, json, os, shutil, struct, sys, urllib.request

REPO, REV = "SC117/Inkling-2-Mini-abliterated-FIT-GGUF", "12b8f12608d061f7dea2af897053a65f04a39ef3"
URL = f"https://huggingface.co/{REPO}/resolve/{REV}/Inkling-2-Mini-abliterated-BF16.gguf"
ST = "model-00001-of-00001.safetensors"
STOCK_SHA = "65e60f51aa1284d4fb022584908c315270334d991828bb774af60584523539d1"  # CIRU's WEIGHTS.sha256 (jcbtc, v1.7.0)
OUT_SHA = "bd8132f97ce453765b1a83cfa7aac865c4f89f8c57f24601663d97a946083cf7"  # the patched file (built and diffed against stock 2026-11-30)
NBYTES = 2304 * 3072 * 2  # BF16 [2304, 3072], same row-major bytes in the GGUF (blk.L.attn_output.weight) and the safetensors
# layer: (offset in the GGUF at REV, sha256 of the tensor's bytes); layers 0-3 are unedited (checked equal to the release)
PINS = {
    4: (38719169888, "ef2dff613c44f0209e47a3e3b8d20a2c290e724dfd617995a4c1dcf05a5ce53e"),
    5: (40813065568, "471825bd525c254d1ef563532b24b9dd1d7c75d2a37a2762c397badc40bf83ba"),
    6: (42906684768, "8b56826a70042280fa72631a31005c90f0f98041beae02fdb7039c005bb9f5e8"),
    7: (45009722720, "1235240e686a9a482c7c4eabca2c1da439eed40fb357ee3704a345a435c2a3b9"),
    8: (47112760672, "b39b061496d4e80918a2edbdd4ae7115ea1f7de69a4e812f7c2384e11d50fc25"),
    9: (49215798624, "0b1d4f36745fa9b042f602d1110936c564b576d527e74a5259e7ea0887ba94dc"),
    10: (5145120096, "48eb2b6f86e0d069e2ee2a6dd7182ff64936251264bed2808f96cfe8a3fc061d"),
    11: (7248452960, "42c0e99c9a7d8e69704d4547bf9b89f5246c270c502b99ff110efcdd2e3646cc"),
    12: (9351509344, "99eed4f700a4aed871f3c8aee3b87fef595228a10deb8df8e69646c132a80ac6"),
    13: (11454547296, "bcc264f2b0e39c307b88f5970372d4c997e4d41fe22329cf70c16de44b16dffc"),
    14: (13557585248, "b75d005565d306a1ae74fb72debf9f46c06a097e13a20d9c9053e1f03fc61b52"),
    15: (15660623200, "985f8ebc6779a1362099dde9449e6206a4d50318cce5cf25345520b5b18d56b7"),
    16: (17763661152, "448f8674eff6e856fa427cb7cdb1a8fa396acfd4a58fcc82010494a9d5cc28da"),
    17: (19866994016, "f395fc7a74664ebd1b7dffda5dc1f4046b8ec838a35d4b38206757f242a729e6"),
    18: (21970050400, "f729640e68d16d58e4af4616f94c93d00cea7d816393ceaf0ecb9e22800f044b"),
    19: (24063651168, "0729570a61fe8199fbd365600d7551454bc0e906d7a05aa862becdf9553d775c"),
    20: (28250852704, "33284ba1d770e2e3af346c4036f9f128f518e8090287c79382846d2a33e15181"),
    21: (30344453472, "de181eaec43e72af20a3c085b942c3beb00c1b62e07818709372862c07e7be4d"),
    22: (32438054240, "23143b301ff97ad6ce0733aaf09eb53c25cbc67f4573ee8cfd323f9cd320bc74"),
    23: (34531949920, "f978affaf6d9bb0fbd937d41c360cd236b0de6d21df8657c78cbcb47344142e4"),
}


def die(msg):
    print(f"  {msg}", file=sys.stderr)
    sys.exit(1)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 24):
            h.update(b)
    return h.hexdigest()


def fetch(off, n):
    hdr = {"Range": f"bytes={off}-{off + n - 1}"}
    if os.environ.get("HF_TOKEN"):
        hdr["Authorization"] = f"Bearer {os.environ['HF_TOKEN']}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL, headers=hdr), timeout=120) as r:
                b = r.read()
            if len(b) == n:
                return b
        except OSError as e:
            print(f"  fetch failed ({e}), retry {attempt + 1}/5", file=sys.stderr)
    die(f"could not fetch {n} bytes at {off} from {REPO}")


def main(src, dst):
    if os.path.isfile(os.path.join(dst, ST)):
        print(f"  already there: {dst}")
        return
    if not os.path.isfile(os.path.join(src, ST)):
        die(f"stock CIRU weights missing in {src}: server/start-ciru.sh --install")
    print("  checking the stock weights (sha256, ~1 min) ...")
    if sha256(os.path.join(src, ST)) != STOCK_SHA:
        die(f"{src}/{ST} is not CIRU's v1.7.0 file: the pinned edit offsets would be wrong")
    with open(os.path.join(src, ST), "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        head = json.loads(f.read(n))
    print(f"  fetching 20 tensors (~{20 * NBYTES >> 20} MB) from {REPO}@{REV[:8]} ...")
    edits = []
    for layer, (off, want) in PINS.items():
        t = head[f"model.llm.layers.{layer}.attn.wo_ud.weight"]
        a, b = t["data_offsets"]
        if t["dtype"] != "BF16" or t["shape"] != [2304, 3072] or b - a != NBYTES:
            die(f"layer {layer}: unexpected tensor {t} in the stock file")
        data = fetch(off, NBYTES)
        if hashlib.sha256(data).hexdigest() != want:
            die(f"layer {layer}: fetched bytes do not match the pinned sha256")
        edits.append((8 + n + a, data))
    tmp = dst + ".partial"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != ".cache"]  # hf's download state belongs to the stock folder
        rel = os.path.relpath(root, src)
        os.makedirs(os.path.join(tmp, rel), exist_ok=True)
        for name in files:
            s, d = os.path.join(root, name), os.path.join(tmp, rel, name)
            if rel == "." and name in (ST, "WEIGHTS.sha256"):
                continue
            try:
                os.link(s, d)
            except OSError:
                shutil.copy2(s, d)
    print(f"  copying the stock safetensors ({os.path.getsize(os.path.join(src, ST)) >> 30} GiB) and patching it ...")
    out = os.path.join(tmp, ST)
    shutil.copyfile(os.path.join(src, ST), out)
    with open(out, "r+b") as f:
        for pos, data in edits:
            f.seek(pos)
            f.write(data)
        f.flush()
        os.fsync(f.fileno())
    got = sha256(out)
    if OUT_SHA and got != OUT_SHA:
        die(f"patched file sha256 {got} != pinned {OUT_SHA}")
    # serve.sh does not read WEIGHTS.sha256; start-ciru.sh's --check wants it, so it lists this folder's own file
    lines = open(os.path.join(src, "WEIGHTS.sha256")).read().splitlines()
    with open(os.path.join(tmp, "WEIGHTS.sha256"), "w") as f:
        f.write("".join(f"{got}  {ST}\n" if l.endswith(f"  {ST}") else l + "\n" for l in lines))
    with open(os.path.join(tmp, "ABLITERATED.json"), "w") as f:
        json.dump({"source": f"{REPO}@{REV}", "tensors": [f"model.llm.layers.{l}.attn.wo_ud.weight" for l in PINS],
                   "stock_sha256": STOCK_SHA, "sha256": got}, f, indent=1)
    os.rename(tmp, dst)
    print(f"  done: {dst} (sha256 {got})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        die(__doc__.split("\n")[5].strip())
    main(*(os.path.abspath(p) for p in sys.argv[1:]))
