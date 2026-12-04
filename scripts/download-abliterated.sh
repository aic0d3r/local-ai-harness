#!/usr/bin/env bash
# Fetch the abliterated weights the launchers use when the saved weights choice is "abliterated"
# (docs/ENGINES.md#abliterated-models). Resumable; asks first unless --yes; exits 1 on abort/failure.
#   scripts/download-abliterated.sh halogen|gufo|llamacpp|ciru [--yes]
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/scripts/lib-hf.sh"
. "$REPO/scripts/lib-prompt.sh"
ENG=${1:-}
case "$ENG" in
  halogen)
    STOCK=$(bash "$REPO/server/start-halogen.sh" --print-stock)
    [ -n "$STOCK" ] || { echo "  the stock halogen files come first (tokenizer, n-gram table, npu/): scripts/download-halogen.sh" >&2; exit 1; }
    DIR=$(dirname "$STOCK"); GB=89; WANT="$DIR/qwen38-flash-next-v2-abliterated.hgn"
    # r2: the release with published quality/speed results; the newer main file is not inference-validated
    ARGS=(Quat3rnion/halogen-qwen3.8-flash-next-v2-abliterated qwen38-flash-next-v2-abliterated.hgn
          --revision e7783c5822dfda2785a0f5b435abf54df89fe8ee) ;;
  gufo)
    WANT=$(GUFO_WEIGHTS=abliterated bash "$REPO/server/start-gufo-flashnext.sh" --print-model)
    DIR=$(dirname "$WANT"); GB=117  # 112 weights + the MTP head and vision projector if missing
    # pinned to the commit current on 2026-09-30 (a third-party repo: a later push must not change what runs); GUFO_ABLITERATED_REV overrides
    ARGS=(brainnxdomain/Qwen3.8-Flash-Next-Uncensored-Gufo-GGUF --include '*.gguf' --revision "${GUFO_ABLITERATED_REV:-c706902043613af036f996682ce25b7c12270d16}")
    ROOT=$(dirname "$DIR"); MTP=mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf ;;
  llamacpp)
    # huihui's v2 abliteration as a rank-1 LoRA over the stock GGUF (server/start-qwen36.sh loads it with --lora)
    WANT=$(LLAMACPP_FAMILY=flash-next bash "$REPO/server/start-qwen36.sh" --print-lora)
    DIR=$(dirname "$WANT"); GB=1
    # pinned (third-party repo: a later push must not change what runs); LLAMACPP_LORA_REV overrides
    ARGS=(nazeshinjite/Qwen3.8-Flash-Next-Abliterated-LoRA "$(basename "$WANT")" --revision "${LLAMACPP_LORA_REV:-dee8e0177e4e61efdaa3fb7128c40d6ab7a085d4}") ;;
  ciru)
    # not a download: ~270 MB of SC117's edit patched into a copy of the stock CIRU folder (scripts/ciru-abliterate.py)
    WANT=$(CIRU_WEIGHTS=abliterated bash "$REPO/server/start-ciru.sh" --print-model); DIR=$(dirname "$WANT")
    STOCK=$(dirname "$(CIRU_WEIGHTS=stock bash "$REPO/server/start-ciru.sh" --print-model)")
    [ -f "$WANT" ] && { echo "  already there: $DIR"; exit 0; }
    AVAIL=$(free_gb "$DIR")
    echo "  builds $DIR: the stock CIRU weights plus SC117's abliterated attention (~270 MB download, 19 GB written${AVAIL:+, free: ${AVAIL} GB})"
    [ "${AVAIL:-999}" -lt 21 ] && { echo "  only ${AVAIL} GB free - free up at least 21 GB first" >&2; exit 1; }
    if [ "${2:-}" != --yes ]; then prompt_yn "build it now?" n || { echo "  aborted" >&2; exit 1; }; fi
    exec python3 "$REPO/scripts/ciru-abliterate.py" "$STOCK" "$DIR" ;;
  *) echo "usage: $0 halogen|gufo|llamacpp|ciru [--yes]" >&2; exit 1 ;;
esac
# gufo also needs the shared MTP head beside the weights folder (the launcher's --mtp-model)
# the weights against the repo's own sizes + sha256: the named files (halogen, llamacpp), or every .gguf that is there (gufo's
# folder holds only these)
VR=main; VF=(); i=1
while [ "$i" -lt "${#ARGS[@]}" ]; do
  case "${ARGS[$i]}" in --revision) VR=${ARGS[$((i+1))]}; i=$((i+2)) ;; --*) i=$((i+2)) ;; *) VF+=("${ARGS[$i]}"); i=$((i+1)) ;; esac
done
SHARDS=("$WANT")
if [ "$ENG" = gufo ] && [[ "$WANT" =~ -00001-of-0*([0-9]+)\.gguf$ ]]; then
  for n in $(seq 2 "${BASH_REMATCH[1]}"); do
    SHARDS+=("${WANT/-00001-of-/-$(printf %05d "$n")-of-}")
  done
  VF=("${SHARDS[@]##*/}")
fi
have_shards=1
for s in "${SHARDS[@]}"; do [ -f "$s" ] || { have_shards=0; break; }; done
verify_there(){ hf_verify "${ARGS[0]}" "$VR" "$DIR" ${VF[@]:+--require "${VF[@]}"} 2>&1; }
if [ "$have_shards" = 1 ] && { [ "$ENG" != gufo ] || [ -f "$ROOT/$MTP" ]; }; then
  # whole as well as there: a file a killed download or a bad disk left short used to pass as complete, and the engine then
  # failed to load without exiting. An untouched file is not hashed again (.hf-verified.json); offline the check passes
  if OUT=$(verify_there); then echo "  already there: $WANT (verified)"; exit 0; fi
  echo "  $WANT is there but does not match the repo - delete the file named and re-run:" >&2; echo "$OUT" | sed 's/^/  /' >&2; exit 1
fi
[ "$ENG" = gufo ] && [ "$have_shards" = 1 ] && GB=5  # weights there, only the gufo sidecars left
mkdir -p "$DIR"
AVAIL=$(df -BG --output=avail "$DIR" 2>/dev/null | tail -1 | tr -dc '0-9')
echo "  required download: ~$GB GB into $DIR${AVAIL:+ (free: ${AVAIL} GB)}"
if [ "${2:-}" != --yes ]; then
  prompt_yn "download now?" n || { echo "  aborted" >&2; exit 1; }
fi
# a resume only needs the part still missing; $DIR also holds the stock files, so count just hf partials and, for gufo, the
# shards already finished (3 of 4 done needs ~30 GB, not the whole 117)
HAVE_GB=$(du -scBG "$DIR"/.cache/huggingface/download/*.incomplete 2>/dev/null | tail -1 | cut -f1 | tr -dc 0-9)
DONE=(); [ "$ENG" = gufo ] && [ "$have_shards" = 0 ] && for s in "${SHARDS[@]}"; do [ -f "$s" ] && DONE+=("$s"); done
DONE_GB=0; [ "${#DONE[@]}" -gt 0 ] && DONE_GB=$(du -cBG "${DONE[@]}" 2>/dev/null | tail -1 | cut -f1 | tr -dc 0-9)
NEED=$((GB + 5 - ${HAVE_GB:-0} - ${DONE_GB:-0}))
[ "${AVAIL:-999}" -lt "$NEED" ] && { echo "  only ${AVAIL} GB free - free up at least $NEED GB first" >&2; exit 1; }
HF_BIN="$(command -v hf || command -v huggingface-cli || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null || true)"
if [ -z "$HF_BIN" ]; then
  echo "  no hf cli found - bootstrapping a venv (~40 MB) ..."
  python3 -m venv "$HOME/.hf-venv" 2>/dev/null && "$HOME/.hf-venv/bin/pip" install -q -U huggingface_hub 2>/dev/null \
    && HF_BIN="$HOME/.hf-venv/bin/hf" || { echo "  could not bootstrap the hf downloader - install huggingface_hub and re-run" >&2; exit 1; }
fi
echo "  downloading (resumable - re-run if interrupted) ..."
if ! hf_dl "${ARGS[@]}" --local-dir "$DIR"; then
  [ "$ENG" = gufo ] && echo "  the gufo repo is gated: accept its terms on huggingface.co/brainnxdomain/Qwen3.8-Flash-Next-Uncensored-Gufo-GGUF, then: $HF_BIN auth login" >&2
  echo "  download failed/incomplete - re-run to resume" >&2; exit 1
fi
hf_verify "${ARGS[0]}" "$VR" "$DIR" ${VF[@]:+--require "${VF[@]}"} \
  || { echo "  a downloaded file does not match the repo - delete the file(s) named above and re-run" >&2; exit 1; }
# gufo sidecars from the stock repo when this box never had the stock gufo setup: MTP head + vision projector
if [ "$ENG" = gufo ]; then
  if [ ! -f "$ROOT/$MTP" ]; then
    hf_dl unsloth/Qwen3.8-Flash-Next-GGUF "MTP/$MTP" --local-dir "$ROOT" && mv "$ROOT/MTP/$MTP" "$ROOT/$MTP" \
      || { echo "  MTP head download failed - re-run to resume" >&2; exit 1; }
  fi
  [ -f "$ROOT/mmproj-BF16.gguf" ] || hf_dl unsloth/Qwen3.8-Flash-Next-GGUF mmproj-BF16.gguf --local-dir "$ROOT" \
    || echo "  vision projector download failed (text still works) - re-run to retry" >&2
fi
# gufo finds the vision projector beside the target: link the stock one in (same disk, no copy)
if [ "$ENG" = gufo ] && [ -f "$DIR/../mmproj-BF16.gguf" ] && [ ! -e "$DIR/mmproj-BF16.gguf" ]; then
  ln "$DIR/../mmproj-BF16.gguf" "$DIR/mmproj-BF16.gguf" 2>/dev/null || true
fi
[ -f "$WANT" ] || { echo "  download finished but $WANT is missing" >&2; exit 1; }
echo "  download complete"
