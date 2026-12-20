#!/usr/bin/env bash
# Fetch the stock weights gufo and Strata share: Unsloth's UD-Q4_K_XL GGUF (4 shards, the last one is the n-gram
# table) from unsloth/Qwen3.8-Flash-Next-GGUF, plus gufo's shared Q8 MTP head and the vision projector when missing.
# Default revision is Unsloth Dynamic v3.1 commit d9620119 (the one gufo 0.31.0 and Strata 0.2.11+ name; `main` has
# moved on since); UNSLOTH_REV=main or another commit overrides. The commit actually fetched is written to <engine dir>/UD-Q4_K_XL/.unsloth-revision. Resumable; asks first
# unless --yes; exits 1 on abort/failure. Not gated.
#   scripts/download-stock.sh [--yes]        folder: ENGINE_DIR, else ~/models/qwen38-flash-next (or ~/LLMBench/models/qwen38-flash-next when that exists)
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/scripts/lib-hf.sh"
. "$REPO/scripts/lib-prompt.sh"
WANT=$(GUFO_WEIGHTS=stock bash "$REPO/server/start-gufo-flashnext.sh" --print-model)  # .../UD-Q4_K_XL/<shard 1>
DIR=$(dirname "$WANT"); ROOT=$(dirname "$DIR"); Q=$(basename "$DIR")   # GUFO_QUANT / the hardware pick can name another quant
MTP=mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf
# verify-hf checks repo-relative paths under ROOT; keep a hard link at MTP/<file> so the root copy gufo reads is verified too
link_mtp(){ [ -f "$ROOT/$MTP" ] || return 0; mkdir -p "$ROOT/MTP" && ln -f "$ROOT/$MTP" "$ROOT/MTP/$MTP" 2>/dev/null || true; }
SHARDS=$(basename "$WANT" | sed -E 's/.*-of-0*([0-9]+)\.gguf/\1/')
GB=$(python3 "$REPO/setup/harness.py" quant-info "$Q") || exit 1   # UD-Q4_K_XL: 103.7 GiB of shards; the MTP head (2.6 GB) and projector (0.9 GB) come on top
HAVE=$(ls "$DIR"/Qwen3.8-Flash-Next-$Q-0000?-of-0000$SHARDS.gguf 2>/dev/null | wc -l)
REV="${UNSLOTH_REV:-$UNSLOTH_FN_REV}"
R=unsloth/Qwen3.8-Flash-Next-GGUF
if [ "$HAVE" = "$SHARDS" ] && [ -f "$ROOT/$MTP" ] && [ -f "$ROOT/mmproj-BF16.gguf" ]; then
  # whole as well as there: a file a killed download or a bad disk left short used to pass as complete, and gufo then
  # failed to load without exiting. An untouched file is not hashed again (.hf-verified.json); offline the check passes
  link_mtp
  if OUT=$(hf_verify "$R" "$REV" "$ROOT" --require "$Q/" mmproj-BF16.gguf "MTP/$MTP" 2>&1); then echo "  already there: $DIR (verified)"; exit 0; fi
  echo "  a file in $DIR does not match the repo - delete the file named and re-run:" >&2; echo "$OUT" | sed 's/^/  /' >&2; exit 1
fi
mkdir -p "$DIR"
AVAIL=$(df -BG --output=avail "$DIR" 2>/dev/null | tail -1 | tr -dc '0-9')
echo "  required download: ~$GB GB into $DIR ($R @ $REV)${AVAIL:+ (free: ${AVAIL} GB)}"
if [ "${1:-}" != --yes ]; then
  prompt_yn "download now?" n || { echo "  aborted" >&2; exit 1; }
fi
# a resume only needs the part still missing: the finished shards, and hf's partial files, which it keeps under $ROOT/.cache
HAVE_GB=$(du -scBG "$DIR" "$ROOT/.cache/huggingface/download/$Q" 2>/dev/null | tail -1 | cut -f1 | tr -dc 0-9)
NEED=$((GB + 5 - ${HAVE_GB:-0}))
[ "${AVAIL:-999}" -lt "$NEED" ] && { echo "  only ${AVAIL} GB free - free up at least $NEED GB first" >&2; exit 1; }
hf_bin || exit 1
echo "  downloading (resumable - re-run if interrupted) ..."
hf_dl "$R" --revision "$REV" --include "$Q/*" --local-dir "$ROOT" \
  || { echo "  download failed/incomplete - re-run to resume" >&2; exit 1; }
if [ ! -f "$ROOT/$MTP" ]; then
  hf_dl "$R" --revision "$REV" "MTP/$MTP" --local-dir "$ROOT" \
    && { mkdir -p "$ROOT/MTP"; ln -f "$ROOT/MTP/$MTP" "$ROOT/$MTP" 2>/dev/null || cp -f "$ROOT/MTP/$MTP" "$ROOT/$MTP"; } \
    || { echo "  MTP head download failed - re-run to resume" >&2; exit 1; }
fi
link_mtp
[ -f "$ROOT/mmproj-BF16.gguf" ] || hf_dl "$R" --revision "$REV" mmproj-BF16.gguf --local-dir "$ROOT" \
  || echo "  vision projector download failed (text still works) - re-run to retry" >&2
# gufo finds the vision projector beside the target: link the shared one in (same disk, no copy)
[ -f "$ROOT/mmproj-BF16.gguf" ] && [ ! -e "$DIR/mmproj-BF16.gguf" ] && ln "$ROOT/mmproj-BF16.gguf" "$DIR/mmproj-BF16.gguf" 2>/dev/null
# which Dynamic revision these shards are (main moves; the "preview" label is Unsloth's)
SHA=$(python3 -c "import json,urllib.request as u;print(json.load(u.urlopen('https://huggingface.co/api/models/$R/revision/$REV',timeout=15))['sha'])" 2>/dev/null)
echo "${SHA:-unknown} ($REV, $(date +%F))" > "$DIR/.unsloth-revision"
HAVE=$(ls "$DIR"/Qwen3.8-Flash-Next-$Q-0000?-of-0000$SHARDS.gguf 2>/dev/null | wc -l)
[ "$HAVE" = "$SHARDS" ] && [ -f "$WANT" ] || { echo "  download finished but $HAVE of $SHARDS shards are on disk" >&2; exit 1; }
# the shards (and the projector when it came) against the repo's own sizes + sha256; HF_VERIFY_HASH=0 = sizes only
REQ=("$Q/" "MTP/$MTP"); [ -f "$ROOT/mmproj-BF16.gguf" ] && REQ+=(mmproj-BF16.gguf)
hf_verify "$R" "$REV" "$ROOT" --require "${REQ[@]}" \
  || { echo "  a downloaded file does not match the repo - delete the file(s) named above and re-run" >&2; exit 1; }
echo "  download complete (unsloth @ ${SHA:0:8})"
