#!/usr/bin/env bash
# Bring the stock Qwen4-35B-A3B UD-Q4_K_XL files (shared by strix-llama.cpp, gufo and Strata) to the pinned Unsloth revision
# after an MTP-only update (Qwen's 2026-12-07 one): shard 1's built-in MTP layer (blk.40) is patched in place with Unsloth's
# MTP/graft_mtp.py (~1 GB fetched instead of 24.7 GB), the Q8_0 MTP file is downloaded again (2 GB). Asks first unless --yes.
#   scripts/update-qwen4-mtp.sh [--check|--mtp|--yes]   --check: exit 1 when an update is due, 0 when current, absent or offline
#                                        --mtp: print the head shard 1 carries (1204 or 1207; nothing when not hashed yet)
# Never writes while an engine that reads these files runs. Files in the HF cache (models--*) or Strata's own data dir are left alone.
# shortcut: the sizes and waits in the messages are this update's (0.59 GB MTP range in a 23 GiB shard 1); reword them, and move NEW_SHA, when REV moves
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/scripts/lib-hf.sh"
. "$REPO/scripts/lib-prompt.sh"
R=unsloth/Qwen4-35B-A3B-GGUF
REV=252c8a4e6592fd0e6e9a603f0230eb55eddcbe5c  # = HF_REV in server/start-qwen36.sh and Q4_REV in server/start-gufo-flashnext.sh
OLD_SHA=c70ce391c1a6bb464837e52c5c5648292cb48b7ab38fb01b2238ed0676b97cb8  # shard 1 at 85a51187: the MTP head from before Qwen's update
NEW_SHA=df7f699db92f4950ec820c89925eb40d912ea6a4c3f0388610b37ffe8a9421e6  # shard 1 at REV
SHARD=$(LLAMACPP_FAMILY=qwen4-q4 bash "$REPO/server/start-qwen36.sh" --print-model 2>/dev/null)
[ -n "$SHARD" ] && [ -f "$SHARD" ] && [[ "$SHARD" != */models--*/snapshots/* && "$SHARD" != */Strata-data/* ]] && [ "$(basename "$(dirname "$SHARD")")" = UD-Q4_K_XL ] || exit 0
ROOT=$(dirname "$(dirname "$SHARD")")
S1=UD-Q4_K_XL/$(basename "$SHARD") MTP=MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf
if [ "${1:-}" = --mtp ]; then  # from the last hash's memo (scripts/verify-hf.py): no network, no read
  python3 - "$ROOT/.hf-verified.json" "$S1" "$OLD_SHA=1204" "$NEW_SHA=1207" <<'PY'
import json, sys
try:
    sha = json.load(open(sys.argv[1])).get(sys.argv[2], {}).get("sha256")
except (OSError, ValueError):
    sha = None
print(next((a.split("=")[1] for a in sys.argv[3:] if a.split("=")[0] == sha), ""))
PY
  exit 0
fi
WANT=("$S1"); [ -f "$ROOT/$MTP" ] && WANT+=("$MTP")  # the MTP file only where it was downloaded (gufo uses shard 1's own layer)
# the first check hashes shard 1 (23 GiB, under a minute): its "verifying" line is passed through, nothing else
hf_verify "$R" "$REV" "$ROOT" --require "${WANT[@]}" 2>/dev/null | grep --line-buffered '^  verifying'
[ "${PIPESTATUS[0]}" = 0 ] && exit 0   # memoized: an untouched file is not hashed again, current or not
[ "${1:-}" = --check ] && exit 1

BUSY=$(cd "$REPO/setup" && python3 -c 'import hw; print(" ".join(e["engine"] for e in hw.running_engines() if e["engine"] in ("llamacpp", "gufo", "strata")))')
[ -z "$BUSY" ] || { echo "  stop $BUSY first: this update rewrites files in $ROOT that it may be reading" >&2; exit 1; }
if [ "${1:-}" != --yes ]; then  # by hand: what is due and what it costs, then the question (setup and start.sh show their own header)
  echo "  Qwen4-35B-A3B in $ROOT still has the MTP head from before Qwen's 2026-12-07 update."
  echo "  The new one decodes faster with the same answers: 0.6 GB patched into shard 1${WANT[1]:+, 2 GB MTP file downloaded again}; a few minutes."
  prompt_yn "update now?" y || { echo "  skipped" >&2; exit 1; }
fi

hf_bin || exit 1
# the hub library lives in the interpreter hf's shebang names (a uv/venv install), not necessarily python3's;
# split into words so `#!/usr/bin/env python3` runs `/usr/bin/env` with `python3` instead of a single path with a space
read -ra PY <<< "$(sed -n '1s/^#!//p' "$(readlink -f "$HF_BIN")")"
[ "${#PY[@]}" -gt 0 ] || PY=(python3)
if ! hf_verify "$R" "$REV" "$ROOT" --require "$S1" >/dev/null 2>&1; then
  echo "  patching shard 1 (1-3 min: 0.6 GB download, two reads of the 23 GiB file)"
  G=$(mktemp --suffix=.py); trap 'rm -f "$G"' EXIT
  curl -fsSL "https://huggingface.co/$R/resolve/$REV/MTP/graft_mtp.py" -o "$G" || { echo "  could not fetch graft_mtp.py" >&2; exit 1; }
  # shortcut: graft_mtp.py patches toward the repo's main, not REV; the hf_verify below catches a main that moved on
  OUT=$("${PY[@]}" "$G" "$SHARD" 2>&1) || { printf '%s\n' "$OUT" | sed 's/^/  /' >&2
    echo "  shard 1 is not the previous release, so nothing was written. Fetch it whole (24.7 GB):" >&2
    echo "    hf download $R $S1 --revision $REV --local-dir $ROOT" >&2; exit 1; }
fi
if [ -n "${WANT[1]:-}" ] && ! hf_verify "$R" "$REV" "$ROOT" --require "$MTP" >/dev/null 2>&1; then
  echo "  downloading the 2 GB MTP file again"
  hf_dl "$R" "$MTP" --revision "$REV" --local-dir "$ROOT" || { echo "  MTP file download failed - re-run to resume" >&2; exit 1; }
  # an older layout kept a copy beside MTP/ (gufo's sidecar lookup reads it when MTP/ is absent): same bytes, no second copy
  [ -f "$ROOT/$(basename "$MTP")" ] && ln -f "$ROOT/$MTP" "$ROOT/$(basename "$MTP")"
fi
echo "  checking the result against the repo (one more read of 25 GB, about a minute)"
hf_verify "$R" "$REV" "$ROOT" --require "${WANT[@]}" >/dev/null || exit 1
echo "  gufo, strix-llama.cpp and Strata read these same files:"
echo "  each drafts with the new head from its next start"
