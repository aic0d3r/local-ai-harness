#!/usr/bin/env bash
# Kyojin (Yamz-Labs/kyojin, ghcr.io/yamz-labs/kyojin-glm) serving EXL3 packs on :8092 by default:
#   glm-5.3-flash (default, ~100 GB), flash-next (Qwen3.8-Flash-Next, ~95 GB), mimo-2.6-flash (MiMo-V2.6-Flash-MOPD, ~107 GB).
# Picked by KYOJIN_FAMILY, else the wizard's saved model answer (harness-model).
# Prebuilt container targets AMD Strix Halo (gfx1151 ROCm, 128 GB); ~95-107 GB EXL3 weights + ~3 GB image download (~11 GB on disk).
# First start compiles HIP/Triton kernels (~4 min) into KYOJIN_CACHE_DIR (~/.cache/kyojin) and reuses them on later starts.
set -u
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
AGENT="${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}"
SAVED_MODELS=$(cat "$AGENT/harness-models-dir" 2>/dev/null || true)
BASE="${KYOJIN_MODELS:-${SAVED_MODELS:-$([ -d "$HOME/LLMBench/models" ] && echo "$HOME/LLMBench/models" || echo "$HOME/models")}}"
FAMILY="${KYOJIN_FAMILY:-$(cat "$AGENT/harness-model" 2>/dev/null || true)}"
case "$FAMILY" in
  flash-next|qwen)
    KMODEL_DEF=qwen; MDIR_DEF="$BASE/qwen3.8-flash-next-exl3"
    HF_DEF="yamz-labs/Qwen3.8-Flash-Next-EXL3-Yamz"; PACK_GB=96; LABEL="Qwen3.8-Flash-Next" ;;
  mimo-2.6-flash|mimo)
    KMODEL_DEF=mimo; MDIR_DEF="$BASE/mimo-2.6-flash"
    HF_DEF="yamz-labs/MiMo-V2.6-Flash-MOPD-EXL3-Yamz"; PACK_GB=108; LABEL="MiMo-V2.6-Flash-MOPD" ;;
  *)
    KMODEL_DEF=glm; MDIR_DEF="$BASE/glm-5.3-flash"
    HF_DEF="yamz-labs/GLM-5.3-Flash-EXL3-Yamz"; PACK_GB=101; LABEL="GLM-5.3-Flash" ;;
esac
KMODEL="${KYOJIN_MODEL:-$KMODEL_DEF}"
MDIR="${KYOJIN_MODEL_DIR:-$MDIR_DEF}"
HF_REPO="${KYOJIN_HF_REPO:-$HF_DEF}"

DEFAULT_VERSION=1.9.3
DEFAULT_DIGEST=sha256:a2803c6a4410be6538f07217772da55e5fe0c14a057ae9cde6f38faea76df7ac
. "$REPO/scripts/lib-pins.sh"
if [ -n "${KYOJIN_IMAGE:-}" ]; then
  :
elif [ -n "${KYOJIN_VERSION:-}" ] || [ "${KYOJIN_FLOAT:-}" = 1 ]; then
  KYOJIN_IMAGE="ghcr.io/yamz-labs/kyojin-glm:${KYOJIN_VERSION:-$DEFAULT_VERSION}"
else
  KYOJIN_IMAGE="ghcr.io/yamz-labs/kyojin-glm@$(pin_value KYOJIN_DIGEST "$DEFAULT_DIGEST")"
fi

case "${1:-}" in
  --print-dir|--print-model) echo "$MDIR"; exit 0 ;;
  --print-image) echo "$KYOJIN_IMAGE"; exit 0 ;;
esac

check_pack() {
  python3 - "$MDIR" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
cfg, idx = p / "config.json", p / "model.safetensors.index.json"
if not cfg.is_file() or not idx.is_file():
    sys.exit(1)
try:
    names = sorted(set(json.loads(idx.read_text(encoding="utf-8"))["weight_map"].values()))
except (OSError, ValueError, KeyError):
    sys.exit(1)
sys.exit(0 if names and all((p / n).is_file() for n in names) else 1)
PY
}

if [ "${1:-}" = --check ]; then
  check_pack && exit 0
  echo "Kyojin $LABEL pack not found or incomplete in $MDIR - get it: $0 --install" >&2
  exit 1
fi

# space_ok: enough disk for what is still missing (weights already on disk and a pulled image count); setup asks this before its questions
space_ok() {
  . "$REPO/scripts/lib-hf.sh"
  local avail have img=11 need
  avail=$(free_gb "$MDIR")
  have=$(du -sBG "$MDIR" 2>/dev/null | cut -f1 | tr -dc '0-9')
  docker image inspect "$KYOJIN_IMAGE" >/dev/null 2>&1 && img=0
  need=$((PACK_GB + img + 4 - ${have:-0}))
  [ "${avail:-999}" -ge "$need" ] && return 0
  echo "only ${avail} GB free in $MDIR - $LABEL + Kyojin still need ~${need} GB there; free $((need - avail)) GB, or put it on a bigger disk: KYOJIN_MODELS=/path/to/dir ./setup.sh" >&2
  return 1
}

[ "${1:-}" = --check-space ] && { space_ok; exit $?; }

if [ "${1:-}" = --install ]; then
  space_ok || exit 1
  hf_bin || exit 1
  mkdir -p "$MDIR"
  echo "  downloading $HF_REPO (~${PACK_GB} GB, resumable) into $MDIR ..."
  hf_dl "$HF_REPO" --local-dir "$MDIR" || { echo "download failed/incomplete - re-run to resume" >&2; exit 1; }
  check_pack || { echo "download incomplete (missing shards) - re-run to resume" >&2; exit 1; }
  hf_verify "$HF_REPO" main "$MDIR" || exit 1
  if ! docker image inspect "$KYOJIN_IMAGE" >/dev/null 2>&1; then
    echo "  pulling $KYOJIN_IMAGE (~3 GB) ..."
    docker pull "$KYOJIN_IMAGE" || exit 1
  fi
  exit 0
fi

check_pack || {
  echo "Kyojin $LABEL pack not found or incomplete in $MDIR - get it: $0 --install" >&2
  exit 1
}

PORT="${KYOJIN_PORT:-8092}"
CTX="${KYOJIN_CTX:-${CONTEXT:-131072}}"
CACHE_DIR="${KYOJIN_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/kyojin}"
mkdir -p "$CACHE_DIR"
RENDER_GID=$(getent group render | cut -d: -f3); VIDEO_GID=$(getent group video | cut -d: -f3)
# KYOJIN_MODEL_ID left unset uses Kyojin's per-family default (glm-5.3-exl3, Qwen3.8-Flash-Yamz, MiMo-2.6-EXL3), matching profiles.json catalog[*].served
exec docker run --rm -i \
  --device /dev/kfd --device /dev/dri \
  --group-add "${RENDER_GID:-44}" --group-add "${VIDEO_GID:-99}" \
  --security-opt seccomp=unconfined --ipc=host --ulimit memlock=-1:-1 \
  -v "$MDIR":/models:ro \
  -v "$CACHE_DIR":/root/.cache \
  -e PORT="$PORT" \
  -e CONTEXT="$CTX" \
  -e KYOJIN_MODEL="$KMODEL" \
  -e KYOJIN_DOWNLOAD=0 \
  ${KYOJIN_MODEL_ID:+-e "KYOJIN_MODEL_ID=$KYOJIN_MODEL_ID"} \
  -p "127.0.0.1:$PORT:$PORT" \
  "$KYOJIN_IMAGE" "$@"
