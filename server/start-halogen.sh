#!/usr/bin/env bash
# halogen launcher (static, self-contained). installed by setup.sh; runs standalone.
#
# context: DEFAULT IS FULL 262144 x 4 slots (halogen native max). pre-flight gate
# recovers fragmented allocators or falls back to 65k - never wedges silently.
# small-context day: HALOGEN_CTX=65536 HALOGEN_KV_SLOTS=2
# offline contract: no HALOGEN_DOWNLOAD, NPU models from /models/npu/ - zero network.
set -u
CTX="${HALOGEN_CTX:-262144}"
SLOTS="${HALOGEN_KV_SLOTS:-4}"
# PINNED image tag: upgrades are deliberate - change the pin, restart, run the
# post-upgrade checks (see README "Upgrading halogen"). Floating :latest runs
# untested behavior against a harness validated on specific versions.
DEFAULT_TAG=0.19.1
# tags can be re-pushed; the digest is the real pin. HALOGEN_IMAGE_DIGEST= (empty) runs the bare tag
# (upgrade-halogen.sh does that to test a new tag, then stores the new pin in harness-pins, not in this file)
DEFAULT_DIGEST=sha256:7ab5c3dfd77acb2387603f1807069cac3494e678f413c0670745ba2df74c0f0e
QWEN4_DEFAULT_TAG=0.24.2
QWEN4_DEFAULT_DIGEST=sha256:5ae3e6ddc246bc04defd8dd66355b4efb27ad9f33f4a71b79fa793316bf1250c
SCRIPT_DIR=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$SCRIPT_DIR/../scripts/lib-pins.sh"
IMAGE_TAG="${HALOGEN_IMAGE_TAG:-$(pin_value HALOGEN_IMAGE_TAG "$DEFAULT_TAG")}"
IMAGE_DIGEST="${HALOGEN_IMAGE_DIGEST-$(pin_value HALOGEN_IMAGE_DIGEST "$DEFAULT_DIGEST")}"
IMAGE="ghcr.io/peonist-ai/halogen-flash-server:${IMAGE_TAG}${IMAGE_DIGEST:+@$IMAGE_DIGEST}"

AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
# ./harness config -> vision: "0" leaves the vision tower out (frees ~0.9 GB); VISION=0/1 overrides
VISION_PREF=$([ "$(cat "$AGENT_DIR/harness-vision" 2>/dev/null)" = 0 ] && echo 0 || echo 1)
HAL_FAM=${HALOGEN_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}
. "$SCRIPT_DIR/../scripts/lib-docker.sh"
# already up: follow it instead of failing on the port. On Flash-Next's path the memory it holds would also fail the
# contiguous-memory check, which writes 65k into pi's settings
follow_running() {
  local id; id=$(container_ids 8731 halogen | head -1)
  [ -n "$id" ] || return 0
  echo "  halogen is already running (container $id): following its log; stop it with docker stop $id"
  exec docker logs -f "$id"
}

# Every model but Flash-Next, when it is the saved one: GPU only (no NPU models) with its own files; the case says what differs.
# Only a start and these flags: --print-stock and the rest keep answering about Flash-Next's files (setup.sh, upgrades)
own_model() {
  [ -z "${HALOGEN_CHECKPOINT:-}" ] || return 1
  case "$1" in ""|--print-image|--print-ckpt|--check|--install) ;; *) return 1 ;; esac
  case "$HAL_FAM" in flint-q4|inkling2-mini|qwen38-27b|qwen4-q4|qwen4-ht5) ;; *) return 1 ;; esac
}
if own_model "${1:-}"; then
  HUB=ghcr.io/peonist-ai/halogen-flash-server
  MROOT=${HALOGEN_MODELS:-$(cat "$AGENT_DIR/harness-models-dir" 2>/dev/null || echo "$HOME/models")}
  VISION="${VISION:-$VISION_PREF}"
  # 27B and Qwen4 share the main image, whose pin upgrade-halogen.sh moves
  OWN_TAG="${HALOGEN_IMAGE_TAG:-$(pin_value HALOGEN_QWEN4_TAG "$QWEN4_DEFAULT_TAG")}"
  OWN_DIGEST="${HALOGEN_IMAGE_DIGEST-$(pin_value HALOGEN_QWEN4_DIGEST "$QWEN4_DEFAULT_DIGEST")}"
  OWN_IMAGE="$HUB:$OWN_TAG${OWN_DIGEST:+@$OWN_DIGEST}"
  # FILES: what --check and --install want; MAIN: what a start cannot do without; EYES: the vision tower
  PREVIEW='' EYES='' TOKENIZER=tokenizer/ MOUNT=/models:ro OENV=() ABL=()
  case "$HAL_FAM" in
    flint-q4)  # Flint 1.1 40B A2.5B (docs/flint-preview.md): text only. Wired from halogen's docs, not run here yet
      LABEL=Flint GB=25 PREVIEW=1 TOKENIZER='' OWN_IMAGE=$HUB:0.21.0-flint-preview@sha256:51d0bc7e89870d1053f79f26bac22ffb56fd24296817332be2b791abbe4ae6eb
      HREPO=RecursiveSI/flint-v1.1-int4 HREV=9f9dcd02462e03e17d9a6c6ecee4885fde852697
      DIR=${HALOGEN_FLINT_DIR:-$MROOT/flint-v1.1-int4}; CKPT=$DIR; MOUNT=/models/flint-v1.1-int4
      FILES=(model-0000{0..4}.safetensors); MAIN=("${FILES[@]}")
      OENV=(-e HALOGEN_SERVE_MODEL=flint -e HALOGEN_MODEL_ID=halogen-flint) ;;
    inkling2-mini)  # docs/inkling-preview.md: 1M ctx + vision + MTP
      LABEL=Inkling GB=19 PREVIEW=1 OWN_IMAGE=$HUB:0.20.7-inkling-preview@sha256:89fea1e250f06aea605850f8dec2d8673c15e89fb5dc1c2000a70487246c2ea1
      HREPO=peonist-ai/halogen-inkling-2-mini HREV=f9f58b0a1b9bf422bd644812f40b68d2379c7cdc
      DIR=${HALOGEN_INKLING_DIR:-$MROOT/halogen-inkling-2-mini}; CKPT=$DIR/inkling2-mini.hgn
      FILES=(inkling2-mini.hgn inkling2-mini-mtp.hgn inkling2-mini-mtp-vmap.bin); MAIN=("${FILES[0]}"); EYES=inkling2-mini-vision.hgn ;;
    qwen38-27b)  # ht4 + vision (docs/qwen3.8-27b.md)
      LABEL=Qwen3.8-27B GB=15 HREPO=peonist-ai/halogen-qwen3.8-27b-ht4 HREV="${HALOGEN_27B_REV:-d6e32aed641342ccea1a269501dc3323d9d3e474}"
      DIR=${HALOGEN_27B_DIR:-$MROOT/halogen-qwen3.8-27b-ht4}; CKPT=$DIR/qwen38-27b-ht4.hgn
      FILES=(qwen38-27b-ht4.hgn); MAIN=("${FILES[0]}"); EYES=qwen38-27b-vision.hgn
      OENV=(-e HALOGEN_CHECKPOINT=/models/qwen38-27b-ht4.hgn) ;;
    qwen4-q4)  # ht4 + vision + drafter-v2 + dflash2-ht5-mixed block drafter; missing sidecars: --install fetches only them (510 + 305 MB)
      LABEL=Qwen4 GB=40 HREPO=peonist-ai/halogen-qwen4-35b-a3b-ht4 HREV="${HALOGEN_QWEN4_REV:-838adfc6ccda3718b028f827de1b190818eecf64}"
      DIR=${HALOGEN_QWEN4_DIR:-$MROOT/halogen-qwen4-35b-a3b-ht4}; CKPT=$DIR/qwen4-35b-a3b-ht4.hgn
      FILES=(qwen4-35b-a3b-ht4.hgn qwen4-35b-a3b-ht4-ngram.hgn qwen4-35b-a3b-drafter-v2.hgn qwen4-35b-a3b-dflash2-ht5-mixed.hgn)
      MAIN=("${FILES[0]}"); EYES=qwen4-35b-a3b-vision.hgn
      OENV=(-e HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht4.hgn)
      # abliterated (the saved weights answer; HALOGEN_WEIGHTS overrides): Quat3rnion's ht4 + its n-gram table and drafter beside
      # the stock files (scripts/download-abliterated.sh halogen), stock tokenizer. Text only: the pack has no vision tower.
      # --check and --install stay on the stock files: they come first either way. Served under the stock id, so pi's provider works unchanged
      if [ "${HALOGEN_WEIGHTS:-$(cat "$AGENT_DIR/harness-weights" 2>/dev/null)}" = abliterated ]; then
        CKPT=$DIR/qwen4-35b-a3b-ht4-abliterated.hgn
        ABL=(qwen4-35b-a3b-ht4-abliterated.hgn qwen4-35b-a3b-iq4nl-ngram.hgn qwen4-35b-a3b-abliterated-drafter-v1.hgn)
        OENV=(-e HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht4-abliterated.hgn -e HALOGEN_NGRAM_TABLE=/models/qwen4-35b-a3b-iq4nl-ngram.hgn
              -e HALOGEN_CK_OVERLAY=/models/qwen4-35b-a3b-abliterated-drafter-v1.hgn -e HALOGEN_TOKENIZER=/models/tokenizer
              -e HALOGEN_MODEL_ID=halogen-qwen4-35b-a3b)
      fi ;;
    qwen4-ht5)  # 5-bit trellis quant + vision + dflash2-ht5-mixed block drafter (default) + drafter-v2 (HALOGEN_DRAFTER=mtp)
      LABEL=Qwen4-ht5 GB=46 HREPO=peonist-ai/halogen-qwen4-35b-a3b-ht5 HREV="${HALOGEN_QWEN4_HT5_REV:-ccb62a81132e05aa158b0a1741265a1533b3157d}"
      DIR=${HALOGEN_QWEN4_HT5_DIR:-$MROOT/halogen-qwen4-35b-a3b-ht5}; CKPT=$DIR/qwen4-35b-a3b-ht5.hgn
      FILES=(qwen4-35b-a3b-ht5.hgn qwen4-35b-a3b-ht4-ngram.hgn qwen4-35b-a3b-drafter-v2.hgn qwen4-35b-a3b-dflash2-ht5-mixed.hgn)
      MAIN=("${FILES[0]}"); EYES=qwen4-35b-a3b-vision.hgn
      OENV=(-e HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht5.hgn -e HALOGEN_MODEL_ID=halogen-qwen4-35b-a3b-ht5) ;;
  esac
  case "${1:-}" in
    --print-image) echo "$OWN_IMAGE"; exit 0 ;;
    --print-ckpt) echo "$CKPT"; exit 0 ;;
    --check)
      [ "$VISION" = 1 ] && [ -n "$EYES" ] && FILES+=("$EYES")
      for f in "${FILES[@]}"; do [ -f "$DIR/$f" ] || { echo "$DIR/$f"; exit 1; }; done
      exit 0 ;;
    --install)
      . "$SCRIPT_DIR/../scripts/lib-hf.sh"
      hf_bin || exit 1
      hf_dl "$HREPO" --revision "$HREV" --local-dir "$DIR" || exit $?
      hf_verify "$HREPO" "$HREV" "$DIR" --require "${FILES[@]}" $TOKENIZER
      exit $? ;;
  esac
  # upgrade-halogen.sh tries a new tag through HALOGEN_IMAGE_TAG: that check means nothing on a preview image
  [ -n "$PREVIEW" ] && [ -n "${HALOGEN_IMAGE_TAG:-}" ] && { echo "halogen serves $LABEL's preview image: upgrade halogen with Flash-Next or Qwen4 as the saved model" >&2; exit 1; }
  for f in "${MAIN[@]}"; do
    [ -f "$DIR/$f" ] || { echo "$LABEL weights are not in $DIR ($f) - get them: $0 --install (~$GB GB)" >&2; exit 1; }
  done
  for f in "${ABL[@]}"; do
    VISION=0
    [ -f "$DIR/$f" ] || { echo "abliterated $LABEL file missing: $DIR/$f - get it: scripts/download-abliterated.sh halogen   (or run stock: HALOGEN_WEIGHTS=stock $0)" >&2; exit 1; }
  done
  follow_running
  [ "$VISION" = 1 ] && [ -n "$EYES" ] && [ -f "$DIR/$EYES" ] && OENV+=(-e HALOGEN_VISION_TOWER=1)
  if [ "$HAL_FAM" = qwen4-q4 ] || [ "$HAL_FAM" = qwen4-ht5 ]; then
    [ -n "${HALOGEN_DRAFTER:-}" ] && OENV+=(-e HALOGEN_DRAFTER="$HALOGEN_DRAFTER")
    [ -n "${HALOGEN_DF2_FILE:-}" ] && OENV+=(-e HALOGEN_DF2_FILE="$HALOGEN_DF2_FILE")
    # 0.24.2 concurrency mode defaults to 8 streams (drafts up to 64 via HALOGEN_KV_SLOTS) over one pooled KV; cap at 4 on <96 GB hosts
    MEM_GIB=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hw; print(hw.mem_gb(hw.hardware()))' "$SCRIPT_DIR/../setup" 2>/dev/null || awk '/MemTotal:/ {print int($2/1048576)}' /proc/meminfo 2>/dev/null || echo 0)
    SLOTS="${HALOGEN_KV_SLOTS:-$([ "${MEM_GIB:-0}" -ge 96 ] && echo 8 || echo 4)}"
  fi
  [ -n "$PREVIEW" ] || OENV+=(-e HALOGEN_CTX="$CTX" -e HALOGEN_KV_SLOTS="$SLOTS")
  RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
  exec docker run --rm -i --device /dev/kfd --device /dev/dri \
    --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
    --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
    "${OENV[@]}" -v "$DIR":$MOUNT -p 127.0.0.1:8731:8731 "$OWN_IMAGE"
fi
# a flag this path has no answer for must not fall through to a start (the wizard runs them with output captured)
case "${1:-}" in ""|--print-image|--print-stock|--print-ckpt) ;; *)
  echo "start-halogen.sh: $1 only applies with Flint or Qwen4 saved and no HALOGEN_CHECKPOINT" >&2; exit 2 ;; esac
[ "${1:-}" = --print-image ] && { echo "$IMAGE"; exit 0; }

# locate the stock v2 checkpoint (exclude ngram/vision/mtp/w4b sidecars); its folder also holds
# the tokenizer, vision tower, n-gram table, MTP head and npu/ that every checkpoint here uses
# ~/models/*/ covers scripts/download-halogen.sh's ~/models/halogen-qwen3.8-flash-next
# HALOGEN_MODELS (or the folder download-halogen.sh was told to use, remembered in harness-models-dir) comes first
MODELS_DIR="${HALOGEN_MODELS:-$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-models-dir" 2>/dev/null)}"
STOCK=$(ls -1U ${MODELS_DIR:+"$MODELS_DIR"/*.hgn "$MODELS_DIR"/*/*.hgn} "$PWD"/*.hgn /models/*.hgn "$HOME"/models/*.hgn "$HOME"/models/*/*.hgn "$HOME"/Downloads/*.hgn \
  "${LLMBENCH:-$HOME/LLMBench}"/models/*/*.hgn 2>/dev/null \
  | grep -v 'ngram\|vision\|mtp\|w4b' | grep 'v2\.hgn' | head -1)  # -U: the order above, not ls's sorted one
[ "${1:-}" = --print-stock ] && { echo "$STOCK"; exit 0; }
# default weights: the wizard's saved answer (stock|abliterated); HALOGEN_WEIGHTS overrides it.
# the abliterated .hgn sits beside the stock one (scripts/download-abliterated.sh halogen puts it there)
WEIGHTS="${HALOGEN_WEIGHTS:-$(cat "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-weights" 2>/dev/null)}"
DEF=$STOCK
[ "$WEIGHTS" = abliterated ] && DEF=$(dirname "${STOCK:-$HOME/models/halogen-qwen3.8-flash-next/x}")/qwen38-flash-next-v2-abliterated.hgn
# HALOGEN_CHECKPOINT: any other main checkpoint, e.g. a GGUF (docs/ENGINES.md#abliterated-models)
CKPT="${HALOGEN_CHECKPOINT:-$DEF}"
# the one checkpoint search: setup.sh and upgrade-halogen.sh ask here instead of copying it
[ "${1:-}" = --print-ckpt ] && { echo "$CKPT"; exit 0; }
if [ -n "$CKPT" ] && [ ! -f "$CKPT" ] && [ "$CKPT" = "$DEF" ] && [ "$WEIGHTS" = abliterated ]; then
  echo "abliterated checkpoint missing: $CKPT" >&2
  echo "get it: scripts/download-abliterated.sh halogen   (or run stock: HALOGEN_WEIGHTS=stock $0)" >&2
  exit 1
fi
if [ -z "$CKPT" ] || [ ! -f "$CKPT" ]; then
  echo "no main checkpoint found (looked in ., /models, ~/models, ~/Downloads, LLMBench/models)" >&2
  echo "pass one: HALOGEN_CHECKPOINT=/path/qwen38-flash-next-v2.hgn $0" >&2
  exit 1
fi
C=$(dirname "$CKPT")
W=$(dirname "${STOCK:-$CKPT}")  # mounted at /models: tokenizer, vision, ngram, mtp head, npu/
ALT=()  # extra mounts/env for a checkpoint that is not the stock v2 in $W
[ "$C" != "$W" ] && ALT+=(-v "$C":/ckpt:ro)
CK_IN=$([ "$C" = "$W" ] && echo /models || echo /ckpt)/$(basename "$CKPT")
case "$CKPT" in
  *.gguf)
    # a GGUF carries no head this engine runs: it needs halogen's own (1.4 GiB, same repo as v2)
    if [ ! -f "$W/qwen38-flash-next-mtp.hgn" ]; then
      echo "GGUF checkpoint needs $W/qwen38-flash-next-mtp.hgn:" >&2
      echo "  hf download peonist-ai/halogen-qwen3.8-flash-next qwen38-flash-next-mtp.hgn --local-dir $W" >&2
      exit 1
    fi
    ALT+=(-e HALOGEN_MTP_HEAD=/models/qwen38-flash-next-mtp.hgn -e HALOGEN_TOKENIZER=/models/tokenizer)
    # shortcut: K-quant GGUFs return empty replies on overlapping requests (halogen #172, open as of
    # 0.18.23), so one slot; drop this when the halogen changelog closes #172
    if [ "$SLOTS" != 1 ]; then echo "GGUF checkpoint: HALOGEN_KV_SLOTS $SLOTS -> 1 (halogen #172)"; SLOTS=1; fi ;;
  *)
    # a non-stock .hgn (the abliterated v2) does not find the stock n-gram table by name
    [ "$CKPT" != "$STOCK" ] && [ -f "$W/qwen38-flash-next-ngram.hgn" ] \
      && ALT+=(-e HALOGEN_NGRAM_TABLE=/models/qwen38-flash-next-ngram.hgn -e HALOGEN_TOKENIZER=/models/tokenizer) ;;
esac
# any other checkpoint answers under the stock id, so pi's halogen provider works unchanged
[ "$CKPT" != "$STOCK" ] && ALT+=(-e HALOGEN_MODEL_ID=halogen-qwen3.8-flash-next)
# vision tower is enabled by default (HALOGEN_VISION_TOWER=1; file must sit beside the stock checkpoint)
VISION="${VISION:-$VISION_PREF}"
if [ "$VISION" = 1 ] && [ ! -f "$W/qwen38-flash-next-vision.hgn" ]; then
  echo "vision tower missing: $W/qwen38-flash-next-vision.hgn" >&2
  echo "download it from huggingface.co/peonist-ai/halogen-qwen3.8-flash-next (0.9 GB)," >&2
  echo "or launch with VISION=0 to run text-only" >&2
  exit 1
fi

follow_running

# pre-flight: contiguous memory (lib-docker.sh contig_units)
if [ "$CTX" -gt 65536 ]; then
  U=$(contig_units)
  if [ -n "$U" ] && [ "$U" -lt "$MIN_UNITS" ]; then
    echo "contiguous units = $U (<$MIN_UNITS): attempting recovery..."
    python3 - "$W" <<'PY' 2>/dev/null || true
import os, sys
for dirpath, _, files in os.walk(sys.argv[1]):
    for f in files:
        try:
            fd = os.open(os.path.join(dirpath, f), os.O_RDONLY)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            os.close(fd)
        except OSError: pass
os.sync()
PY
    sleep 2; U=$(contig_units)
    if [ -n "$U" ] && [ "$U" -lt "$MIN_UNITS" ]; then
      compact_memory
      sleep 5; U=$(contig_units)
    fi
    if [ -z "$U" ] || [ "$U" -lt "$MIN_UNITS" ]; then
      echo "contiguous units = ${U:-?} (<$MIN_UNITS) after recovery: 262k would wedge. FALLING BACK to 65k/2-slot." >&2
      echo "for 262k later: reboot fresh, or sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches; echo 1 > /proc/sys/vm/compact_memory'" >&2
      CTX=65536; [ "$SLOTS" -gt 2 ] && SLOTS=2  # never more: a GGUF checkpoint stays on 1 (above)
    else
      echo "contiguous units recovered to $U - proceeding at 262k"
    fi
  else
    echo "contiguous units = ${U:-?} - proceeding at ctx=$CTX"
  fi
fi

# keep pi honest: sync contextWindow + compaction reserve to the window we actually serve
python3 - "$CTX" "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../setup" <<'PY' || true
import json, os, sys
ctx = int(sys.argv[1])
sys.path.insert(0, sys.argv[2]); import jsonio, hw  # jsonio: atomic, keeps a 0600 models.json at 0600
base = os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(os.environ.get("PI_HOME") or os.path.expanduser("~/.pi"), "agent")
mp = os.path.join(base, "models.json")
try:
    m = json.load(open(mp))
    for mod in m.get("providers", {}).get("halogen", {}).get("models", []):
        if mod.get("id") == "halogen-qwen3.8-flash-next":
            mod["contextWindow"] = ctx
            jsonio.put(mp, m, 1)
            print(f"models.json: halogen contextWindow -> {ctx}")
    sp = os.path.join(os.path.dirname(mp), "settings.json")
    s = json.load(open(sp))
    comp = s.setdefault("compaction", {})
    # only overwrite a reserve we own; a /tune compactAt survives a restart. Same rule as sync_ctx/apply(): hw reads
    # the marker harness-profile.json remembers, so a stale value from another window moves and a /tune value stays
    if hw.reserve_is_ours(comp.get("reserveTokens"), ctx, (hw.common.active() or {}).get("reserveTokens")) and comp.get("reserveTokens") != hw.reserve_for(ctx):
        comp["reserveTokens"] = hw.reserve_for(ctx)
        jsonio.put(sp, s, 2)
        pp = os.path.join(os.path.dirname(mp), "harness-profile.json")
        if os.path.exists(pp):
            p = json.load(open(pp))
            p["reserveTokens"] = comp["reserveTokens"]
            jsonio.put(pp, p, 2)
except FileNotFoundError:
    pass  # no pi wiring (--no-pi) or not set up yet: nothing to sync
except (OSError, ValueError) as e:
    print(f"! could not sync contextWindow/compaction to {ctx}: {e}", file=sys.stderr)
PY

# docker would create a missing mount source as a root-owned directory; fail with the fix instead
XRT_LIB=${HALOGEN_XRT_LIB:-/usr/lib}
for f in libxrt_coreutil.so.2 libxrt_core.so.2 libxrt_driver_xdna.so.2; do
  [ -e "$XRT_LIB/$f" ] || { echo "$XRT_LIB/$f is missing - install the XRT runtime (xrt / xrt-plugin-amdxdna) first" >&2; exit 1; }
done
# the plugin is built against one xrt: after an xrt-only update it cannot load and the NPU engine dies with "No such device" after the image is up
if [ -s "$XRT_LIB/libxrt_driver_xdna.so.2" ] && command -v ldd >/dev/null 2>&1 && BAD=$(ldd -r "$XRT_LIB/libxrt_driver_xdna.so.2" 2>&1 | grep -m1 'undefined symbol'); then
  echo "xrt-plugin-amdxdna does not match the installed xrt ($BAD) - update or rebuild xrt and xrt-plugin-amdxdna together, then start halogen again" >&2; exit 1
fi
RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
# reranker dropped from the default NPU set (v1.2): nothing calls /v1/rerank since search moved
# to semble (0 calls in harness-events.jsonl) and it is never loaded on demand either - 821 MB
exec docker run --rm -i \
  --device /dev/accel/accel0 --device /dev/kfd --device /dev/dri \
  -v /sys:/host/sys \
  -v "$XRT_LIB/libxrt_coreutil.so.2:/opt/xilinx/xrt/lib/libxrt_coreutil.so.2:ro" \
  -v "$XRT_LIB/libxrt_core.so.2:/opt/xilinx/xrt/lib/libxrt_core.so.2:ro" \
  -v "$XRT_LIB/libxrt_driver_xdna.so.2:/opt/xilinx/xrt/lib/libxrt_driver_xdna.so.2:ro" \
  -v "$XRT_LIB/libxrt_coreutil.so.2:/usr/lib/libxrt_coreutil.so.2:ro" \
  -v "$XRT_LIB/libxrt_core.so.2:/usr/lib/libxrt_core.so.2:ro" \
  -v "$XRT_LIB/libxrt_driver_xdna.so.2:/usr/lib/libxrt_driver_xdna.so.2:ro" \
  -e HALOGEN_CTX=$CTX -e HALOGEN_KV_SLOTS=$SLOTS \
  -e HALOGEN_NPU_MODELS=${HALOGEN_NPU_MODELS:-decider-0.8b,qwen3-embedding-0.6b,qwen3guard-gen-0.6b} \
  -e HALOGEN_VISION_TOWER=$([ "$VISION" = 1 ] && [[ $CK_IN != /models/* ]] && echo /models/qwen38-flash-next-vision.hgn || echo "$VISION") \
  -e HALOGEN_CHECKPOINT="$CK_IN" "${ALT[@]}" \
  --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
  --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
  -v "$W":/models:ro -p 127.0.0.1:8731:8731 \
  "$IMAGE"
