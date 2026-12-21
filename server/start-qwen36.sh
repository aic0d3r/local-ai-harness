#!/usr/bin/env bash
# Start llama.cpp for Qwen3.6-35B-A3B (UD-Q4_K_XL) from the halo-box Strix Halo image - one docker run, nothing to build.
# Why this engine for this model (measured here 2026-11-16, bench-v1 protocol, 131072 ctx, one engine at a time):
#   llama.cpp + its MTP head   85.3 t/s decode, 2,048 t/s prefill, 85-88% of drafts accepted
#   llama.cpp, no MTP          59.8 t/s decode, 1,017 t/s prefill
#   Strata (Docker image)      51.7 t/s decode,   601 t/s prefill (its MTP loads but proposes 0 drafts)
#   gufo                       cannot load qwen35moe at all
# The drafter is the model's own MTP layer (blk.40.nextn.* in the GGUF), so no second model and no extra download:
# --spec-type draft-mtp is llama.cpp's MTP path (upstream PR #22673) and --spec-draft-n-max 2 was the best of 2 / 3 here.
# Image: ghcr.io/halo-box/strix-llama.cpp:server-vulkan-b13753 (Halobox v1.2.0 + 81 commits), the Vulkan build of github.com/halo-box/strix-llama.cpp (the Strix Halo fork that absorbed the older
# strix-halo-llamacpp work); it bundles Mesa RADV, so the host needs only the amdgpu driver. LLAMACPP_BACKEND=rocm runs
# the same build's ROCm image instead (v1.1.0 notes: faster prefill, slower decode than Vulkan on Strix Halo).
# The GGUF: $QWEN36_GGUF, else a known models folder, else the copy Strata's Docker volume already downloaded (no move).
# Qwen4-35B-A3B when the saved model is qwen4-q4: Unsloth UD-Q4_K_XL (2 shards) + MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf + mmproj-BF16.gguf
# (qwen4exp in Halobox v1.2.0, -lm none -lzm on-direct, 256k default ctx). Not measured here yet.
# Ornith-1.5-35B-A3B instead when the saved model is ornith-q4: Qwen3.6's architecture (qwen35moe) and MTP head
# (blk.40.nextn.* is in the publisher's Q4_K_M), so only the file and the served name change. Not measured here yet.
# Flint 40B A2.5B when it is flint-q4: ggml-org's Q4_K_M (the flint architecture is in b13600+), no draft. Not measured here yet.
#   QWEN36_IMAGE, QWEN36_CTX (default 131072), QWEN36_SPEC (draft tokens, default 2), QWEN36_BATCH (default 2048),
#   QWEN36_PORT (default 8080), QWEN36_ALT_MODEL (serve another GGUF file name, for the 27B/Flash-Next llama.cpp route)
#   --print-model   the GGUF it serves (empty when none is on disk)
#   --print-image   the image it runs
#   --print-lora    the abliteration LoRA path (Flash-Next), the abliterated shard 1 (Qwen4); may not exist yet
#   --check         exit 0 when every model file it would serve is on disk
# Qwen3.8-Flash-Next instead when the wizard's saved model is flash-next (harness-model; LLAMACPP_FAMILY overrides): the
# stock Unsloth UD-Q4_K_XL that gufo and Strata share (scripts/download-stock.sh), and with the saved weights answer
# "abliterated" (LLAMACPP_WEIGHTS overrides) huihui's v2 abliteration as a 2.3 MB rank-1 LoRA on top (--lora,
# scripts/download-abliterated.sh llamacpp) instead of a second ~112 GB model. Not measured here yet: ./harness tune.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PORT=${QWEN36_PORT:-8080}  # not plain PORT: an exported PORT=3000 would move it off the port the harness waits on
CTX=${QWEN36_CTX:-131072}
SPEC=${QWEN36_SPEC:-2}
BATCH=${QWEN36_BATCH:-2048}
VULKAN_IMAGE=ghcr.io/halo-box/strix-llama.cpp@sha256:f36850a61abec46660d88895cb4eb95c6dfc988534125c9741637bc825a448e2  # server-vulkan-b13753 (Halobox v1.2.0 + 81 commits)
ROCM_IMAGE=ghcr.io/halo-box/strix-llama.cpp@sha256:994fe520a58fa94ab46d895fba8348c1808769c1691dac3b20fe4ce718369cd6    # server-rocm-b13753 (Halobox v1.2.0 + 81 commits)
# scripts/upgrade-llamacpp.sh stores a validated newer digest per user (harness-pins); a harness update with a newer default wins
. "$HERE/../scripts/lib-pins.sh"
[ "${LLAMACPP_BACKEND:-vulkan}" = rocm ] && IMAGE=${QWEN36_IMAGE:-$(pin_value LLAMACPP_ROCM_IMAGE "$ROCM_IMAGE")} \
  || IMAGE=${QWEN36_IMAGE:-$(pin_value LLAMACPP_VULKAN_IMAGE "$VULKAN_IMAGE")}
[ "${1:-}" = --print-image ] && { echo "$IMAGE"; exit 0; }

find_gguf() {
  [ -n "${QWEN36_GGUF:-}" ] && { echo "$QWEN36_GGUF"; return; }
  python3 "$HERE/../setup/harness.py" find-gguf "$DEF_NAME" --allow-incomplete \
    ${QWEN36_DIR:+--dir "$QWEN36_DIR"} ${QWEN36_ALT_MODEL:+--name "$QWEN36_ALT_MODEL"} 2>/dev/null
}
AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
FAMILY=${LLAMACPP_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}  # no saved answer: Qwen3.6, this script's own model
GGUF_SUBDIR=
if [ "$FAMILY" = qwen4-q4 ] || [ "$FAMILY" = qwen4 ]; then
  GGUF_NAME=Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf GGUF_SUBDIR=UD-Q4_K_XL MDIR=qwen4-35b-a3b SDIR=qwen4-35b-a3b DEF_NAME=qwen4-q4 HF_REPO=unsloth/Qwen4-35B-A3B-GGUF HF_REV=252c8a4e6592fd0e6e9a603f0230eb55eddcbe5c
elif [ "$FAMILY" = ornith-q4 ]; then
  GGUF_NAME=Ornith-1.5-35B-Q4_K_M.gguf MDIR=ornith-1.5-35b-a3b SDIR="ornith-1.5-35b-a3b-Q4_K_M ornith" DEF_NAME=ornith-q4 HF_REPO=ornith-ai/Ornith-1.5-35B-A3B-GGUF HF_REV=12393612fd4f730ff5aadc23e9b8f9648aa49ceb
elif [ "$FAMILY" = flint-q4 ]; then
  GGUF_NAME=Flint-Q4_K_M.gguf MDIR=flint-40b-a2.5b SDIR= DEF_NAME=flint-q4 HF_REPO=ggml-org/Flint-GGUF HF_REV=b6763353f6f47bb4ae94f9f57d2d36906d2e4543 NO_MTP=1
elif [ "$FAMILY" = qwen38-27b ]; then
  GGUF_NAME=Qwen3.8-27B-UD-Q4_K_XL.gguf MDIR=qwen38-27b SDIR= DEF_NAME=qwen38-27b HF_REPO=unsloth/Qwen3.8-27B-GGUF NO_MTP=1
else
  GGUF_NAME=Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf MDIR=qwen36-35b-a3b SDIR="qwen36-UD-Q4_K_XL qwen36" DEF_NAME=qwen36-q4 HF_REPO=unsloth/Qwen3.6-35B-A3B-GGUF
fi
GGUF_NAME=${QWEN36_ALT_MODEL:-$GGUF_NAME}
EXTRA=()
if [ "$FAMILY" = flash-next ]; then
  GGUF=$(GUFO_WEIGHTS=stock GUFO_QUANT=UD-Q4_K_XL bash "$HERE/start-gufo-flashnext.sh" --print-model)  # .../UD-Q4_K_XL/<shard 1>
  ROOT=$(dirname "$(dirname "$GGUF")")
  LORA=$ROOT/HUIHUI-V2-Qwen3.8-Flash-Next-LoRA-F32.gguf
  WEIGHTS=${LLAMACPP_WEIGHTS:-$(cat "$AGENT_DIR/harness-weights" 2>/dev/null)}
  case "${1:-}" in --print-model) echo "$GGUF"; exit 0 ;; --print-lora) echo "$LORA"; exit 0 ;; --print-image) echo "$IMAGE"; exit 0 ;; esac
  # the whole quant, not just shard 1 (it is tiny and lands first)
  N=$(echo "$GGUF" | sed -E 's/.*-of-0*([0-9]+)\.gguf/\1/'); i=1
  while [ "$i" -le "$N" ]; do
    [ -f "${GGUF/-00001-of-/-0000$i-of-}" ] || { echo "stock Flash-Next shard $i of $N missing beside $GGUF - get it: scripts/download-stock.sh" >&2; exit 1; }
    i=$((i + 1))
  done
  if [ "$WEIGHTS" = abliterated ]; then
    [ -f "$LORA" ] || { echo "abliteration LoRA missing: $LORA - get it: scripts/download-abliterated.sh llamacpp   (or run stock: LLAMACPP_WEIGHTS=stock $0)" >&2; exit 1; }
    EXTRA+=(--lora "/models/$(basename "$LORA")")
  fi
  # Flash-Next burns its whole output budget thinking without a server default (server/start-flashnext.sh); pi sends its own
  # shortcut: no vision projector yet (not checked with this image on Flash-Next), add it after ./harness tune
  EXTRA+=(--reasoning-effort medium --reasoning-budget 2048)
  GGUF_NAME=${GGUF#"$ROOT"/}; MOUNT=$ROOT; NAME=qwen3.8-flash-next; CTX=${QWEN36_CTX:-262144}; SPEC_ARGS=()
  # the MTP head scripts/download-stock.sh puts beside the shards (gufo's); v1.1.0 (#304) stopped the long-context load
  # abort with a draft. -lzm on-direct is halo-box's own Flash-Next recipe. FLASHNEXT_MTP=0 turns both off.
  MTP=mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf
  if [ "${FLASHNEXT_MTP:-1}" = 1 ] && [ -f "$ROOT/$MTP" ]; then
    SPEC_ARGS=(-md "/models/$MTP" --spec-type draft-mtp --spec-draft-n-max "${QWEN36_SPEC:-3}" -lzm on-direct)
  fi
else
  GGUF=$(find_gguf); MOUNT=$(dirname "$GGUF"); NAME=${QWEN36_NAME:-$DEF_NAME}
  SPEC_ARGS=(--spec-type draft-mtp --spec-draft-n-max "$SPEC")
  [ -n "${NO_MTP:-}" ] && SPEC_ARGS=()
  if [ -n "$GGUF" ] && [[ "$GGUF" == */models--*/snapshots/* ]]; then
    # mount the HF repo root so relative ../../blobs/ symlinks resolve inside the container
    MOUNT=${GGUF%%/snapshots/*}; GGUF_NAME=${GGUF#"$MOUNT"/}
  elif [ -n "$GGUF" ] && [ -n "$GGUF_SUBDIR" ] && [ "$(basename "$MOUNT")" = "$GGUF_SUBDIR" ]; then
    MOUNT=$(dirname "$MOUNT"); GGUF_NAME="$GGUF_SUBDIR/$(basename "$GGUF")"
  elif [ -n "$GGUF" ]; then
    GGUF_NAME=$(basename "$GGUF")
  fi
  if [ "$FAMILY" = qwen4-q4 ] || [ "$FAMILY" = qwen4 ]; then
    # abliterated (the saved weights answer; LLAMACPP_WEIGHTS overrides): SC117's UD-Q4_K_XL beside the stock shards
    # (scripts/download-abliterated.sh llamacpp), same MTP sidecar and projector. --print-lora names it; --print-model and
    # --check stay on the stock file, which Strata and gufo look for too
    ABL=${GGUF:+${GGUF/Qwen4-35B-A3B-UD-/Qwen4-35B-A3B-abliterated-UD-}}
    [ "${1:-}" = --print-lora ] && { echo "$ABL"; exit 0; }
    if [ -z "${1:-}" ] && [ -n "$GGUF" ] && [ "${LLAMACPP_WEIGHTS:-$(cat "$AGENT_DIR/harness-weights" 2>/dev/null)}" = abliterated ]; then
      [ -f "$ABL" ] || { echo "abliterated Qwen4 missing: $ABL - get it: scripts/download-abliterated.sh llamacpp   (or run stock: LLAMACPP_WEIGHTS=stock $0)" >&2; exit 1; }
      GGUF=$ABL; GGUF_NAME=${GGUF#"$MOUNT"/}
    fi
  fi
  if [ "$FAMILY" = qwen38-27b ]; then
    NAME=${QWEN36_NAME:-qwen3.8-27b}
    CTX=${QWEN36_CTX:-262144}
    [ -f "$MOUNT/Qwen3.8-27B-DFlash2-Q4_K_M.gguf" ] && SPEC_ARGS=(-md /models/Qwen3.8-27B-DFlash2-Q4_K_M.gguf --spec-type dflash --spec-draft-n-max "${QWEN36_SPEC:-4}")
    [ "${QWEN27_MMPROJ:-$([ "$(cat "$AGENT_DIR/harness-vision" 2>/dev/null)" = 0 ] && echo 0 || echo 1)}" = 1 ] && [ -f "$MOUNT/mmproj-BF16.gguf" ] && EXTRA+=(-mm /models/mmproj-BF16.gguf --mmproj-offload)
  fi
  [ "${1:-}" = --print-lora ] && exit 0
fi
case "${1:-}" in
  --print-model) echo "$GGUF"; exit 0 ;;
  --print-image) echo "$IMAGE"; exit 0 ;;
esac
qwen4_dl_hint() {
  echo "  hf download $HF_REPO $GGUF_SUBDIR/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf $GGUF_SUBDIR/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf mmproj-BF16.gguf --revision $HF_REV --local-dir ~/LLMBench/models/$MDIR" >&2
}
[ -f "$GGUF" ] || {  # -f: a QWEN36_GGUF pointing nowhere too
  echo "$GGUF_NAME is not on disk: put it in ~/LLMBench/models/$MDIR/, set QWEN36_GGUF to its path, or" >&2
  [ -n "$SDIR" ] && echo "let Strata download it (scripts/install-strata.sh) - this launcher reuses that copy. ~22 GB." >&2
  if [ "$FAMILY" = qwen4-q4 ] || [ "$FAMILY" = qwen4 ]; then qwen4_dl_hint
  elif [ -n "$HF_REPO" ]; then echo "  or: hf download $HF_REPO $GGUF_NAME ${HF_REV:+--revision $HF_REV }--local-dir ~/LLMBench/models/$MDIR" >&2; fi  # Qwen3.6: no pin
  exit 1
}
if [ "$FAMILY" = qwen4-q4 ] || [ "$FAMILY" = qwen4 ]; then
  if [[ "$GGUF" =~ -00001-of-0*([0-9]+)\.gguf$ ]]; then
    N=${BASH_REMATCH[1]}; i=2
    while [ "$i" -le "$N" ]; do
      S=${GGUF/-00001-of-/-$(printf %05d "$i")-of-}
      [ -f "$S" ] || { echo "Qwen4 shard $i of $N missing: $S" >&2; qwen4_dl_hint; exit 1; }
      i=$((i + 1))
    done
  fi
  CTX=${QWEN36_CTX:-262144}
  EXTRA+=(-lm none -lzm on-direct)
  SPEC_ARGS=()
  if [ "${QWEN4_MTP:-1}" = 1 ]; then
    MTP=""
    local_root=$(dirname "$GGUF"); [ "$(basename "$local_root")" = "$GGUF_SUBDIR" ] && local_root=$(dirname "$local_root")
    for p in "$local_root/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf" "$local_root/mtp-Qwen4-35B-A3B-Q8_0.gguf" "$(dirname "$GGUF")/mtp-Qwen4-35B-A3B-Q8_0.gguf"; do
      [ -f "$p" ] && { MTP=$p; break; }
    done
    [ -n "$MTP" ] || { echo "Qwen4 MTP head missing beside $local_root (MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf; QWEN4_MTP=0 disables):" >&2; qwen4_dl_hint; exit 1; }
    SPEC_ARGS=(-md "/models/${MTP#"$MOUNT"/}" --spec-type draft-mtp --spec-draft-n-max "${QWEN36_SPEC:-3}")
  fi
  # ./harness config -> vision off saves "0"; QWEN4_MMPROJ=0/1 overrides
  if [ "${QWEN4_MMPROJ:-$([ "$(cat "$AGENT_DIR/harness-vision" 2>/dev/null)" = 0 ] && echo 0 || echo 1)}" = 1 ]; then
    MMPROJ=""
    local_root=$(dirname "$GGUF"); [ "$(basename "$local_root")" = "$GGUF_SUBDIR" ] && local_root=$(dirname "$local_root")
    for p in "$local_root/mmproj-BF16.gguf" "$(dirname "$GGUF")/mmproj-BF16.gguf"; do
      [ -f "$p" ] && { MMPROJ=$p; break; }
    done
    [ -n "$MMPROJ" ] || { echo "Qwen4 vision projector missing beside $local_root (mmproj-BF16.gguf; QWEN4_MMPROJ=0 disables):" >&2; qwen4_dl_hint; exit 1; }
    EXTRA+=(-mm "/models/${MMPROJ#"$MOUNT"/}" --mmproj-offload)
  fi
fi
[ "${1:-}" = --check ] && exit 0  # upgrade-llamacpp.sh's preflight: the model files are on disk (each missing one exits 1, named)
# one engine at a time on the shared heap: a Strata (or another llama-server) on the same port must go first
if [ -n "$(docker ps -q --filter "publish=$PORT")" ]; then
  echo "  something already serves :$PORT in docker (stop it first: ./harness config, running; or docker stop <name>)" >&2
  exit 1
fi
DEF_SLOTS=1
{ [ "$FAMILY" = qwen4-q4 ] || [ "$FAMILY" = qwen4 ]; } && [ "$CTX" -ge 262144 ] && DEF_SLOTS=2
RENDER_GID=$(stat -c %g /dev/dri/renderD128 2>/dev/null || echo 44)
VIDEO_GID=$(stat -c %g /dev/dri/card0 2>/dev/null || echo 44)
exec docker run --rm -i --name "llamacpp-$PORT" \
  --device /dev/kfd --device /dev/dri \
  --group-add "${RENDER_GID}" --group-add "${VIDEO_GID}" \
  --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
  -v "$MOUNT":/models:ro \
  -p "127.0.0.1:$PORT:$PORT" \
  "$IMAGE" \
    -m "/models/$GGUF_NAME" --alias "$NAME" \
    -c "$CTX" -np "${LLAMA_SLOTS:-$DEF_SLOTS}" -fa on -ctk q8_0 -ctv q8_0 \
    "${SPEC_ARGS[@]}" "${EXTRA[@]}" \
    -b "$BATCH" -ub "$BATCH" \
    --host 0.0.0.0 --port "$PORT" --jinja
