#!/usr/bin/env bash
# Sourced by the download scripts (hf_dl needs $HF_BIN: hf_bin finds or installs it). Downloads go over plain HTTP, not Xet: huggingface_hub's Xet path
# does not resume (it rewrites the file from byte 0 on every start, measured: a 46.9 GB shard that died at 94% on an
# expired token, "Cannot send a request, as the client has been closed", restarted at 1 GB), while the HTTP path appends
# to the .incomplete file with a Range request (checked: the partial file grows across restarts). So a dropped
# connection or a re-run costs only what was in flight. HF_HUB_DISABLE_XET=0 turns Xet back on; hf_dl retries 5 times.
# A partial file written by an earlier Xet run may have holes: delete its .incomplete file (under
# <local-dir>/.cache/huggingface/download/) before the first HTTP run.
export HF_HUB_DISABLE_XET="${HF_HUB_DISABLE_XET:-1}"
# Unsloth Dynamic v3.1 of unsloth/Qwen3.8-Flash-Next-GGUF: the commit gufo 0.31.0 and Strata 0.2.11+ name (main has moved on since);
# download-stock.sh and download-abliterated.sh fetch the shards, MTP head and projector from it (UNSLOTH_REV overrides)
UNSLOTH_FN_REV=d96201194f103c906994f283f504209dc8d2a10c
# hf_bin: HF_BIN = the hf cli, else a ~/.hf-venv one installed now; 1 when neither works
hf_bin() {
  HF_BIN="$(command -v hf || command -v huggingface-cli || ls "$HOME/.hf-venv/bin/hf" 2>/dev/null || true)"
  [ -n "$HF_BIN" ] && return 0
  echo "  no hf cli found - bootstrapping a venv (~40 MB) ..."
  python3 -m venv "$HOME/.hf-venv" 2>/dev/null && "$HOME/.hf-venv/bin/pip" install -q -U huggingface_hub 2>/dev/null \
    && HF_BIN="$HOME/.hf-venv/bin/hf" || { echo "  could not bootstrap the hf downloader - install huggingface_hub and re-run" >&2; return 1; }
}
# hf_verify REPO REV DIR [--require NAME...]: size + sha256 against the repo's own file list (scripts/verify-hf.py). Fails only on a
# real mismatch; offline it says so and passes (the download itself already succeeded). HF_VERIFY_HASH=0 = sizes only.
hf_verify() { python3 "$(dirname "${BASH_SOURCE[0]}")/verify-hf.py" "$@"; }
# free_gb PATH: GB free where PATH is (or would be created): df on the nearest existing parent
free_gb() { local p=$1; while [ ! -d "$p" ] && [ "$p" != / ]; do p=$(dirname "$p"); done; df -BG --output=avail "$p" 2>/dev/null | tail -1 | tr -dc '0-9'; }
# On a terminal with --local-dir, hf runs --quiet and scripts/hf-progress.py draws one line (GB, MB/s, time left) instead
# of hf's two bars; without a --dry-run total (older hf, offline) hf's own bars stay.
# Ctrl-C stops it for good. hf's own SIGINT only cancels the files not yet started and lets the running ones finish (whole
# shards, minutes to hours, outliving the wizard that started it), and the retry loop read its exit as a dropped connection.
# So hf runs in the background (where it ignores SIGINT) and the trap ends it with SIGTERM, which stops it at once.
# hf_msgs: hf's stderr under the progress line, each message on a line of its own (it used to run on from the progress
# text). A read timeout and hf's "Trying to resume" after it become one short line; anything else prints as hf wrote it.
hf_msgs() {
  local l errf=${1:-}
  while IFS= read -r l; do
    case $l in
      "Trying to resume download"*|"Still waiting to acquire lock"*) ;;
      "Error while downloading from "*"timed out"*)
        [ -n "$errf" ] && echo 1 > "$errf"
        printf '\r\033[K  ! %s: the server stopped sending; hf resumes it\n' "$(basename "${l%%: *}")" >&2 ;;
      *"429 "*|*"502 "*|*"503 "*|*"504 "*|*"Too Many Requests"*|*"Service Unavailable"*|*"Gateway Time"*|*"ReadTimeout"*|*"ConnectTimeout"*)
        [ -n "$errf" ] && echo 1 > "$errf"
        printf '\r\033[K  %s\n' "$l" >&2 ;;
      *) printf '\r\033[K  %s\n' "$l" >&2 ;;
    esac
  done
}
# Hugging Face's file server stalls at times (0.03 MB/s measured while ModelScope gave 12-32 MB/s): under 5 MB/s for 10 s
# (or on a timeout/429/5xx error), hf stops once and scripts/modelscope.py fetches the files ModelScope has with Hugging
# Face's SHA-256 (checked again after), into hf's own partial files. Once HF stalls, HF_PREFER_MS=1 carries to later hf_dl
# calls in the same run so they try ModelScope first. HF_MODELSCOPE=0 keeps it on Hugging Face.
hf_dl() {
  local n=0 i dir='' total='' pid='' hp='' rc='' b0 b1 t dry_rc ms_rc reason='' errf dryf here
  local switch=${HF_MODELSCOPE:-1} stall_s=${HF_STALL_S:-10} min_mbs=${HF_MIN_MBS:-5} dry_t=${HF_DRYRUN_TIMEOUT:-10} args=("$@")
  here=$(dirname "${BASH_SOURCE[0]}")
  for ((i = 0; i < $#; i++)); do [ "${args[i]}" = --local-dir ] && dir=${args[i+1]:-}; done
  [ -n "$dir" ] || switch=0
  errf=$(mktemp); dryf=$(mktemp)
  trap 'kill -TERM $hp $pid 2>/dev/null; wait $hp 2>/dev/null; rm -f "$errf" "$dryf"; echo "  download stopped; run the same command again to resume" >&2; exit 130' INT TERM HUP
  if [ "$switch" = 1 ] && [ "${HF_PREFER_MS:-0}" = 1 ]; then
    switch=0
    printf '  [ModelScope] trying ModelScope first (Hugging Face stalled earlier in this run)\n' >&2
    python3 "$here/modelscope.py" "$@"; ms_rc=$?
    if [ "$ms_rc" = 0 ]; then rm -f "$errf" "$dryf"; trap - INT TERM HUP; return 0; fi
    [ "$ms_rc" = 2 ] && echo "  [ModelScope] does not have these files; using Hugging Face" >&2
  fi
  while [ "$n" -lt 5 ]; do
    total='' pid='' hp='' rc='' reason=''; : > "$errf"; : > "$dryf"
    dry_rc=0
    if [ -t 2 ] && [ -n "$dir" ]; then
      if command -v timeout >/dev/null 2>&1; then
        timeout "$dry_t" "$HF_BIN" download "$@" --dry-run >"$dryf" 2>/dev/null; dry_rc=$?
      else
        "$HF_BIN" download "$@" --dry-run >"$dryf" 2>/dev/null; dry_rc=$?
      fi
      total=$(sed -n 's/.* totalling \([0-9.]*[KMGT]\?\)\.\?$/\1/p' "$dryf")
    fi
    if [ "$dry_rc" = 124 ] && [ "$switch" = 1 ]; then
      reason="Hugging Face timed out checking files (${dry_t}s)"
    else
      if [ -n "$total" ]; then
        if [ "$switch" = 1 ]; then
          python3 "$here/hf-progress.py" "$dir" "$total" "$stall_s" "$min_mbs" "$dryf" & pid=$!
        else
          python3 "$here/hf-progress.py" "$dir" "$total" 0 0 "$dryf" & pid=$!
        fi
        "$HF_BIN" download "$@" --quiet >/dev/null 2> >(hf_msgs "$errf") & hp=$!
      else
        "$HF_BIN" download "$@" & hp=$!
      fi
      t=0; b0=$(du -sb "$dir" 2>/dev/null | cut -f1)
      while [ "$switch" = 1 ] && kill -0 "$hp" 2>/dev/null; do
        sleep 2; t=$((t + 2))
        if [ -s "$errf" ]; then
          reason="Hugging Face hit a timeout/HTTP error"
          break
        fi
        [ "$t" -lt "$stall_s" ] && continue
        b1=$(du -sb "$dir" 2>/dev/null | cut -f1)
        [ $((${b1:-0} - ${b0:-0})) -ge $((t * min_mbs * 1000000)) ] && { b0=$b1; t=0; continue; }
        reason="Hugging Face sent under ${min_mbs} MB/s for ${stall_s}s"
        break
      done
      if [ -n "$reason" ]; then
        kill -TERM "$hp" 2>/dev/null; wait "$hp" 2>/dev/null
      else
        wait "$hp"; rc=$?
        [ "$rc" != 0 ] && [ "$switch" = 1 ] && reason="Hugging Face failed (exit $rc)"
      fi
      [ -n "$pid" ] && { kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; pid=; }
    fi
    if [ -n "$reason" ]; then
      switch=0
      printf '\r\033[K  ! %s: trying ModelScope (SHA-256 verified against Hugging Face)\n' "$reason" >&2
      python3 "$here/modelscope.py" "$@"; ms_rc=$?
      [ "$ms_rc" != 1 ] && export HF_PREFER_MS=1
      if [ "$ms_rc" = 0 ]; then rm -f "$errf" "$dryf"; trap - INT TERM HUP; return 0; fi
      [ "$ms_rc" = 2 ] && echo "  [ModelScope] does not have these files; back to Hugging Face" >&2
      continue  # hf again: it finds ModelScope's files done and fetches the rest
    fi
    if [ "$rc" = 0 ]; then rm -f "$errf" "$dryf"; trap - INT TERM HUP; return 0; fi
    n=$((n + 1))
    [ "$n" -lt 5 ] && { echo "  download interrupted (attempt $n of 5) - resuming ..." >&2; sleep 5; }
  done
  rm -f "$errf" "$dryf"
  trap - INT TERM HUP
  return 1
}
