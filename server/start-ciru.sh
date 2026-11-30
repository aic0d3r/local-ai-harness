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
# Other CIRU builds by the saved model answer (harness-model; CIRU_FAMILY overrides), none run here yet:
#   inkling2-mini-unbound  nokeepai's uncensored Unbound v3 on the same v1.7.0 runtime, its own weights folder
#   tess-4.5               migtissera's Tess 4.5 (an Inkling fine-tune) on the v1.6.0 runtime its download bundles
#   ornith-ciru            Ornith 1.5 on CIRU's v4 runtime: its own download, runtime and serve.sh (served as ciru-halo-agent)
set -u
ENGINES=$([ -d "$HOME/LLMBench/engines" ] && echo "$HOME/LLMBench/engines" || echo "$HOME/coding")
MODELS=${CIRU_MODELS:-$([ -d "$HOME/LLMBench/models" ] && echo "$HOME/LLMBench/models" || echo "$HOME/models")}
SRC=${CIRU_DIR:-$ENGINES/ciru-inkling}
TAG=${CIRU_TAG:-v1.7.0}
VENV=${CIRU_VENV:-$HOME/.venvs/inkling-halo}
DEPS=$HOME/.local/share/inkling-halo/transformers-deps
PREFIX=$HOME/.local/opt/inkling-halo-$TAG
MODEL=$MODELS/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151
PI_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
WEIGHTS=${CIRU_WEIGHTS:-$(cat "$PI_DIR/harness-weights" 2>/dev/null)}
SERVE=$MODEL; [ "$WEIGHTS" = abliterated ] && SERVE=$MODEL-abliterated
DRAFT=$MODELS/Inkling-2-Mini-DFlash2
PORT=${CIRU_PORT:-18753}
REPO=https://github.com/ciru-ai/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151.git
HF_REPO=jcbtc/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151 NAME=ciru-inkling-2-mini BUNDLED=
FAMILY=${CIRU_FAMILY:-$(cat "$PI_DIR/harness-model" 2>/dev/null)}
case "$FAMILY" in
  inkling2-mini-unbound)  # an uncensored build already: the weights answer does not apply
    HF_REPO=jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Halo-Agent-gfx1151 MODEL=$MODELS/Inkling-2-Mini-Unbound-v3-CIRU-Halo
    SERVE=$MODEL NAME=ciru-inkling-2-mini-unbound ;;
  tess-4.5)  # its own v1.6.0 runtime, installed from the download (scripts/install.sh), into its own prefix
    HF_REPO=jcbtc/Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151 MODEL=$MODELS/Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151
    SERVE=$MODEL NAME=ciru-tess-4.5 PREFIX=$HOME/.local/opt/tess-4.5-halo-v1.6.0 BUNDLED=1 ;;
  ornith-ciru)
    OD=$MODELS/Ornith1.5-Ciru-Halo-Agent
    case "${1:-}" in
      --print-dir) echo "$SRC"; exit 0 ;;
      --print-model) echo "$OD/bundle/models/target"; exit 0 ;;
      --check) m=(); [ -f "$OD/bundle/models/target/config.json" ] || m+=("$OD/bundle/models/target")
               [ -x "$OD/installed-runtime/venv/bin/python" ] || m+=("$OD/installed-runtime")
               [ ${#m[@]} -eq 0 ] || { printf '%s\n' "${m[@]}"; exit 1; }; exit 0 ;;
      --install) set -e; . "$(dirname "$0")/../scripts/lib-hf.sh"; HF_BIN=$(command -v hf || echo "$VENV/bin/hf")
                 hf_dl jcbtc/Ornith1.5-Ciru-Halo-Agent-vllm-strix-halo --local-dir "$OD"
                 # its installer refuses an existing folder: a finished runtime is kept, a half-made one has to go first
                 [ -x "$OD/installed-runtime/venv/bin/python" ] || { rm -rf "$OD/installed-runtime"; bash "$OD/runtime/INSTALL-ORNITH-RUNTIME.sh" "$OD/installed-runtime"; }
                 exit 0 ;;
      "") [ -x "$OD/installed-runtime/venv/bin/python" ] || { echo "ciru: Ornith is not installed ($OD): run $0 --install" >&2; exit 1; }
          exec bash "$OD/bundle/serve.sh" --host 127.0.0.1 --port "$PORT" ;;
      *) echo "usage: $0 [--check|--install|--print-dir|--print-model]" >&2; exit 2 ;;
    esac ;;
esac

missing() {  # one path a line; exit 1 when any
  local m=()
  [ -x "$PREFIX/serve.sh" ] || m+=("$PREFIX/serve.sh")
  [ -x "$VENV/bin/python" ] || m+=("$VENV/bin/python")
  [ -s "$MODEL/model-00001-of-00001.safetensors" ] && [ -f "$MODEL/WEIGHTS.sha256" ] || m+=("$MODEL")
  [ -f "$DRAFT/config.json" ] || m+=("$DRAFT")
  [ "$SERVE" = "$MODEL" ] || [ -s "$SERVE/model-00001-of-00001.safetensors" ] || m+=("$SERVE")
  [ ${#m[@]} -eq 0 ] || { printf '%s\n' "${m[@]}"; return 1; }
}

case "${1:-}" in
  --print-dir) echo "$SRC"; exit 0 ;;
  --print-model) echo "$SERVE/model-00001-of-00001.safetensors"; exit 0 ;;
  --check) missing; exit ;;
  --install)
    set -e
    . "$(dirname "$0")/../scripts/lib-hf.sh"
    [ -d "$SRC/.git" ] || git clone -q "$REPO" "$SRC"
    git -C "$SRC" fetch -q --tags origin && git -C "$SRC" switch -q --detach "$TAG"
    if [ ! -x "$VENV/bin/python" ]; then  # CIRU's INSTALL.md, step 1 (pinned ROCm 10 wheels from vLLM's index)
      uv venv --python 3.12 "$VENV"
      uv pip install --python "$VENV/bin/python" --extra-index-url https://wheels.vllm.ai/rocm/0.34.0/rocm100/ \
        'vllm==0.34.0+rocm100' 'huggingface-hub==2.4.0' 'safetensors==0.8.0'
      uv pip install --python "$VENV/bin/python" --target "$DEPS" --no-deps 'huggingface-hub==1.31.0' 'safetensors==0.8.0'
    fi
    HF_BIN=$(command -v hf || echo "$VENV/bin/hf")
    hf_dl "$HF_REPO" --local-dir "$MODEL"
    hf_dl incoai/Inkling-2-Mini-DFlash2 --local-dir "$DRAFT"
    # install.sh checks the bundle and weight checksums itself; Tess installs the runtime its download carries
    exec bash "$([ -n "$BUNDLED" ] && echo "$MODEL" || echo "$SRC")/scripts/install.sh" --venv "$VENV" --transformers-deps "$DEPS" --prefix "$PREFIX" ;;
  "") ;;
  *) echo "usage: $0 [--check|--install|--print-dir|--print-model]" >&2; exit 2 ;;
esac

if ! miss=$(missing); then
  echo "ciru: not installed, missing: $(echo "$miss" | tr '\n' ' ')(run $0 --install; abliterated: scripts/download-abliterated.sh ciru)" >&2
  exit 1
fi
exec "$PREFIX/serve.sh" --python "$VENV/bin/python" --model "$SERVE" --dflash2 "$DRAFT" --port "$PORT" \
  --served-model-name "$NAME" --context "${CIRU_CTX:-1048576}" --kv-mib "${CIRU_KV_MIB:-49152}" --tools
