#!/usr/bin/env bash
# gufo (version: DEFAULT_VERSION below, pinned per user by scripts/upgrade-gufo.sh) serving Qwen3.8-Flash-Next, UD-Q4_K_XL unless the hardware pick says otherwise (0.12 dropped UD-IQ4_XS).
# One big engine at a time: STOP halogen first (docker rm -f the container) or
# the two engines fight over the same 109GB heap and device-lost follows.
# Spec decode: native MTP via the -shared- sidecar (the one gufo's docs name).
set -u
# default ~/models/qwen38-flash-next; a box that already keeps the files under ~/LLMBench/models (the author's layout) keeps using them
ENGINE_DIR=${ENGINE_DIR:-$([ -d "$HOME/LLMBench/models/qwen38-flash-next" ] && echo "$HOME/LLMBench/models/qwen38-flash-next" || echo "$HOME/models/qwen38-flash-next")}
# model family: GUFO_FAMILY, else the wizard's saved model answer (harness-model; qwen38-27b and qwen38-27b-q8 are the
# only other ones gufo loads). --print-model ignores the saved answer: its callers (download scripts, Strata install) ask about Flash-Next.
FAMILY="${GUFO_FAMILY:-}"
[ -z "$FAMILY" ] && [ "${1:-}" != --print-model ] && FAMILY=$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-model" 2>/dev/null)
if [ "$FAMILY" = qwen38-27b ] || [ "$FAMILY" = qwen38-27b-q8 ]; then
  # dense 27B (UD-Q4_K_XL or UD-Q8_K_XL, the two targets gufo's docs/models page names) + the DFlash2 draft and projector
  # both share; files from scripts/download-qwen38-27b.sh. The served name differs so tune results keep them apart.
  MDIR="${GUFO_27B_DIR:-$(dirname "$ENGINE_DIR")/qwen38-27b}"
  Q=Q4; [ "$FAMILY" = qwen38-27b-q8 ] && Q=Q8
  MODEL_REL=Qwen3.8-27B-UD-${Q}_K_XL.gguf; DRAFT=Qwen3.8-27B-DFlash2-Q4_K_M.gguf  # DRAFT: keep in step with G27_DRAFT in setup/harness.py
  # Q4 and Q8 both have an abliterated build: huihui-ai's UD-{Q}_K_XL (same layout and size as Unsloth's; same served name)
  WEIGHTS="${GUFO_WEIGHTS:-$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-weights" 2>/dev/null)}"
  [ "$WEIGHTS" = abliterated ] && MODEL_REL=Huihui-Qwen3.8-27B-abliterated-UD-${Q}_K_XL.gguf
  [ "${1:-}" = --print-model ] && { echo "$MDIR/$MODEL_REL"; exit 0; }
  for f in "$MODEL_REL" "$DRAFT"; do
    [ -f "$MDIR/$f" ] || { echo "gufo 27B file missing: $MDIR/$f - get it: scripts/download-qwen38-27b.sh" >&2; exit 1; }
  done
  NAME=qwen3.8-27b; [ "$Q" = Q8 ] && NAME=qwen3.8-27b-q8; SPEC=(--speculative dflash2 --dflash-model "/models/$DRAFT")
elif [ "$FAMILY" = qwen4-q4 ] || [ "$FAMILY" = qwen4 ]; then
  # Qwen4-35B-A3B (gufo 0.40.0+): Unsloth UD-Q4_K_XL (2 shards) + built-in blk.40 MTP head (82.1 t/s reported; or
  # GUFO_QWEN4_MTP_SIDECAR=1 for MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf, 75.9 t/s) + mmproj-BF16.gguf. Shares MDIR with strix-llama.cpp and Strata.
  MDIR="${GUFO_QWEN4_DIR:-$([ -d "$HOME/LLMBench/models/qwen4-35b-a3b" ] && echo "$HOME/LLMBench/models/qwen4-35b-a3b" || echo "$(dirname "$ENGINE_DIR")/qwen4-35b-a3b")}"
  MODEL_REL=UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
  if [ -z "${GUFO_QWEN4_DIR:-}" ] && [ ! -f "$MDIR/$MODEL_REL" ] && [ ! -f "$MDIR/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf" ]; then
    FOUND=$(python3 "$(cd "$(dirname "$0")" && pwd)/../setup/harness.py" find-gguf qwen4-q4 2>/dev/null)
    if [ -n "$FOUND" ] && [ -f "$FOUND" ]; then
      if [[ "$FOUND" == */models--*/snapshots/* ]]; then
        MDIR=${FOUND%%/snapshots/*}; MODEL_REL=${FOUND#"$MDIR"/}
      elif [ "$(basename "$(dirname "$FOUND")")" = UD-Q4_K_XL ]; then
        MDIR=$(dirname "$(dirname "$FOUND")"); MODEL_REL="UD-Q4_K_XL/$(basename "$FOUND")"
      else
        MDIR=$(dirname "$FOUND"); MODEL_REL=$(basename "$FOUND")
      fi
    fi
  fi
  [ -f "$MDIR/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf" ] && [ ! -f "$MDIR/$MODEL_REL" ] && MODEL_REL=Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf
  # abliterated (the saved weights answer; GUFO_WEIGHTS overrides): SC117's UD-Q4_K_XL beside the stock shards, same layout, MTP head
  # and projector (scripts/download-abliterated.sh gufo). --check and --install stay on the stock files: they come first either way.
  Q4_HINT="GUFO_FAMILY=qwen4-q4 $0 --install"
  if [ "${GUFO_WEIGHTS:-$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-weights" 2>/dev/null)}" = abliterated ] &&
     [ "${1:-}" != --check ] && [ "${1:-}" != --install ]; then
    MODEL_REL=${MODEL_REL/Qwen4-35B-A3B-UD-/Qwen4-35B-A3B-abliterated-UD-}
    Q4_HINT="scripts/download-abliterated.sh gufo   (or run stock: GUFO_WEIGHTS=stock $0)"
  fi
  [ "${1:-}" = --print-model ] && { echo "$MDIR/$MODEL_REL"; exit 0; }
  NAME=qwen4-q4; QWEN4=1; SPEC=()
elif [ "$FAMILY" = inkling2-mini ] || [ "$FAMILY" = deepseek-1214-gufo ] || [ "$FAMILY" = deepseek-1214-gufo-q2 ] || [ "$FAMILY" = deepseek-1214-gufo-q4 ] || [ "$FAMILY" = mistral-5-nano ] || [ "$FAMILY" = qwen4-q8 ]; then
  # gufo-managed models (`gufo model install <id>` fetches pinned, SHA-256 checked weights + sidecars into MDIR).
  MDIR="${GUFO_MODELS_DIR:-$(dirname "$ENGINE_DIR")/gufo-models}"
  case "$FAMILY" in
    inkling2-mini)        GUFO_ID=inkling-2-mini;             NAME=inkling-2-mini;             MANAGED_KIND=inkling ;;
    deepseek-1214-gufo)   GUFO_ID=deepseek41;                 NAME=deepseek41;                 MANAGED_KIND=deepseek ;;
    deepseek-1214-gufo-q2) GUFO_ID=deepseek41-q2;             NAME=deepseek41-q2;              MANAGED_KIND=deepseek ;;
    deepseek-1214-gufo-q4) GUFO_ID=deepseek41-q4;             NAME=deepseek41-q4;              MANAGED_KIND=deepseek ;;
    mistral-5-nano)       GUFO_ID=nemochonk-nano-95b-a7b-q4;  NAME=nemochonk-nano-95b-a7b-q4;  MANAGED_KIND=nemochonk ;;
    qwen4-q8)             GUFO_ID=qwen4-35b-a3b-q8;           NAME=qwen4-q8;                   MANAGED_KIND=qwen4q8 ;;
  esac
  MODEL_REL=$GUFO_ID; SPEC=(); GUFO_MANAGED=1
  [ "${1:-}" = --print-model ] && { echo "$MDIR"; exit 0; }
else
# default target: the wizard's saved answer (stock|abliterated); GUFO_WEIGHTS overrides it, GUFO_MODEL
# (relative to ENGINE_DIR, first shard) names any other file. docs/ENGINES.md#abliterated-models
WEIGHTS="${GUFO_WEIGHTS:-$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-weights" 2>/dev/null)}"
# stock quant: GUFO_QUANT, else the wizard's saved hardware pick (harness-quant), else UD-Q4_K_XL. Shard counts are
# Unsloth's (tests/test_harness.py checks them against config/profiles.json). gufo only qualifies UD-Q4_K_XL (the
# others are untested here); this harness wires Strata to UD-Q4_K_XL only, though Strata itself runs more Unsloth quants.
QUANT="${GUFO_QUANT:-$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-quant" 2>/dev/null)}"
QUANT=${QUANT:-UD-Q4_K_XL}
case "$QUANT" in
  UD-Q4_K_XL|UD-Q3_K_XL|UD-IQ3_XXS) N=4 ;; UD-Q5_K_XL) N=6 ;;
  *) echo "unknown GUFO_QUANT '$QUANT' (UD-Q4_K_XL, UD-Q3_K_XL, UD-IQ3_XXS, UD-Q5_K_XL)" >&2; exit 1 ;;
esac
DEF=$QUANT/Qwen3.8-Flash-Next-$QUANT-00001-of-0000$N.gguf
[ "$WEIGHTS" = abliterated ] && DEF=orca-uncensored/Qwen3.8-Flash-Next-Uncensored-Gufo-00001-of-00005.gguf
GUFO_MODEL=${GUFO_MODEL:-$DEF}
[ "${1:-}" = --print-model ] && { echo "$ENGINE_DIR/$GUFO_MODEL"; exit 0; }
# every shard, not just the first: shard 1 is tiny and lands first, and a missing later one fails the load in the container
SHARDS=("$GUFO_MODEL")
if [[ $GUFO_MODEL =~ -00001-of-0*([0-9]+)\.gguf$ ]]; then
  for i in $(seq 2 "${BASH_REMATCH[1]}"); do SHARDS+=("${GUFO_MODEL/-00001-of-/-$(printf %05d "$i")-of-}"); done
fi
for f in "${SHARDS[@]}"; do
  [ -f "$ENGINE_DIR/$f" ] && continue
  echo "gufo target missing: $ENGINE_DIR/$f" >&2
  if [ "$GUFO_MODEL" = "$DEF" ]; then
    if [ "$WEIGHTS" = abliterated ]; then echo "get it: scripts/download-abliterated.sh gufo   (or run stock: GUFO_WEIGHTS=stock $0)" >&2
    else echo "get it: scripts/download-stock.sh" >&2; fi
  fi
  exit 1
done
MTP=mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf  # without it gufo fails the load but never exits (port stays dark)
if [ ! -f "$ENGINE_DIR/$MTP" ]; then
  echo "gufo MTP head missing: $ENGINE_DIR/$MTP" >&2
  if [ "$WEIGHTS" = abliterated ]; then echo "get it: scripts/download-abliterated.sh gufo" >&2
  else echo "get it: hf download unsloth/Qwen3.8-Flash-Next-GGUF MTP/$MTP --local-dir $ENGINE_DIR && mv $ENGINE_DIR/MTP/$MTP $ENGINE_DIR/" >&2; fi
  exit 1
fi
MDIR=$ENGINE_DIR; MODEL_REL=$GUFO_MODEL; NAME=qwen3.8-flash-next; SPEC=(--speculative mtp --mtp-model "/models/$MTP")
fi
# pinned like halogen (0.12.0 measured in docs/ENGINES.md); scripts/upgrade-gufo.sh stores a newer validated pin in harness-pins, not here
DEFAULT_VERSION=0.45.0  # the tag the digest below was pulled as; ./harness update-check compares against it
DEFAULT_DIGEST=sha256:1a01863b63d4342e5c0f2ca0fc2be33e152421cee1f3f1ffc2b1a37603d25946
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../scripts/lib-pins.sh"
GUFO_IMAGE_SET=${GUFO_IMAGE:+1}
GUFO_IMAGE=${GUFO_IMAGE:-ghcr.io/gufo-org/toolboxes/gufo-runtime@$(pin_value GUFO_DIGEST "$DEFAULT_DIGEST")}
if [ "${GUFO_MANAGED:-}" = 1 ]; then
  gufo_in() { docker run --rm -i -u "$(id -u):$(id -g)" -v "$MDIR":/models -e GUFO_MODELS_DIR=/models "$GUFO_IMAGE" gufo "$@"; }
  if [ "${1:-}" = --check ]; then  # gufo's own list says whether every required and default file is in MDIR
    [ -d "$MDIR" ] && gufo_in model list --json 2>/dev/null | python3 -c 'import json,sys
want = sys.argv[1]
m = next((m for m in json.load(sys.stdin)["models"] if m["id"] == want), None)
sys.exit(0 if m and all(c["installed"] for c in m["components"] if c["install"] in ("required", "default")) else 1)' "$GUFO_ID" && exit 0
    echo "gufo's $GUFO_ID is not (all) in $MDIR - get it: GUFO_FAMILY=$FAMILY $0 --install" >&2; exit 1
  fi
  [ "${1:-}" = --install ] && {
    V=$(pin_value GUFO_VERSION "$DEFAULT_VERSION"); NEED=$(python3 "$(dirname "$0")/../setup/harness.py" model-info "$FAMILY" gufo_min 2>/dev/null)
    if [ -z "${GUFO_IMAGE_SET:-}" ] && [ -n "$NEED" ] && [ "$(printf '%s\n%s\n' "$NEED" "$V" | sort -V | head -1)" != "$NEED" ]; then
      echo "gufo $V cannot load $FAMILY: it needs gufo $NEED or newer - scripts/upgrade-gufo.sh" >&2; exit 1
    fi
    mkdir -p "$MDIR" && gufo_in model install "$GUFO_ID"; exit
  }
  # discover sidecars (drafter + vision projector) installed by `gufo model install` under MDIR/$GUFO_ID
  find_gufo_sidecar() {
    local sub="$MDIR/$GUFO_ID" f
    [ -d "$sub" ] || return 1
    f=$(find "$sub" -maxdepth 2 -type f -iname "$1" 2>/dev/null | head -n1)
    [ -n "$f" ] && echo "/models/${f#"$MDIR"/}"
  }
  case "$MANAGED_KIND" in
    deepseek)
      SPEC+=(--stream-experts --expert-cache-bytes "${GUFO_EXPERT_CACHE_BYTES:-98784247808}")
      DSPARK_PATH=$(find_gufo_sidecar '*dspark*.gguf' || true)
      [ -n "$DSPARK_PATH" ] && SPEC+=(--speculative dspark --dspark-model "$DSPARK_PATH")
      MMPROJ_PATH=$(find_gufo_sidecar 'mmproj*.gguf' || true)
      [ -n "$MMPROJ_PATH" ] && SPEC+=(--mmproj "$MMPROJ_PATH") ;;
    nemochonk)
      MTP_PATH=$(find_gufo_sidecar '*mtp*.gguf' || true)
      [ -n "$MTP_PATH" ] && SPEC+=(--speculative mtp --mtp-model "$MTP_PATH")
      MMPROJ_PATH=$(find_gufo_sidecar 'mmproj*.gguf' || true)
      [ -n "$MMPROJ_PATH" ] && SPEC+=(--mmproj "$MMPROJ_PATH") ;;
    qwen4q8)
      DF_PATH=$(find_gufo_sidecar '*dflash*.gguf' || true)
      [ -n "$DF_PATH" ] && SPEC+=(--speculative dflash2 --dflash-model "$DF_PATH")
      MMPROJ_PATH=$(find_gufo_sidecar 'mmproj*.gguf' || true)
      [ -n "$MMPROJ_PATH" ] && SPEC+=(--mmproj "$MMPROJ_PATH") ;;
  esac
elif [ "${QWEN4:-}" = 1 ]; then
  # 2026-12-07: Qwen's updated MTP (shard 1 blk.40 + sidecar). Older copies: unsloth's MTP/graft_mtp.py patches shard 1 in place
  Q4_REPO=unsloth/Qwen4-35B-A3B-GGUF Q4_REV=252c8a4e6592fd0e6e9a603f0230eb55eddcbe5c
  if [ "${1:-}" = --install ]; then
    . "$(dirname "$0")/../scripts/lib-hf.sh"
    hf_bin || exit 1
    mkdir -p "$MDIR"
    # named files, one call: hf's workers fetch the shards side by side (--include takes one pattern per flag: a list after one
    # --include turned into file names and dropped the shards). The ~2 GB MTP sidecar only when gufo is told to use it.
    Q4_FILES=(UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf mmproj-BF16.gguf)
    [ "${GUFO_QWEN4_MTP_SIDECAR:-0}" = 1 ] && Q4_FILES+=(MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf)
    hf_dl "$Q4_REPO" "${Q4_FILES[@]}" --revision "$Q4_REV" --local-dir "$MDIR" || exit 1
    hf_verify "$Q4_REPO" "$Q4_REV" "$MDIR" --require "${Q4_FILES[@]}" || exit 1
    exit 0
  fi
  SHARD2=${MODEL_REL/-00001-of-/-00002-of-}
  for f in "$MODEL_REL" "$SHARD2"; do
    [ -f "$MDIR/$f" ] || { echo "gufo Qwen4 target missing: $MDIR/$f - get it: $Q4_HINT" >&2; exit 1; }
  done
  SPEC=(--speculative mtp)
  if [ "${GUFO_QWEN4_MTP_SIDECAR:-0}" = 1 ]; then
    MTP_REL=
    for f in MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf mtp-Qwen4-35B-A3B-Q8_0.gguf; do
      [ -f "$MDIR/$f" ] && { MTP_REL=$f; break; }
    done
    [ -n "$MTP_REL" ] || { echo "gufo Qwen4 MTP sidecar missing in $MDIR - get it: GUFO_FAMILY=qwen4-q4 $0 --install" >&2; exit 1; }
    SPEC+=(--mtp-model "/models/$MTP_REL")
  fi
  if [ "${QWEN4_MMPROJ:-1}" = 1 ]; then
    MMPROJ_REL=
    for f in mmproj-BF16.gguf UD-Q4_K_XL/mmproj-BF16.gguf; do
      [ -f "$MDIR/$f" ] && { MMPROJ_REL=$f; break; }
    done
    [ -n "$MMPROJ_REL" ] || { echo "gufo Qwen4 vision projector missing: $MDIR/mmproj-BF16.gguf (QWEN4_MMPROJ=0 disables) - get it: GUFO_FAMILY=qwen4-q4 $0 --install" >&2; exit 1; }
    SPEC+=(--mmproj "/models/$MMPROJ_REL")
  fi
fi
[ "${1:-}" = --check ] && exit 0  # upgrade-gufo.sh's preflight: every file above is on disk (each missing one exits 1, named)
if [ "${GUFO_MANAGED:-}" = 1 ] || [ "${QWEN4:-}" = 1 ]; then
  MIN_ID=$FAMILY; [ "$MIN_ID" = qwen4 ] && MIN_ID=qwen4-q4
  # the pinned gufo, unless GUFO_IMAGE names another one (upgrade-gufo.sh trying a newer tag)
  V=$(pin_value GUFO_VERSION "$DEFAULT_VERSION"); NEED=$(python3 "$(dirname "$0")/../setup/harness.py" model-info "$MIN_ID" gufo_min 2>/dev/null)
  if [ -z "${GUFO_IMAGE_SET:-}" ] && [ -n "$NEED" ] && [ "$(printf '%s\n%s\n' "$NEED" "$V" | sort -V | head -1)" != "$NEED" ]; then
    echo "gufo $V cannot load $MIN_ID: it needs gufo $NEED or newer - scripts/upgrade-gufo.sh" >&2; exit 1
  fi
fi
# pre-flight: gufo at 65k has never wedged, but at large ctx the same allocator
# physics as halogen applies. recover mild fragmentation, fail fast otherwise.
# ctx: GUFO_CTX, else what this hardware's spare memory buys for the quant (config/profiles.json ctx_tiers; 262144 = the model's
# maximum, measured on the 124 GB box with UD-Q4_K_XL x 2 sessions), else 262144 (27B: its KV is f16 but llama.cpp runs it at 262144 here)
if [ "${MANAGED_KIND:-}" = inkling ]; then DEFCTX=1048576  # the model's native window; gufo maps its state only as a conversation grows
elif [ -n "${GUFO_CTX:-}" ] || [ "${NAME#qwen3.8-27b}" != "$NAME" ] || [ "${QWEN4:-}" = 1 ] || [ "${GUFO_MANAGED:-}" = 1 ]; then DEFCTX=262144
else DEFCTX=$(python3 "$(dirname "$0")/../setup/harness.py" ctx-info "$([ "$WEIGHTS" = abliterated ] && echo UD-Q4_K_XL || echo "$QUANT")" 2>/dev/null || echo 262144); fi
CTX="${GUFO_CTX:-$DEFCTX}"
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../scripts/lib-docker.sh"  # contig_units, as start-halogen.sh checks it
O9=$(contig_units)
if [ "$CTX" -gt 65536 ] && [ -n "$O9" ] && [ "$O9" -lt "$MIN_UNITS" ]; then
  compact_memory
  sleep 5; O9=$(contig_units)
  if [ -z "$O9" ] || [ "$O9" -lt "$MIN_UNITS" ]; then
    echo "contiguous units = ${O9:-?} <$MIN_UNITS: large-ctx gufo would likely wedge. fix: sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches; echo 1 > /proc/sys/vm/compact_memory' (or reboot)." >&2
    exit 1
  fi
fi
# sessions: GUFO_SESSIONS, else 1 for streamed DeepSeek, 4 for Qwen4 on >=96 GiB RAM+carve-out (each session reserves KV), else 2
MEM_GIB=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hw; print(hw.mem_gb(hw.hardware()))' "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../setup" 2>/dev/null || awk '/MemTotal:/ {print int($2/1048576)}' /proc/meminfo 2>/dev/null || echo 0)
DEF_SESS=2
[ "${MANAGED_KIND:-}" = deepseek ] && DEF_SESS=1
[ "${QWEN4:-}" = 1 ] && [ "${MEM_GIB:-0}" -ge 96 ] && DEF_SESS=4
SESSIONS="${GUFO_SESSIONS:-$DEF_SESS}"
PORT=${GUFO_PORT:-8080}  # not plain PORT: an exported PORT=3000 from web work would move gufo off the port the harness waits on
RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
exec docker run --rm -i \
  --device /dev/kfd --device /dev/dri \
  --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
  --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
  -v "$MDIR":/models:ro ${GUFO_MANAGED:+-e GUFO_MODELS_DIR=/models} \
  -p 127.0.0.1:$PORT:$PORT \
  "$GUFO_IMAGE" \
  gufo serve llm \
    -m "$([ "${GUFO_MANAGED:-}" = 1 ] || echo /models/)$MODEL_REL" \
    --served-model-name "$NAME" \
    "${SPEC[@]}" \
    --think auto \
    -c "$CTX" -j "$SESSIONS" \
    --log-progress \
    -i 0.0.0.0 -p $PORT
