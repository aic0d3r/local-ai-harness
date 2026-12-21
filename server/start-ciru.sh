#!/usr/bin/env bash
# CIRU (ciru-ai/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151): Inkling 2 Mini on vLLM 0.34 ROCm with CIRU's native gfx1151
# HIP kernels and Inco AI's DFlash 2 drafter, on :18753. Strix Halo (gfx1151) only. ~82 GiB of the GPU heap at 1M
# context: one big engine at a time, stop halogen/gufo/osmos first (the wizard does).
#   server/start-ciru.sh             serve (execs CIRU's serve.sh)
#   server/start-ciru.sh --check     exit 1 and list what is missing (runtime, weights, drafter)
#   server/start-ciru.sh --install   fetch and install what is missing (~20 GB venv, runtime, ~23 GB of weights); no sudo
#   server/start-ciru.sh --print-dir the runtime checkout (the update check reads its tag)
#   server/start-ciru.sh --print-model the safetensors the saved weights answer loads (it may not exist yet)
# CIRU_TAG picks the release, CIRU_CTX / CIRU_KV_MIB the window and KV budget (defaults: CIRU's recommended DFlash 2 launch).
# Weights: the saved answer (~/.pi/agent/harness-weights, CIRU_WEIGHTS overrides). abliterated = the stock folder with
# SC117's 20 attention tensors patched in (scripts/download-abliterated.sh ciru), served under the same model id.
# Other CIRU builds by the saved model answer (harness-model; CIRU_FAMILY overrides):
#   tess-4.5                       migtissera's Tess 4.5 (an Inkling fine-tune) on the v1.6.0 runtime its download bundles
#   qwen4-q4 / qwen4-crown / ultra Qwen4-35B-A3B Ciru MASTERCLASS / CROWN / Ultra on hrx-loom 0.3.0 (own venv, :18753; CIRU_LOOM_PRESET)
#   mistral-5-nano / -crown        Mistral 5 Nano 95B-A7B Ciru MASTERCLASS / CROWN on hrx-loom 0.3.0 (own venv, :18753, elastic 1M ctx)
set -u
ENGINES=$([ -d "$HOME/LLMBench/engines" ] && echo "$HOME/LLMBench/engines" || echo "$HOME/coding")
MODELS=${CIRU_MODELS:-$([ -d "$HOME/LLMBench/models" ] && echo "$HOME/LLMBench/models" || echo "$HOME/models")}
SRC=${CIRU_DIR:-$ENGINES/ciru-inkling}
DEFAULT_TAG=v1.7.0
DEFAULT_LOOM_VERSION=0.3.0
DEFAULT_QWEN4_REV=4a1c17d9dc1abdb8dfab3c21a995ac3c4a4dcf12
DEFAULT_CROWN_REV=a03f6caff59baa9383578cf8fdc6f760dc9409a4
DEFAULT_ULTRA_REV=002ba3a5f30a005f9593dc684dfde2412f4fc68f
DEFAULT_M5_MASTERCLASS_REV=94fa47376656c785587e147fdfe5fa96195c3417
DEFAULT_M5_CROWN_REV=0c0145a9626902454a06b4b7e601c9599814c706
SCRIPT_DIR=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$SCRIPT_DIR/../scripts/lib-pins.sh"
TAG="${CIRU_TAG:-$(pin_value CIRU_TAG "$DEFAULT_TAG")}"
VENV=${CIRU_VENV:-$HOME/.venvs/inkling-halo}
LOOM_VENV=${CIRU_LOOM_VENV:-$HOME/.venvs/ciru-loom}
LOOM_VERSION="${CIRU_LOOM_VERSION:-$(pin_value CIRU_LOOM_VERSION "$DEFAULT_LOOM_VERSION")}"
LOOM_POOL=${CIRU_LOOM_POOL:-fixed}
DEPS=$HOME/.local/share/inkling-halo/transformers-deps
PREFIX=$HOME/.local/opt/inkling-halo-$TAG
MODEL=$MODELS/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151
PI_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
WEIGHTS=${CIRU_WEIGHTS:-$(cat "$PI_DIR/harness-weights" 2>/dev/null)}
SERVE=$MODEL; [ "$WEIGHTS" = abliterated ] && SERVE=$MODEL-abliterated
DRAFT=$MODELS/Inkling-2-Mini-DFlash2
PORT=${CIRU_PORT:-18753}
REPO=https://github.com/ciru-ai/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151.git
# third-party repos, pinned to the commits installed and measured here (2026-11-28 / 11-24): a later push must not change what runs
HF_REPO=jcbtc/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151 HF_REV=${CIRU_HF_REV:-48e65d56df9dcddd0de4b8500b67dfe81fe664b3} NAME=ciru-inkling-2-mini BUNDLED= LOOM= GGUF= MTP= VISION= PRESET= LOOM_REQ_BYTES=
DRAFT_REPO=incoai/Inkling-2-Mini-DFlash2 DRAFT_REV=${CIRU_DRAFT_REV:-4f9088ea66c21f2b99ed657d1941c306b03e84d2}
FAMILY=${CIRU_FAMILY:-$(cat "$PI_DIR/harness-model" 2>/dev/null)}
case "$FAMILY" in
  tess-4.5)  # its own v1.6.0 runtime, installed from the download (scripts/install.sh), into its own prefix
    HF_REPO=jcbtc/Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151 HF_REV=833dd7e97c5cfcae2b9e439cba46171364f58b95  # 2026-11-27
    MODEL=$MODELS/Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151
    SERVE=$MODEL NAME=ciru-tess-4.5 PREFIX=$HOME/.local/opt/tess-4.5-halo-v1.6.0 BUNDLED=1 ;;
  qwen4-q4|qwen4|qwen4-crown)  # Ciru MASTERCLASS v6.1 (~44 GB) or Ciru CROWN Q8-class (~55 GB) on hrx-loom 0.3.0
    if [ "$FAMILY" = qwen4-crown ]; then
      HF_REPO=ciruai/Qwen4-35B-A3B-Ciru-CROWN HF_REV="${CIRU_HF_REV:-$(pin_value CIRU_CROWN_REV "$DEFAULT_CROWN_REV")}"  # 2026-12-21
      MODEL=$MODELS/Qwen4-35B-A3B-Ciru-CROWN
      GGUF='parameter/sovereign78-core-00001-of-00002.gguf parameter/ple-00002-of-00002.gguf'
    else
      HF_REPO=ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS HF_REV="${CIRU_HF_REV:-$(pin_value CIRU_QWEN4_REV "$DEFAULT_QWEN4_REV")}"  # 2026-12-21 v6.1
      MODEL=$MODELS/Qwen4-35B-A3B-Ciru-MASTERCLASS
      GGUF='parameter/winner-v5e-core-00001-of-00002.gguf parameter/ple-00002-of-00002.gguf'
    fi
    DEF_PRESET=vision-mtp-256k
    if [ -z "${CIRU_LOOM_PRESET:-}" ]; then  # ./harness config -> preset; explicit CIRU_LOOM_PRESET wins
      case "$(sed -n 's/.*"ciru_preset"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$PI_DIR/harness-extras.json" 2>/dev/null | head -n1)" in
        interactive) DEF_PRESET=vision-dflash-256k ;;
        long-1m)     [ "$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import hw; print(hw.mem_gb(hw.hardware()))' "$SCRIPT_DIR/../setup" 2>/dev/null || awk '/MemTotal:/ {print int($2/1048576)}' /proc/meminfo 2>/dev/null || echo 0)" -ge 96 ] && { DEF_PRESET=vision-dflash-1m-c8; LOOM_POOL=${CIRU_LOOM_POOL:-elastic}; CIRU_LOOM_MEM_BYTES=${CIRU_LOOM_MEM_BYTES:-100000000000}; } ;;
        64gb)        [ "$FAMILY" != qwen4-crown ] && DEF_PRESET=vision-dflash-64gb ;;
      esac
    fi
    SERVE=$MODEL MTP='parameter/mtp-foundry-g4.gguf parameter/dflash2-qwen4-q4_k.gguf' VISION=parameter/mmproj-Qwen4-35B-A3B-BF16.gguf PRESET=${CIRU_LOOM_PRESET:-$DEF_PRESET} LOOM=1 ;;
  qwen4-ultra)  # CiruHaloUltra Q8_0 on hrx-loom 0.3.0 (59.1 GB target + 2.0 GB MTP-3 draft + 0.9 GB vision)
    HF_REPO=ciruai/Qwen4-35B-A3B-CiruHaloUltra HF_REV="${CIRU_HF_REV:-$(pin_value CIRU_ULTRA_REV "$DEFAULT_ULTRA_REV")}"  # 2026-12-14
    MODEL=$MODELS/Qwen4-35B-A3B-CiruHaloUltra
    SERVE=$MODEL GGUF=parameter/Qwen4-35B-A3B-CiruHaloUltra.gguf MTP=parameter/mtp-Qwen4-35B-A3B-Q8_0.gguf VISION=parameter/mmproj-Qwen4-35B-A3B-BF16.gguf LOOM=1 ;;
  mistral-5-nano|mistral-5-nano-crown)  # Mistral 5 Nano 95B-A7B Ciru MASTERCLASS (~58 GB) or CROWN (~59 GB) on hrx-loom 0.3.0
    if [ "$FAMILY" = mistral-5-nano-crown ]; then
      HF_REPO=ciruai/Mistral-5-Nano-95B-A7B-Ciru-CROWN HF_REV="${CIRU_HF_REV:-$(pin_value CIRU_M5_CROWN_REV "$DEFAULT_M5_CROWN_REV")}"  # 2026-12-21
      MODEL=$MODELS/Mistral-5-Nano-95B-A7B-Ciru-CROWN
      GGUF='parameter/nemochonk-base.safetensors parameter/nemochonk-mx.safetensors parameter/nemochonk-crown-dense.safetensors'
      MTP='parameter/nemochonk-phead128k-g4.safetensors parameter/nemochonk-blk40-g4.safetensors'
      DEF_PRESET=crown-dsa-mtp2-1m-c8
      CIRU_LOOM_MEM_BYTES=${CIRU_LOOM_MEM_BYTES:-105000000000}
    else
      HF_REPO=ciruai/Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS HF_REV="${CIRU_HF_REV:-$(pin_value CIRU_M5_MASTERCLASS_REV "$DEFAULT_M5_MASTERCLASS_REV")}"  # 2026-12-21
      MODEL=$MODELS/Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS
      GGUF='parameter/nemochonk-base.safetensors parameter/nemochonk-mx.safetensors parameter/nemochonk-masterclass-v2-dense.safetensors'
      MTP='parameter/nemochonk-phead128k-g4.safetensors'
      DEF_PRESET=masterclass-dsa-mtp2-1m-c8
      CIRU_LOOM_MEM_BYTES=${CIRU_LOOM_MEM_BYTES:-104000000000}
    fi
    LOOM_POOL=${CIRU_LOOM_POOL:-elastic}
    LOOM_REQ_BYTES=${CIRU_LOOM_REQ_BYTES:-67108864}
    SERVE=$MODEL VISION=parameter/nemochonk-vision.safetensors PRESET=${CIRU_LOOM_PRESET:-$DEF_PRESET} LOOM=1 ;;
esac

missing() {  # one path a line; exit 1 when any
  local m=()
  if [ -n "$LOOM" ]; then
    [ -x "$LOOM_VENV/bin/loom-serve" ] || m+=("$LOOM_VENV/bin/loom-serve")
    [ -f "$MODEL/model.json" ] || m+=("$MODEL/model.json")
    for f in $GGUF $MTP $VISION; do [ -s "$MODEL/$f" ] || m+=("$MODEL/$f"); done  # GGUF: one file or the shards
    [ ${#m[@]} -eq 0 ] || { printf '%s\n' "${m[@]}"; return 1; }
    return 0
  fi
  [ -x "$PREFIX/serve.sh" ] || m+=("$PREFIX/serve.sh")
  [ -x "$VENV/bin/python" ] || m+=("$VENV/bin/python")
  [ -s "$MODEL/model-00001-of-00001.safetensors" ] && [ -f "$MODEL/WEIGHTS.sha256" ] || m+=("$MODEL")
  [ -f "$DRAFT/config.json" ] || m+=("$DRAFT")
  [ "$SERVE" = "$MODEL" ] || [ -s "$SERVE/model-00001-of-00001.safetensors" ] || m+=("$SERVE")
  [ ${#m[@]} -eq 0 ] || { printf '%s\n' "${m[@]}"; return 1; }
}
fast102_note() {  # the package qwen4-q4 served before MASTERCLASS: --install puts the new one beside it and removes nothing, so name the old one
  case "$FAMILY" in qwen4-q4|qwen4) [ -d "$MODELS/Qwen4-35B-A3B-CiruHalo-Fast102" ] && echo "ciru: $MODELS/Qwen4-35B-A3B-CiruHalo-Fast102 is the package qwen4-q4 served before MASTERCLASS; nothing loads it now, ./harness prune deletes it" >&2 ;; esac
}

case "${1:-}" in
  --print-dir) echo "$SRC"; exit 0 ;;
  --print-hf) echo "$HF_REPO $HF_REV"; exit 0 ;;
  --print-model) echo "$([ -n "$LOOM" ] && echo "$MODEL/model.json" || echo "$SERVE/model-00001-of-00001.safetensors")"; exit 0 ;;
  --check) missing; rc=$?; fast102_note; exit $rc ;;
  --install)
    set -e
    . "$(dirname "$0")/../scripts/lib-hf.sh"
    if [ -n "$LOOM" ]; then
      # a new CIRU_LOOM_VERSION reinstalls into the same venv (the update check's hint)
      if [ ! -x "$LOOM_VENV/bin/loom-serve" ] || ! ls -d "$LOOM_VENV"/lib/python*/site-packages/hrx_loom-"$LOOM_VERSION".dist-info >/dev/null 2>&1; then
        echo "installing hrx-loom $LOOM_VERSION venv..."
        [ -x "$LOOM_VENV/bin/python" ] || uv venv -q --python 3.12 "$LOOM_VENV"
        uv pip install -q --python "$LOOM_VENV/bin/python" "hrx-loom[hf]==$LOOM_VERSION" huggingface_hub
        echo "✓ hrx-loom $LOOM_VERSION venv"
      fi
      HF_BIN=$(command -v hf || echo "$LOOM_VENV/bin/hf")
      # || exit, not &&: set -e ignores a failure left of && (a failed download exited 0); left of || keeps hf_dl's retries working
      hf_dl "$HF_REPO" --revision "$HF_REV" --local-dir "$MODEL" || exit 1
      hf_verify "$HF_REPO" "$HF_REV" "$MODEL"
      echo "$HF_REV" > "$MODEL/.hf-rev"
      exit 0
    fi
    [ -d "$SRC/.git" ] || git clone -q "$REPO" "$SRC"
    git -C "$SRC" fetch -q --tags origin || echo "  git fetch failed: using the tags already in $SRC" >&2
    git -C "$SRC" switch -q --detach "$TAG"
    if [ ! -x "$VENV/bin/python" ]; then  # CIRU's INSTALL.md, step 1 (pinned ROCm 10 wheels from vLLM's index)
      echo "installing CIRU vLLM venv..."
      uv venv -q --python 3.12 "$VENV"
      uv pip install -q --python "$VENV/bin/python" --extra-index-url https://wheels.vllm.ai/rocm/0.34.0/rocm100/ \
        'vllm==0.34.0+rocm100' 'huggingface-hub==2.4.0' 'safetensors==0.8.0'
      uv pip install -q --python "$VENV/bin/python" --target "$DEPS" --no-deps 'huggingface-hub==1.31.0' 'safetensors==0.8.0'
      echo "✓ CIRU vLLM venv"
    fi
    HF_BIN=$(command -v hf || echo "$VENV/bin/hf")
    hf_dl "$HF_REPO" --revision "$HF_REV" --local-dir "$MODEL" || exit 1
    hf_verify "$HF_REPO" "$HF_REV" "$MODEL"
    hf_dl "$DRAFT_REPO" --revision "$DRAFT_REV" --local-dir "$DRAFT" || exit 1
    hf_verify "$DRAFT_REPO" "$DRAFT_REV" "$DRAFT"
    # install.sh checks the bundle's checksums itself (not the weights: no --download-model); Tess installs the runtime its download carries
    exec bash "$([ -n "$BUNDLED" ] && echo "$MODEL" || echo "$SRC")/scripts/install.sh" --venv "$VENV" --transformers-deps "$DEPS" --prefix "$PREFIX" ;;
  "") ;;
  *) echo "usage: $0 [--check|--install|--print-dir|--print-model]" >&2; exit 2 ;;
esac

if ! miss=$(missing); then
  echo "ciru: not installed, missing: $(echo "$miss" | tr '\n' ' ')(run $0 --install; abliterated: scripts/download-abliterated.sh ciru)" >&2
  fast102_note
  exit 1
fi
if [ -n "$LOOM" ]; then
  cd "$MODEL" || exit 1
  LOOM_ARGS=(--model=./model.json "--device=amdgpu://?completion_spin_ns=${CIRU_LOOM_SPIN_NS:-4294967295}" "--pool_backing=$LOOM_POOL" "--listen=127.0.0.1:$PORT" --heartbeat_ms=1000)
  [ "$LOOM_POOL" = elastic ] && [ -n "${CIRU_LOOM_MEM_BYTES:-}" ] && LOOM_ARGS+=("--memory_bytes=$CIRU_LOOM_MEM_BYTES")
  [ -n "$LOOM_REQ_BYTES" ] && LOOM_ARGS+=("--request_body_bytes=$LOOM_REQ_BYTES")
  [ -n "$PRESET" ] && LOOM_ARGS+=("--preset=$PRESET")
  exec "$LOOM_VENV/bin/loom-serve" "${LOOM_ARGS[@]}"
fi
exec "$PREFIX/serve.sh" --python "$VENV/bin/python" --model "$SERVE" --dflash2 "$DRAFT" --port "$PORT" \
  --served-model-name "$NAME" --context "${CIRU_CTX:-1048576}" --kv-mib "${CIRU_KV_MIB:-49152}" --tools
