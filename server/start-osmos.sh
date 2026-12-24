#!/usr/bin/env bash
# osmos (libosmos) serving the osmos-evo pack (DeepSeek-V4.1-Flash) on osmos-api :8091, or the pack the saved model names
# in config/profiles.json (catalog "osmos": osmos-evo-1214-s, ud-iq1_m-1214, ud-q2_k_xl-1214, osmos-evo-1214, nemochonk-nano, nemochonk-nano-liberated, nemochonk-nano-liberated-q1, nemochonk-flash, muse-glimmer-1.5, inkling-2-mini, inkling-2-mini-liberated, inkling-2-mini-liberated-s, osmos-evo-inkling, hy4-flash, qwen38-ud-iq3_xxs, qwen4-35b-a3b-q4). Weights (DeepSeek-1017 only): stock, or
# abliterated = huihui-ai's UD-IQ1_M patch as an overlay (0.6 GB, the pack's own files untouched; docs/ENGINES.md#abliterated-models).
# On DeepSeek-1214 packs (libosmos 0.30.2+), --q5k-dense (4.25 GB Q5_K dense overlay) defaults on for new osmos-evo-1214-s / ud-iq1_m-1214 / ud-q2_k_xl-1214 installs (opt-in on osmos-evo-1214) and can be toggled in ./harness config or via OSMOS_Q5K_DENSE=1|0.
# On Mistral 5 nemochonk-nano / nemochonk-nano-liberated (libosmos 0.32.0+ / 0.35.0+), --q8-dense (3.10 GB Q8_0 dense overlay) defaults on for new installs; on nemochonk-nano-liberated-q1 (0.35.0+, 2.01 GB) and nemochonk-flash (0.32.1+, 10.3 GB), --q5k-dense defaults on (or opt-in --q8-dense via OSMOS_Q8_DENSE=1). Both can be toggled in ./harness config or via OSMOS_Q5K_DENSE / OSMOS_Q8_DENSE=1|0.
# On libosmos 0.34.0+, OSMOS_INT4=1|dense|0 toggles opt-in whole-engine W4A4 (--int4 or --int4-dense, GPU-only; incompatible with --npu). On 0.35.0+, OSMOS_KV_Q4=1|0 toggles native Mistral 5 Q4_0 KV cache, OSMOS_DEVICES sets multi-GPU split (auto or 0,1), and OSMOS_CPU_THREADS (0..64) sets hybrid CPU offload. On 0.35.2+, OSMOS_SLOT_SHARED=1|0 toggles opt-in shared-prefix slot checkpointing (slots.shared / --slot-shared). On 0.36.0+, OSMOS_DENSE_QUANT=q8|q5k|0 toggles engine-wide on-the-fly GPU dense quantization across all 8 families and OSMOS_CALIB=<path>|0 sets an optional GGUF v3 imatrix calibration file. On 0.37.0+, OSMOS_ADAPTER=<path>|0 sets a runtime residual-direction adapter (--adapter) across all 8 families, with optional OSMOS_ADAPTER_STRENGTH=<(0,2]>|0, OSMOS_ADAPTER_RANK=<1..8>|0, and OSMOS_ADAPTER_LAYERS=<lo:hi>|0 overrides. On 0.37.1+, OSMOS_STREAM_NGRAM=1|0|auto overrides Qwen4 Engram SSD streaming vs VRAM residency, and OSMOS_CACHE_PROMPT=0|1 toggles cold-prompt mode (--no-cache-prompt).
# osmos holds ~91 GiB of the GPU heap: one big engine at a time, stop halogen/gufo first (the wizard does).
# The pack is laid out by libosmos's own installer, which is also what fetches, verifies and (un)sets the overlay, so
# this launcher calls it rather than repeating that logic: `osmos_install.py <pack> --serve` builds nothing that is
# already built, downloads only what is missing, and execs osmos-api.
set -u
OSMOS_DIR=${OSMOS_DIR:-$([ -d "$HOME/LLMBench/engines/libosmos" ] && echo "$HOME/LLMBench/engines/libosmos" || echo "$HOME/coding/libosmos")}
[ "${1:-}" = --print-dir ] && { echo "$OSMOS_DIR"; exit 0; }  # the checkout: the update check reads its tag, upgrade-osmos.sh rebuilds it
OSMOS_MODELS=${OSMOS_MODELS:-$([ -d "$HOME/LLMBench/models" ] && echo "$HOME/LLMBench/models" || echo "$HOME/models")}
AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
# default pack is DeepSeek-V4.1-Flash-1214 (osmos-evo-1214-s); legacy packs (osmos-evo, hy4-flash) still launch via OSMOS_PACK
DEF_PACK=$(python3 "$(dirname "$0")/../setup/harness.py" model-info "$(cat "$AGENT_DIR/harness-model" 2>/dev/null)" osmos 2>/dev/null) || DEF_PACK=osmos-evo-1214-s
PACK=${OSMOS_PACK:-$DEF_PACK}
PORT=${OSMOS_PORT:-8091}
CFG=$OSMOS_MODELS/$PACK/osmos.json
# the wizard's saved answer (stock|abliterated); OSMOS_WEIGHTS overrides it. --print-weights only reports.
WEIGHTS="${OSMOS_WEIGHTS:-$(cat "$AGENT_DIR/harness-weights" 2>/dev/null)}"
WEIGHTS=${WEIGHTS:-stock}
case "$PACK" in *inkling*|qwen38*|qwen4*|osmos35b*|minicpm5*|hy4*|*-1214*|nemochonk*|muse-glimmer*) WEIGHTS=stock ;; esac  # the weights answer is DeepSeek-1017's (other packs ignore it)
MANIFEST=$OSMOS_DIR/tools/install/packs.json

# explicit q5k-dense preference: OSMOS_Q5K_DENSE=1|0|on|off|true|false, else harness-extras.json's osmos_q5k_dense; empty = unset
# A saved answer is a ./harness config row's: q5k-dense is not on the plain Nano packs, q8-dense is only on them
q5k_dense_pref() {
  local raw="${OSMOS_Q5K_DENSE:-}"
  if [ -n "$raw" ]; then
    case "${raw,,}" in
      1|on|true|yes) echo yes ;;
      0|off|false|no) echo no ;;
    esac
    return
  fi
  case "$PACK" in nemochonk-nano|nemochonk-nano-liberated) return ;; esac
  python3 - "$AGENT_DIR/harness-extras.json" <<'PY' 2>/dev/null
import json, sys
try:
    v = json.load(open(sys.argv[1])).get("osmos_q5k_dense")
    if isinstance(v, bool):
        print("yes" if v else "no")
except Exception:
    pass
PY
}
# true when this libosmos checkout defines a dense_q5k overlay for $PACK (v0.30.2+ on 1214 packs)
pack_has_q5k() {
  [ -f "$MANIFEST" ] && python3 - "$MANIFEST" "$PACK" <<'PY' 2>/dev/null
import json, sys
p = json.load(open(sys.argv[1])).get("packs", {}).get(sys.argv[2], {})
sys.exit(0 if p.get("dense_q5k") else 1)
PY
}
# explicit q8-dense preference: OSMOS_Q8_DENSE=1|0|on|off|true|false, else harness-extras.json's osmos_q8_dense; empty = unset
q8_dense_pref() {
  local raw="${OSMOS_Q8_DENSE:-}"
  if [ -n "$raw" ]; then
    case "${raw,,}" in
      1|on|true|yes) echo yes ;;
      0|off|false|no) echo no ;;
    esac
    return
  fi
  case "$PACK" in nemochonk-nano|nemochonk-nano-liberated) ;; *) return ;; esac
  python3 - "$AGENT_DIR/harness-extras.json" <<'PY' 2>/dev/null
import json, sys
try:
    v = json.load(open(sys.argv[1])).get("osmos_q8_dense")
    if isinstance(v, bool):
        print("yes" if v else "no")
except Exception:
    pass
PY
}
# true when this libosmos checkout defines a dense_q8 overlay for $PACK (v0.32.0+ on nemochonk-nano)
pack_has_q8() {
  [ -f "$MANIFEST" ] && python3 - "$MANIFEST" "$PACK" <<'PY' 2>/dev/null
import json, sys
p = json.load(open(sys.argv[1])).get("packs", {}).get(sys.argv[2], {})
sys.exit(0 if p.get("dense_q8") else 1)
PY
}
# match upgrade-osmos.sh: pass --npu when the built osmos-serve links XRT
npu_flags() {
  ldd "$OSMOS_DIR/bin/osmos-serve" 2>/dev/null | grep -q xrt && echo --npu
}
# explicit W4A4 preference (libosmos 0.34.0+): OSMOS_INT4=1|on|true|yes -> full, dense -> dense, 0|off|false|no -> no; empty = unset
int4_pref() {
  local raw="${OSMOS_INT4:-}"
  case "${raw,,}" in
    1|on|true|yes) echo full ;;
    dense) echo dense ;;
    0|off|false|no) echo no ;;
  esac
}
# existing int4 setting in osmos.json ("full", "dense", or empty), so a re-layout preserves it unless OSMOS_INT4 overrides
cfg_int4() {
  [ -f "$CFG" ] && python3 - "$CFG" <<'PY' 2>/dev/null
import json, sys
v = json.load(open(sys.argv[1])).get("int4")
if v is True:
    print("full")
elif v == "dense":
    print("dense")
PY
}

# the file the engine will load in place of the model's own tensors, or "stock"
print_weights() {
  if [ -f "$CFG" ] && python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); sys.exit(0 if c.get("overlay") else 1)' "$CFG" 2>/dev/null; then
    python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("overlay",""))' "$CFG"
  else
    echo stock
  fi
}
# the files osmos.json names that are not on disk (every shard of a -00001-of-N model, dangling links included), one a line
missing_files() {
  python3 - "$CFG" <<'PY'
import json, os, re, sys
c = json.load(open(sys.argv[1]))
paths = [c[k] for k in ("model", "picks", "drafter", "overlay", "adapter", "engram", "calib") if c.get(k) and c[k] != "inline"]  # Qwen4/Mistral 5's MTP drafter is in the model itself
if isinstance(c.get("vision"), dict) and c["vision"].get("mmproj"):
    paths.append(c["vision"]["mmproj"])
m = re.search(r"-00001-of-(\d{5})\.gguf$", c.get("model") or "")
if m:
    last = int(m.group(1)) - bool(c.get("engram"))  # an external Engram table (Qwen4) stands in for the last shard, the table's slot
    paths += [c["model"][:m.start()] + f"-{i:05d}-of-{m.group(1)}.gguf" for i in range(2, last + 1)]
missing = [p for p in paths if not os.path.exists(p)]
print("\n".join(missing))
sys.exit(1 if missing else 0)
PY
}
# serve when every file is there; otherwise say which are not and return (the installer below fetches them again)
serve_if_complete() {
  local miss; miss=$(missing_files) && serve
  echo "osmos: missing from the pack, the installer fetches it again: $(echo "$miss" | tr '\n' ' ')" >&2
}
[ "${1:-}" = --print-weights ] && { print_weights; exit 0; }
[ "${1:-}" = --print-pack ] && { echo "$PACK"; exit 0; }
# --install: lay the pack out (fetch, verify; the engine is built already) without serving it - the wizard's download step
if [ "${1:-}" = --install ]; then
  iflags=(--models "$OSMOS_MODELS" --no-build)
  i4_p=$(int4_pref)
  if [ "$i4_p" = full ]; then
    iflags+=(--int4)
  elif [ "$i4_p" = dense ]; then
    iflags+=(--int4-dense)
  elif [ -n "$(npu_flags)" ]; then
    iflags+=(--npu)  # libosmos v0.34.0+: --int4/--int4-dense cannot be combined with --npu
  fi
  # new 1214-s / ud-iq1_m-1214 / ud-q2_k_xl-1214 (v0.30.2+), nemochonk-flash (v0.32.1+), and nemochonk-nano-liberated-q1 (v0.35.0+)
  # installs default --q5k-dense on; new nemochonk-nano (v0.32.0+) and nemochonk-nano-liberated (v0.35.0+) installs default
  # --q8-dense on. osmos_install.py accepts at most one dense overlay flag.
  q5k_p=$(q5k_dense_pref)
  q8_p=$(q8_dense_pref)
  added_dense=0
  case "$PACK" in
    osmos-evo-1214-s|ud-iq1_m-1214|ud-q2_k_xl-1214)
      [ "$q5k_p" != no ] && pack_has_q5k && { iflags+=(--q5k-dense); added_dense=1; } ;;
    nemochonk-flash|nemochonk-nano-liberated-q1)
      { [ "$q5k_p" = yes ] || { [ "$q5k_p" != no ] && [ "$q8_p" != yes ]; }; } && pack_has_q5k && { iflags+=(--q5k-dense); added_dense=1; } ;;
    *)
      [ "$q5k_p" = yes ] && pack_has_q5k && { iflags+=(--q5k-dense); added_dense=1; } ;;
  esac
  if [ "$added_dense" = 0 ]; then
    case "$PACK" in
      nemochonk-nano|nemochonk-nano-liberated) [ "$q8_p" != no ] && pack_has_q8 && iflags+=(--q8-dense) ;;
      *) [ "$q8_p" = yes ] && pack_has_q8 && iflags+=(--q8-dense) ;;
    esac
  fi
  # re-laying out an existing pack (e.g. adding --q5k-dense): skip re-hashing hundreds of GB already on disk
  [ -f "$CFG" ] && iflags+=(--trust-size --have "$OSMOS_MODELS")
  cd "$OSMOS_DIR" && exec python3 tools/install/osmos_install.py "$PACK" "${iflags[@]}"
fi
if [ "${1:-}" = --check ]; then  # upgrade-osmos.sh's preflight: the pack complete, before anything is stopped
  [ -f "$CFG" ] || { echo "$CFG"; exit 1; }
  missing_files; exit
fi

case "${1:-$WEIGHTS}" in
  stock|abliterated) W=${1:-$WEIGHTS} ;;
  *) echo "usage: $0 [stock|abliterated] [--print-weights]" >&2; exit 2 ;;
esac

[ -x "$OSMOS_DIR/tools/install/osmos_install.py" ] || { echo "libosmos not found at $OSMOS_DIR (set OSMOS_DIR)" >&2; exit 1; }
[ -f "$CFG" ] || { echo "pack not installed: $CFG (run the installer once: tools/install/osmos_install.py $PACK --models $OSMOS_MODELS --serve)" >&2; exit 1; }

# the remembered GPU budget (server/osmos-budget.py): sizing is ~200 s of a ~207 s start, a known budget builds once.
# A watcher saves what a sizing start finds; it follows this pid, which exec keeps.
BUDGET="$(dirname "$0")/osmos-budget.py"
watch_budget() {
  local room; room=$(python3 "$BUDGET" room "$CFG" 2>/dev/null) || return 0
  setsid python3 "$BUDGET" watch $$ "$CFG" "$OSMOS_DIR" "$room" >/dev/null 2>&1 </dev/null &
}
serve() {
  local run; run=$(python3 "$BUDGET" pick "$CFG" "$OSMOS_DIR") || run=$CFG  # a broken helper must not stop a start
  watch_budget
  exec "$OSMOS_DIR/bin/osmos-api" --config "$run" --port "$PORT"
}

# overlay management: 1214 packs manage dense_q5k, nemochonk-nano manages dense_q8, and nemochonk-flash supports both
# dense_q5k and dense_q8 when explicitly toggled (never stripping an existing overlay when unset, so upgrades stay
# offline-safe); 1017 packs manage abliterated via W; other packs keep osmos.json as-is.
OVERLAY_FIELD=""
OVERLAY_FLAG=""
WANT_OVERLAY=""
OVERLAY_DESC=""
if pack_has_q5k || pack_has_q8; then
  q5k=$(pack_has_q5k && q5k_dense_pref || true)
  q8=$(pack_has_q8 && q8_dense_pref || true)
  if [ "$q5k" = yes ]; then
    OVERLAY_FIELD=dense_q5k; OVERLAY_FLAG=--q5k-dense; WANT_OVERLAY=yes; OVERLAY_DESC="q5k-dense"
  elif [ "$q8" = yes ]; then
    OVERLAY_FIELD=dense_q8; OVERLAY_FLAG=--q8-dense; WANT_OVERLAY=yes; OVERLAY_DESC="q8-dense"
  elif [ "$q5k" = no ]; then
    OVERLAY_FIELD=dense_q5k; OVERLAY_FLAG=--q5k-dense; WANT_OVERLAY=no; OVERLAY_DESC="stock dense"
  elif [ "$q8" = no ]; then
    OVERLAY_FIELD=dense_q8; OVERLAY_FLAG=--q8-dense; WANT_OVERLAY=no; OVERLAY_DESC="lossless dense"
  fi
else
  case "$PACK" in
    *inkling*|qwen38*|qwen4*|osmos35b*|minicpm5*|hy4*|*-1214*|nemochonk*|muse-glimmer*) ;;  # no managed overlay on this pack/checkout: preserve osmos.json as-is
    *)
      OVERLAY_FIELD=overlay
      OVERLAY_FLAG=--abliterated
      WANT_OVERLAY=$([ "$W" = abliterated ] && echo yes || echo no)
      OVERLAY_DESC="$W weights"
      ;;
  esac
fi

if [ -n "$WANT_OVERLAY" ]; then
  # already on the requested overlay state (matching the exact overlay file when switching between dense_q5k and dense_q8)
  cur_ov=$(print_weights)
  on_target=no
  if [ "$WANT_OVERLAY" = no ]; then
    [ "$cur_ov" = stock ] && on_target=yes
  elif [ "$cur_ov" != stock ]; then
    if [ -f "$MANIFEST" ] && python3 - "$MANIFEST" "$PACK" "$OVERLAY_FIELD" "$cur_ov" <<'PY' 2>/dev/null
import json, os, sys
m = json.load(open(sys.argv[1]))
oid = m.get("packs", {}).get(sys.argv[2], {}).get(sys.argv[3])
want = os.path.basename(m.get("files", {}).get(oid, {}).get("path", "")) if oid else ""
sys.exit(0 if not want or os.path.basename(sys.argv[4]) == want else 1)
PY
    then
      on_target=yes
    fi
  fi
  if [ "$on_target" = yes ]; then
    serve_if_complete
  # a switch with the patch already on disk: set or drop osmos.json's "overlay" (and link the patch where the installer
  # would) instead of the installer, whose derived-shard check hashes the whole pack (~147 GB, minutes) and ignores
  # --trust-size (libosmos 0.7.6 layout._derive). The patch itself is still checked against its pinned size and SHA-256.
  # shortcut: repeats layout.lay's overlay step; drop this once libosmos honors --trust-size for derived shards.
  elif python3 - "$CFG" "$MANIFEST" "$OSMOS_MODELS" "$PACK" "$OVERLAY_FIELD" "$WANT_OVERLAY" <<'PY'
import hashlib, json, os, sys
cfg_path, manifest, models, pack, field, want = sys.argv[1:]
cfg = json.load(open(cfg_path))
if want == "yes":
    m = json.load(open(manifest))
    oid = m["packs"][pack][field]
    e = m["files"][oid]
    dst = os.path.join(os.path.dirname(cfg_path), os.path.basename(e["path"]))
    # where the pack links it, else where the installer's fetcher keeps it (<models>/.hf/<org>--<repo>/<path>)
    src = next((p for p in (dst, os.path.join(models, ".hf", e["repo"].replace("/", "--"), e["path"]))
                if os.path.isfile(p) and os.path.getsize(p) == e["bytes"]), None)
    if not src:
        sys.exit(1)
    h = hashlib.sha256()
    with open(src, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    if h.hexdigest() != e["sha256"]:
        sys.exit(1)
    if os.path.realpath(src) != os.path.realpath(dst):
        if os.path.lexists(dst):
            os.remove(dst)
        os.symlink(os.path.realpath(src), dst)
    cfg["overlay"] = dst
else:
    cfg.pop("overlay", None)
tmp = cfg_path + ".new"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
os.replace(tmp, cfg_path)
PY
  then
    echo "osmos: switched to $OVERLAY_DESC (patch already on disk)" >&2
    serve_if_complete
  fi
  case "$PACK:$OVERLAY_FIELD" in
    nemochonk-flash:dense_q5k) patch_sz="10.3 GB" ;;
    nemochonk-flash:dense_q8)  patch_sz="15.9 GB" ;;
    nemochonk-nano*:dense_q5k) patch_sz="2.01 GB" ;;
    *:dense_q5k)               patch_sz="4.25 GB" ;;
    *:dense_q8)                patch_sz="3.10 GB" ;;
    *)                         patch_sz="0.6 GB" ;;
  esac
  echo "osmos: switching to $OVERLAY_DESC (the installer fetches the $patch_sz patch the first time)" >&2
else
  # preserve an existing --q5k-dense or --q8-dense overlay if a missing file forces a re-layout below
  cur_ov=$(print_weights)
  if [ "$cur_ov" != stock ]; then
    if pack_has_q5k && [[ "$cur_ov" != *q8* ]]; then
      WANT_OVERLAY=yes; OVERLAY_FLAG=--q5k-dense
    elif pack_has_q8; then
      WANT_OVERLAY=yes; OVERLAY_FLAG=--q8-dense
    fi
  fi
  serve_if_complete
fi
cd "$OSMOS_DIR" || exit 1
flags=(--models "$OSMOS_MODELS" --serve --port "$PORT")  # without --port the installer takes the first free one from 8091
[ "$WANT_OVERLAY" = yes ] && flags+=("$OVERLAY_FLAG")
i4_eff=$(int4_pref); [ -z "$i4_eff" ] && i4_eff=$(cfg_int4)
if [ "$i4_eff" = full ]; then
  flags+=(--int4)
elif [ "$i4_eff" = dense ]; then
  flags+=(--int4-dense)
elif [ -n "$(npu_flags)" ]; then
  flags+=(--npu)
fi
# --have the models tree so the disk preflight counts what is already on disk instead of the whole pack
watch_budget  # the installer execs osmos-api in this pid at budget auto: its sizing is remembered too
exec python3 tools/install/osmos_install.py "$PACK" "${flags[@]}" --trust-size --have "$OSMOS_MODELS"
