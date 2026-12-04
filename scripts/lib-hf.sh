#!/usr/bin/env bash
# Sourced by the download scripts (needs $HF_BIN). Downloads go over plain HTTP, not Xet: huggingface_hub's Xet path
# does not resume (it rewrites the file from byte 0 on every start, measured: a 46.9 GB shard that died at 94% on an
# expired token, "Cannot send a request, as the client has been closed", restarted at 1 GB), while the HTTP path appends
# to the .incomplete file with a Range request (checked: the partial file grows across restarts). So a dropped
# connection or a re-run costs only what was in flight. HF_HUB_DISABLE_XET=0 turns Xet back on; hf_dl retries 5 times.
# A partial file written by an earlier Xet run may have holes: delete its .incomplete file (under
# <local-dir>/.cache/huggingface/download/) before the first HTTP run.
export HF_HUB_DISABLE_XET="${HF_HUB_DISABLE_XET:-1}"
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
  local l
  while IFS= read -r l; do
    case $l in
      "Trying to resume download"*) ;;
      "Error while downloading from "*"timed out"*) printf '\r\033[K  ! %s: the server stopped sending; hf resumes it\n' "$(basename "${l%%: *}")" >&2 ;;
      *) printf '\r\033[K  %s\n' "$l" >&2 ;;
    esac
  done
}
hf_dl() {
  local n i dir= total pid= hp= rc args=("$@")
  for ((i = 0; i < $#; i++)); do [ "${args[i]}" = --local-dir ] && dir=${args[i+1]:-}; done
  trap 'kill -TERM $hp $pid 2>/dev/null; wait $hp 2>/dev/null; echo "  download stopped; run the same command again to resume" >&2; exit 130' INT TERM HUP
  for n in 1 2 3 4 5; do
    total= pid=
    [ -t 2 ] && [ -n "$dir" ] && total=$("$HF_BIN" download "$@" --dry-run 2>/dev/null | sed -n 's/.* totalling \([0-9.]*[KMGT]\?\)\.\?$/\1/p')
    if [ -n "$total" ]; then
      python3 "$(dirname "${BASH_SOURCE[0]}")/hf-progress.py" "$dir" "$total" & pid=$!
      "$HF_BIN" download "$@" --quiet >/dev/null 2> >(hf_msgs) & hp=$!
    else
      "$HF_BIN" download "$@" & hp=$!
    fi
    wait "$hp"; rc=$?
    [ -n "$pid" ] && { kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; }
    [ "$rc" = 0 ] && { trap - INT TERM HUP; return 0; }
    [ "$n" -lt 5 ] && { echo "  download interrupted (attempt $n of 5) - resuming ..." >&2; sleep 5; }
  done
  trap - INT TERM HUP
  return 1
}
