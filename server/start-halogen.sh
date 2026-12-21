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
QWEN4_DEFAULT_TAG=0.23.11
QWEN4_DEFAULT_DIGEST=sha256:51ed7f47a4fa630d5f6ac5b196d3ea1a3c19a198ea8616fa06e2ef21535de3ba
SCRIPT_DIR=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$SCRIPT_DIR/../scripts/lib-pins.sh"
IMAGE_TAG="${HALOGEN_IMAGE_TAG:-$(pin_value HALOGEN_IMAGE_TAG "$DEFAULT_TAG")}"
IMAGE_DIGEST="${HALOGEN_IMAGE_DIGEST-$(pin_value HALOGEN_IMAGE_DIGEST "$DEFAULT_DIGEST")}"
IMAGE="ghcr.io/peonist-ai/halogen-flash-server:${IMAGE_TAG}${IMAGE_DIGEST:+@$IMAGE_DIGEST}"

# Flint 40B A2.5B v1.1 (preview) when it is the saved model: its own image tag (built from 0.21.0), pinned here and never moved
# by upgrade-halogen.sh, with RecursiveSI's flint-v1.1-int4 weights at the revision that image was tested on (docs/flint-preview.md).
# GPU only: no NPU models, no vision, none of the Flash-Next files. Wired from halogen's docs, not run here yet.
AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
# ./harness config -> vision: "0" leaves the vision tower out (frees ~0.9 GB); VISION=0/1 overrides
VISION_PREF=$([ "$(cat "$AGENT_DIR/harness-vision" 2>/dev/null)" = 0 ] && echo 0 || echo 1)
# only a start and these flags: --print-stock and the rest keep answering about Flash-Next's files (setup.sh, upgrades)
if [ "${HALOGEN_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}" = flint-q4 ] && [ -z "${HALOGEN_CHECKPOINT:-}" ] &&
   case "${1:-}" in ""|--print-image|--print-ckpt|--check|--install) true ;; *) false ;; esac; then
  FLINT_IMAGE=ghcr.io/peonist-ai/halogen-flash-server:0.21.0-flint-preview@sha256:51d0bc7e89870d1053f79f26bac22ffb56fd24296817332be2b791abbe4ae6eb
  FLINT_REV="${HALOGEN_FLINT_REV:-9f9dcd02462e03e17d9a6c6ecee4885fde852697}"
  FW=${HALOGEN_FLINT_DIR:-${HALOGEN_MODELS:-$(cat "$AGENT_DIR/harness-models-dir" 2>/dev/null || echo "$HOME/models")}/flint-v1.1-int4}
  case "${1:-}" in
    --print-image) echo "$FLINT_IMAGE"; exit 0 ;;
    --print-ckpt) echo "$FW"; exit 0 ;;
    --check) for i in 0 1 2 3 4; do [ -f "$FW/model-0000$i.safetensors" ] || { echo "$FW/model-0000$i.safetensors"; exit 1; }; done; exit 0 ;;
    --install) HF_BIN=$(command -v hf || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null) || { echo "no hf downloader: install huggingface_hub" >&2; exit 1; }
               export HF_BIN
               . "$SCRIPT_DIR/../scripts/lib-hf.sh"
               FLINT_REPO=RecursiveSI/flint-v1.1-int4
               hf_dl "$FLINT_REPO" --revision "$FLINT_REV" --local-dir "$FW" || exit $?
               hf_verify "$FLINT_REPO" "$FLINT_REV" "$FW" --require model-00000.safetensors model-00001.safetensors model-00002.safetensors model-00003.safetensors model-00004.safetensors
               exit $? ;;
  esac
  # upgrade-halogen.sh tries a new Flash-Next tag through HALOGEN_IMAGE_TAG: that check means nothing on Flint's image
  [ -n "${HALOGEN_IMAGE_TAG:-}" ] && { echo "halogen serves Flint's preview image: upgrade halogen with Flash-Next, Qwen4, or Qwen3.8-27B as the saved model" >&2; exit 1; }
  [ -f "$FW/model-00004.safetensors" ] || { echo "Flint's weights are not in $FW - get them: $0 --install (~25 GB)" >&2; exit 1; }
  RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
  exec docker run --rm -i --device /dev/kfd --device /dev/dri \
    --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
    --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
    -e HALOGEN_SERVE_MODEL=flint -e HALOGEN_MODEL_ID=halogen-flint \
    -v "$FW":/models/flint-v1.1-int4 -p 127.0.0.1:8731:8731 "$FLINT_IMAGE"
fi
# Inkling 2 Mini (preview) when it is the saved model: its own image tag (0.20.7-inkling-preview), pinned here and never moved
# by upgrade-halogen.sh, with peonist-ai/halogen-inkling-2-mini (~19 GB, vision, draft head, 1M auto-sized ctx). GPU only.
if [ "${HALOGEN_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}" = inkling2-mini ] && [ -z "${HALOGEN_CHECKPOINT:-}" ] &&
   case "${1:-}" in ""|--print-image|--print-ckpt|--check|--install) true ;; *) false ;; esac; then
  INK_IMAGE=ghcr.io/peonist-ai/halogen-flash-server:0.20.7-inkling-preview@sha256:89fea1e250f06aea605850f8dec2d8673c15e89fb5dc1c2000a70487246c2ea1
  INK_REV="${HALOGEN_INKLING_REV:-f9f58b0a1b9bf422bd644812f40b68d2379c7cdc}"
  IW=${HALOGEN_INKLING_DIR:-${HALOGEN_MODELS:-$(cat "$AGENT_DIR/harness-models-dir" 2>/dev/null || echo "$HOME/models")}/halogen-inkling-2-mini}
  case "${1:-}" in
    --print-image) echo "$INK_IMAGE"; exit 0 ;;
    --print-ckpt) echo "$IW/inkling2-mini.hgn"; exit 0 ;;
    --check)
      for f in inkling2-mini.hgn inkling2-mini-mtp.hgn inkling2-mini-mtp-vmap.bin inkling2-mini-vision.hgn; do
        [ -f "$IW/$f" ] || { echo "$IW/$f"; exit 1; }
      done
      exit 0 ;;
    --install)
      HF_BIN=$(command -v hf || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null) || { echo "no hf downloader: install huggingface_hub" >&2; exit 1; }
      export HF_BIN
      . "$SCRIPT_DIR/../scripts/lib-hf.sh"
      INK_REPO=peonist-ai/halogen-inkling-2-mini
      hf_dl "$INK_REPO" --revision "$INK_REV" --local-dir "$IW" || exit $?
      hf_verify "$INK_REPO" "$INK_REV" "$IW" --require inkling2-mini.hgn inkling2-mini-mtp.hgn inkling2-mini-mtp-vmap.bin inkling2-mini-vision.hgn tokenizer/
      exit $? ;;
  esac
  [ -n "${HALOGEN_IMAGE_TAG:-}" ] && { echo "halogen serves Inkling-2-Mini's preview image: upgrade halogen with Flash-Next, Qwen4, or Qwen3.8-27B as the saved model" >&2; exit 1; }
  [ -f "$IW/inkling2-mini.hgn" ] || { echo "Inkling-2-Mini weights are not in $IW - get them: $0 --install (~19 GB)" >&2; exit 1; }
  RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
  IENV=()
  # leave context/slots unset by default so the server auto-sizes to machine memory (up to 1M on 128 GB)
  [ -n "${HALOGEN_CTX:-}" ] && IENV+=(-e HALOGEN_CTX="$HALOGEN_CTX")
  [ -n "${HALOGEN_KV_SLOTS:-}" ] && IENV+=(-e HALOGEN_KV_SLOTS="$HALOGEN_KV_SLOTS")
  exec docker run --rm -i --device /dev/kfd --device /dev/dri \
    --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
    --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
    "${IENV[@]}" -v "$IW":/models:ro -p 127.0.0.1:8731:8731 "$INK_IMAGE"
fi
# Qwen4-35B-A3B (ht4 + vision) when it is the saved model: pinned image (drafter-v2 + dflash2-mixed block drafter), its own HF repo (peonist-ai/halogen-qwen4-35b-a3b-ht4).
if [ "${HALOGEN_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}" = qwen4-q4 ] && [ -z "${HALOGEN_CHECKPOINT:-}" ] &&
   case "${1:-}" in ""|--print-image|--print-ckpt|--check|--install) true ;; *) false ;; esac; then
  QWEN4_TAG="${HALOGEN_IMAGE_TAG:-$(pin_value HALOGEN_QWEN4_TAG "$QWEN4_DEFAULT_TAG")}"
  QWEN4_DIGEST="${HALOGEN_IMAGE_DIGEST-$(pin_value HALOGEN_QWEN4_DIGEST "$QWEN4_DEFAULT_DIGEST")}"
  QWEN4_IMAGE="ghcr.io/peonist-ai/halogen-flash-server:${QWEN4_TAG}${QWEN4_DIGEST:+@$QWEN4_DIGEST}"
  QW=${HALOGEN_QWEN4_DIR:-${HALOGEN_MODELS:-$(cat "$AGENT_DIR/harness-models-dir" 2>/dev/null || echo "$HOME/models")}/halogen-qwen4-35b-a3b-ht4}
  VISION="${VISION:-$VISION_PREF}"
  # abliterated (the saved weights answer; HALOGEN_WEIGHTS overrides): Quat3rnion's ht4 + its n-gram table and drafter beside
  # the stock files (scripts/download-abliterated.sh halogen), stock tokenizer. Text only: the pack has no vision tower.
  # --check and --install stay on the stock files: they come first either way.
  QABL=; [ "${HALOGEN_WEIGHTS:-$(cat "$AGENT_DIR/harness-weights" 2>/dev/null)}" = abliterated ] && QABL=1
  case "${1:-}" in
    --print-image) echo "$QWEN4_IMAGE"; exit 0 ;;
    --print-ckpt) echo "$QW/qwen4-35b-a3b-ht4${QABL:+-abliterated}.hgn"; exit 0 ;;
    --check)
      for f in qwen4-35b-a3b-ht4.hgn qwen4-35b-a3b-ht4-ngram.hgn qwen4-35b-a3b-drafter-v2.hgn qwen4-35b-a3b-dflash2-mixed.hgn; do  # missing sidecars: --install fetches only them (drafter-v2 510 MB, dflash2-mixed 305 MB)
        [ -f "$QW/$f" ] || { echo "$QW/$f"; exit 1; }
      done
      [ "$VISION" = 1 ] && [ ! -f "$QW/qwen4-35b-a3b-vision.hgn" ] && { echo "$QW/qwen4-35b-a3b-vision.hgn"; exit 1; }
      exit 0 ;;
    --install)
      HF_BIN=$(command -v hf || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null) || { echo "no hf downloader: install huggingface_hub" >&2; exit 1; }
      export HF_BIN
      . "$SCRIPT_DIR/../scripts/lib-hf.sh"
      QWEN4_REPO=peonist-ai/halogen-qwen4-35b-a3b-ht4
      QWEN4_REV="${HALOGEN_QWEN4_REV:-56e6986268e809345f2cb909233c228f3062c40a}"
      hf_dl "$QWEN4_REPO" --revision "$QWEN4_REV" --local-dir "$QW" || exit $?
      hf_verify "$QWEN4_REPO" "$QWEN4_REV" "$QW" --require qwen4-35b-a3b-ht4.hgn qwen4-35b-a3b-ht4-ngram.hgn qwen4-35b-a3b-drafter-v2.hgn qwen4-35b-a3b-dflash2-mixed.hgn tokenizer/
      exit $? ;;
  esac
  [ -f "$QW/qwen4-35b-a3b-ht4.hgn" ] || { echo "Qwen4 weights are not in $QW - get them: $0 --install (~40 GB)" >&2; exit 1; }
  RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
  QENV=(-e HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht4.hgn)
  if [ -n "$QABL" ]; then
    for f in qwen4-35b-a3b-ht4-abliterated.hgn qwen4-35b-a3b-iq4nl-ngram.hgn qwen4-35b-a3b-abliterated-drafter-v1.hgn; do
      [ -f "$QW/$f" ] || { echo "abliterated Qwen4 file missing: $QW/$f - get it: scripts/download-abliterated.sh halogen   (or run stock: HALOGEN_WEIGHTS=stock $0)" >&2; exit 1; }
    done
    # served under the stock id, so pi's halogen provider works unchanged
    QENV=(-e HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht4-abliterated.hgn -e HALOGEN_NGRAM_TABLE=/models/qwen4-35b-a3b-iq4nl-ngram.hgn
          -e HALOGEN_CK_OVERLAY=/models/qwen4-35b-a3b-abliterated-drafter-v1.hgn -e HALOGEN_TOKENIZER=/models/tokenizer
          -e HALOGEN_MODEL_ID=halogen-qwen4-35b-a3b)
    VISION=0
  fi
  [ "$VISION" = 1 ] && [ -f "$QW/qwen4-35b-a3b-vision.hgn" ] && QENV+=(-e HALOGEN_VISION_TOWER=1)
  [ -n "${HALOGEN_DF2_FILE:-}" ] && QENV+=(-e HALOGEN_DF2_FILE="$HALOGEN_DF2_FILE")
  # 0.23.11 concurrency mode defaults to 8 streams (drafts up to 64 via HALOGEN_KV_SLOTS) over one pooled KV; cap at 4 on <96 GB hosts
  MEM_GIB=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hw; print(hw.mem_gb(hw.hardware()))' "$SCRIPT_DIR/../setup" 2>/dev/null || awk '/MemTotal:/ {print int($2/1048576)}' /proc/meminfo 2>/dev/null || echo 0)
  QSLOTS="${HALOGEN_KV_SLOTS:-$([ "${MEM_GIB:-0}" -ge 96 ] && echo 8 || echo 4)}"
  QENV+=(-e HALOGEN_CTX="$CTX" -e HALOGEN_KV_SLOTS="$QSLOTS")
  exec docker run --rm -i --device /dev/kfd --device /dev/dri \
    --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
    --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
    "${QENV[@]}" -v "$QW":/models:ro -p 127.0.0.1:8731:8731 "$QWEN4_IMAGE"
fi
# Qwen3.8-27B (ht4 + vision) when it is the saved model: served by halogen 0.21.0+ (same pinned modern image as Qwen4),
# its own HF repo (peonist-ai/halogen-qwen3.8-27b-ht4, ~15 GB). GPU only: no NPU models.
if [ "${HALOGEN_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}" = qwen38-27b ] && [ -z "${HALOGEN_CHECKPOINT:-}" ] &&
   case "${1:-}" in ""|--print-image|--print-ckpt|--check|--install) true ;; *) false ;; esac; then
  Q27_TAG="${HALOGEN_IMAGE_TAG:-$(pin_value HALOGEN_QWEN4_TAG "$QWEN4_DEFAULT_TAG")}"
  Q27_DIGEST="${HALOGEN_IMAGE_DIGEST-$(pin_value HALOGEN_QWEN4_DIGEST "$QWEN4_DEFAULT_DIGEST")}"
  Q27_IMAGE="ghcr.io/peonist-ai/halogen-flash-server:${Q27_TAG}${Q27_DIGEST:+@$Q27_DIGEST}"
  Q27W=${HALOGEN_QWEN38_27B_DIR:-${HALOGEN_MODELS:-$(cat "$AGENT_DIR/harness-models-dir" 2>/dev/null || echo "$HOME/models")}/halogen-qwen3.8-27b-ht4}
  VISION="${VISION:-$VISION_PREF}"
  case "${1:-}" in
    --print-image) echo "$Q27_IMAGE"; exit 0 ;;
    --print-ckpt) echo "$Q27W/qwen38-27b-ht4.hgn"; exit 0 ;;
    --check)
      [ -f "$Q27W/qwen38-27b-ht4.hgn" ] || { echo "$Q27W/qwen38-27b-ht4.hgn"; exit 1; }
      [ "$VISION" = 1 ] && [ ! -f "$Q27W/qwen38-27b-vision.hgn" ] && { echo "$Q27W/qwen38-27b-vision.hgn"; exit 1; }
      exit 0 ;;
    --install)
      HF_BIN=$(command -v hf || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null) || { echo "no hf downloader: install huggingface_hub" >&2; exit 1; }
      export HF_BIN
      . "$SCRIPT_DIR/../scripts/lib-hf.sh"
      Q27_REPO=peonist-ai/halogen-qwen3.8-27b-ht4
      Q27_REV="${HALOGEN_QWEN38_27B_REV:-d6e32aed641342ccea1a269501dc3323d9d3e474}"
      hf_dl "$Q27_REPO" --revision "$Q27_REV" --local-dir "$Q27W" || exit $?
      hf_verify "$Q27_REPO" "$Q27_REV" "$Q27W" --require qwen38-27b-ht4.hgn tokenizer/
      exit $? ;;
  esac
  [ -f "$Q27W/qwen38-27b-ht4.hgn" ] || { echo "Qwen3.8-27B weights are not in $Q27W - get them: $0 --install (~15 GB)" >&2; exit 1; }
  RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
  Q27ENV=(-e HALOGEN_CHECKPOINT=/models/qwen38-27b-ht4.hgn -e HALOGEN_CTX="$CTX" -e HALOGEN_KV_SLOTS="$SLOTS")
  [ "$VISION" = 1 ] && [ -f "$Q27W/qwen38-27b-vision.hgn" ] && Q27ENV+=(-e HALOGEN_VISION_TOWER=1)
  exec docker run --rm -i --device /dev/kfd --device /dev/dri \
    --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
    --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
    "${Q27ENV[@]}" -v "$Q27W":/models:ro -p 127.0.0.1:8731:8731 "$Q27_IMAGE"
fi
# a flag this path has no answer for must not fall through to a start (the wizard runs them with output captured)
case "${1:-}" in ""|--print-image|--print-stock|--print-ckpt) ;; *)
  echo "start-halogen.sh: $1 only applies with Flint, Inkling-2-Mini, Qwen4, or Qwen3.8-27B saved and no HALOGEN_CHECKPOINT" >&2; exit 2 ;; esac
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

# already up: follow it instead. The memory it holds would fail the check below, which writes 65k into pi's settings
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../scripts/lib-docker.sh"
RUNNING=$(container_ids 8731 halogen | head -1)
if [ -n "$RUNNING" ]; then
  echo "  halogen is already running (container $RUNNING): following its log; stop it with docker stop $RUNNING"
  exec docker logs -f "$RUNNING"
fi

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
