#!/usr/bin/env bash
# Bring the stock Qwen4-35B-A3B UD-Q4_K_XL files (shared by strix-llama.cpp, gufo and Strata) to the pinned Unsloth revision
# after an MTP-only update (Qwen's 2026-12-07 one): shard 1's built-in MTP layer (blk.40) is patched in place with Unsloth's
# MTP/graft_mtp.py (~1 GB fetched instead of 24.7 GB), the Q8_0 MTP file is downloaded again (2 GB). Asks first unless --yes.
#   scripts/update-qwen4-mtp.sh [--check|--yes]   --check: exit 1 when an update is due, 0 when current, absent or offline
# Never writes while an engine that reads these files runs. Files in the HF cache (models--*) or Strata's own data dir are left alone.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/scripts/lib-hf.sh"
. "$REPO/scripts/lib-prompt.sh"
R=unsloth/Qwen4-35B-A3B-GGUF
REV=252c8a4e6592fd0e6e9a603f0230eb55eddcbe5c  # = HF_REV in server/start-qwen36.sh and Q4_REV in server/start-gufo-flashnext.sh
SHARD=$(LLAMACPP_FAMILY=qwen4-q4 bash "$REPO/server/start-qwen36.sh" --print-model 2>/dev/null)
[ -n "$SHARD" ] && [ -f "$SHARD" ] && [[ "$SHARD" != */models--*/snapshots/* && "$SHARD" != */Strata-data/* ]] && [ "$(basename "$(dirname "$SHARD")")" = UD-Q4_K_XL ] || exit 0
ROOT=$(dirname "$(dirname "$SHARD")")
S1=UD-Q4_K_XL/$(basename "$SHARD") MTP=MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf
WANT=("$S1"); [ -f "$ROOT/$MTP" ] && WANT+=("$MTP")  # the MTP file only where it was downloaded (gufo uses shard 1's own layer)
hf_verify "$R" "$REV" "$ROOT" --require "${WANT[@]}" >/dev/null 2>&1 && exit 0   # memoized: no re-hash of untouched files
[ "${1:-}" = --check ] && exit 1

BUSY=$(cd "$REPO/setup" && python3 -c 'import hw; print(" ".join(e["engine"] for e in hw.running_engines() if e["engine"] in ("llamacpp", "gufo", "strata")))')
[ -z "$BUSY" ] || { echo "  stop $BUSY first: it reads $ROOT, which this patches in place" >&2; exit 1; }
echo "  Qwen4-35B-A3B in $ROOT: newer MTP at $R@${REV:0:8} (Qwen's 2026-12-07 update; the main weights are unchanged)"
echo "  patches shard 1's MTP layer in place (~1 GB download)${WANT[1]:+ and downloads the Q8_0 MTP file again (2 GB)}"
[ "${1:-}" = --yes ] || prompt_yn "update now?" y || { echo "  skipped" >&2; exit 1; }

PY=python3; python3 -c 'import huggingface_hub' 2>/dev/null || PY="$HOME/.hf-venv/bin/python"
HF_BIN="$(command -v hf || command -v huggingface-cli || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null || true)"
if ! "$PY" -c 'import huggingface_hub' 2>/dev/null || [ -z "$HF_BIN" ]; then
  python3 -m venv "$HOME/.hf-venv" 2>/dev/null && "$HOME/.hf-venv/bin/pip" install -q -U huggingface_hub 2>/dev/null \
    && PY="$HOME/.hf-venv/bin/python" HF_BIN="$HOME/.hf-venv/bin/hf" || { echo "  could not bootstrap huggingface_hub - install it and re-run" >&2; exit 1; }
fi
if ! hf_verify "$R" "$REV" "$ROOT" --require "$S1" >/dev/null 2>&1; then
  G=$(mktemp --suffix=.py); trap 'rm -f "$G"' EXIT
  curl -fsSL "https://huggingface.co/$R/resolve/$REV/MTP/graft_mtp.py" -o "$G" || { echo "  could not fetch graft_mtp.py" >&2; exit 1; }
  # shortcut: graft_mtp.py patches toward the repo's main, not REV; the hf_verify below catches a main that moved on
  "$PY" "$G" "$SHARD" || { echo "  shard 1 is not the previous release (nothing written). Fetch it whole (24.7 GB):" >&2
    echo "    hf download $R $S1 --revision $REV --local-dir $ROOT" >&2; exit 1; }
fi
if [ -n "${WANT[1]:-}" ]; then
  hf_dl "$R" "$MTP" --revision "$REV" --local-dir "$ROOT" || { echo "  MTP file download failed - re-run to resume" >&2; exit 1; }
  # an older layout kept a copy beside MTP/ (gufo's sidecar lookup reads it when MTP/ is absent): same bytes, no second copy
  [ -f "$ROOT/$(basename "$MTP")" ] && ln -f "$ROOT/$MTP" "$ROOT/$(basename "$MTP")"
fi
hf_verify "$R" "$REV" "$ROOT" --require "${WANT[@]}" || exit 1
