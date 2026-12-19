#!/usr/bin/env bash
# upgrade-osmos.sh - update libosmos (the osmos engine, used for DeepSeek-V4.1-Flash): check out a release, rebuild,
# restart osmos on it, run the acceptance battery, and roll back to the previous commit if anything fails.
#   scripts/upgrade-osmos.sh [--build-only] [tag]      (default: the latest release; starts osmos on it unless --build-only)
# The pack on disk (~141 GB) is never touched: a release only changes the engine, and its installer's layout changes are
# opt-in (--ctx), so an existing pack's osmos.json stays valid. Your own uncommitted edits to tracked files stay in place:
# they are merged onto the release (stash, checkout, pop); if the release changes the same lines the upgrade ends
# before anything is stopped, with your edits and the checkout left as they were.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
START="$REPO/server/start-osmos.sh"
PORT=${OSMOS_PORT:-8091}
URL=http://127.0.0.1:$PORT
mkdir -p "$HOME/.cache"; LOG="$HOME/.cache/osmos-upgrade.log"  # per-user dir: a fixed /tmp name can be a planted symlink

DIR=$(bash "$START" --print-dir)
DDIR="${DIR/#$HOME/~}"
DLOG="${LOG/#$HOME/~}"
[ -d "$DIR/.git" ] && [ -f "$DIR/Makefile" ] || { echo "FAIL: $DIR is not a libosmos git checkout (set OSMOS_DIR)"; exit 1; }
git -C "$DIR" fetch -q --tags origin || { echo "FAIL: could not reach the libosmos remote (offline?)"; exit 1; }

OLD=$(git -C "$DIR" rev-parse HEAD)
CUR=$(git -C "$DIR" describe --tags 2>/dev/null || echo "${OLD:0:9}")
BRANCH=$(git -C "$DIR" symbolic-ref --short -q HEAD || true)
BUILD_ONLY=0
[ "${1:-}" = --build-only ] && { BUILD_ONLY=1; shift; }
TAG="${1:-}"
if [ -z "$TAG" ]; then  # the latest release, else the highest vX.Y.Z tag
  TAG=$(curl -sf -m 15 https://api.github.com/repos/mrsirg97-rgb/libosmos/releases/latest | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' 2>/dev/null)
  [ -n "$TAG" ] || TAG=$(git -C "$DIR" tag -l 'v[0-9]*' | sort -V | tail -1)
fi
git -C "$DIR" rev-parse -q --verify "refs/tags/$TAG^{commit}" >/dev/null || { echo "FAIL: no tag $TAG in $DIR"; exit 1; }
NEWC=$(git -C "$DIR" rev-parse "$TAG^{commit}")
if [ "$NEWC" = "$OLD" ]; then echo "already on $CUR - nothing to do"; exit 0; fi
# a branch that holds commits the release does not contain would be rewound: keep those out of an automatic upgrade.
# HEAD exactly on a release (what this script checks out) has none: going back to an older tag is the ./harness config rollback
if [ -n "$BRANCH" ] && ! git -C "$DIR" describe --tags --exact-match "$OLD" >/dev/null 2>&1 \
   && ! git -C "$DIR" merge-base --is-ancestor "$OLD" "$NEWC"; then
  echo "FAIL: $DIR ($BRANCH) has commits that $TAG does not contain - update it by hand"; exit 1
fi
# a pack with a file gone (a cleaned HF cache, say) fails on every engine, the rollback's too: refuse before stopping it
if [ "$BUILD_ONLY" = 0 ] && ! MISSING=$(bash "$START" --check); then
  echo "FAIL: the pack is missing files, so no version would start - nothing stopped:"; echo "$MISSING" | sed 's/^/      /'
  echo "      run server/start-osmos.sh once (its installer fetches them again), then re-run this"; exit 1
fi
DIRTY=$(git -C "$DIR" status --porcelain --untracked-files=no)

co(){ if [ -n "$BRANCH" ]; then git -C "$DIR" checkout -q -B "$BRANCH" "$1"; else git -C "$DIR" checkout -q "$1"; fi; }
move(){  # check out $1 carrying local edits over (plain checkout refuses any file the release touches); on a conflict, undo
  local here; here=$(git -C "$DIR" rev-parse HEAD)
  [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] && { co "$1"; return; }
  git -C "$DIR" stash push -q || return 1
  co "$1" && git -C "$DIR" stash pop -q && return 0
  git -C "$DIR" reset -q --hard; co "$here"; git -C "$DIR" stash pop -q; return 1  # a failed pop keeps the stash
}
PIDS(){ pgrep -f "$DIR/bin/osmos-(api|serve)" 2>/dev/null; }
stop(){
  local p; p=$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2)
  [ -n "$p" ] && PIDS | grep -qx "$p" && kill "$p" 2>/dev/null  # only osmos: another server on :$PORT is not ours to stop
  for _ in $(seq 1 30); do [ -z "$(PIDS)" ] && ! ss -ltnH "sport = :$PORT" | grep -q . && return 0; sleep 2; done
  # shellcheck disable=SC2046
  kill -9 $(PIDS) 2>/dev/null; sleep 2  # osmos-serve holds ~91 GiB: it must be gone before the next load
}
# the same NPU choice as the existing build (the NPU build links XRT), read once: a failed link deletes osmos-serve, and the
# rollback's rebuild must not then drop NPU support
npu=(); ldd "$DIR/bin/osmos-serve" 2>/dev/null | grep -q xrt && npu=(NPU=1)
build(){  # what osmos_install.py runs; the old archive goes first: Make's `ar rcs` keeps members whose sources a release dropped (duplicate symbols at link)
  (cd "$DIR" && rm -f lib/libosmos.a && git submodule update --init && make -j "${npu[@]}" && make -j serve "${npu[@]}" && make -j api "${npu[@]}") > "$1" 2>&1
}
start(){ setsid nohup bash "$START" > "$1" 2>&1 < /dev/null & }
POLL=${OSMOS_POLL_S:-15}  # seconds between health checks (the tests use 1)
wait_up(){  # /health is 503 while osmos loads its 91 GiB; a launcher that exits early is a failed start
  local pid=$1 i
  for i in $(seq 1 $((1200 / POLL))); do
    sleep "$POLL"; [ -t 1 ] && printf '\r      waiting for osmos to load ... %ss (gives up at 1200s)' $((i*POLL))
    curl -sf -m 3 "$URL/health" >/dev/null && { [ -t 1 ] && printf '\r\033[K'; return 0; }
    kill -0 "$pid" 2>/dev/null || break
  done
  [ -t 1 ] && printf '\r\033[K'; return 1
}
rollback(){
  trap - INT TERM HUP
  echo "FAIL: $1 - rolling back to $CUR"
  stop
  move "$OLD" >/dev/null 2>&1 && build "$LOG.rollback" || echo "      could not rebuild $CUR (log: $LOG.rollback)"
  if [ "$BUILD_ONLY" = 0 ]; then
    start "$LOG.rollback-server"; local pid=$!
    echo "      restarting on $CUR (log: $LOG.rollback-server)"
    # wait for it: whoever sees this script exit (the wizard) must not start a second server on the same port
    wait_up "$pid" && echo "      $CUR is serving again" || echo "      $CUR did not come back (see $LOG.rollback-server)"
  fi
  exit 1
}

TOTAL=5; [ "$BUILD_ONLY" = 1 ] && TOTAL=2
LIVE=$(PIDS)
if [ "$BUILD_ONLY" = 0 ]; then
  . "$REPO/scripts/lib-docker.sh"
  refuse_if_other_engine osmos
  # something on :$PORT that is not osmos would make the new build fail to bind, and its answer pass the checks
  if [ -z "$LIVE" ] && ss -ltnH "sport = :$PORT" 2>/dev/null | grep -q .; then
    echo "FAIL: something else serves :$PORT - stop it first (./harness config, running)"; exit 1
  fi
fi
echo "[1/$TOTAL] checking out $TAG in $DDIR ($([ -n "$LIVE" ] && echo "running: $CUR" || echo "current: $CUR"))"
[ -n "$DIRTY" ] && echo "      keeping your local edits: $(echo "$DIRTY" | awk '{print $2}' | tr '\n' ' ')"
# before anything is stopped: a conflict with your local edits ends the upgrade with the old server still up
move "$TAG" || { echo "FAIL: $TAG changes the same lines as your local edits (kept, still on $CUR) - commit or stash them, then re-run"; exit 1; }
trap 'echo; rollback interrupted' INT TERM HUP  # Ctrl-C or a closed terminal from here on: back to $CUR, not a half-built $TAG
echo "[2/$TOTAL] $([ -n "$LIVE" ] && echo "stopping osmos, building $TAG" || echo "building $TAG") (log: $DLOG)"
stop
build "$LOG" || { tail -5 "$LOG"; rollback "build failed (log: $DLOG)"; }
GOT=$("$DIR/bin/osmos-api" --version 2>/dev/null)
case "$GOT" in *"${TAG#v}"*) ;; *) rollback "built binary says '${GOT:-nothing}', wanted ${TAG#v}" ;; esac
if [ "$BUILD_ONLY" = 0 ]; then
  echo "[3/5] starting on $TAG (loading ~91 GiB takes a few minutes)"
  start "$LOG.server"; SPID=$!
  wait_up "$SPID" || { tail -5 "$LOG.server"; rollback "not answering after 20 min (log: $DLOG.server)"; }
  echo "      serving $GOT"
  echo "[4/5] answer + decode check (the first request fills the expert cache: slow, so it is not timed)"
  python3 "$REPO/scripts/engine-acceptance.py" "$URL" 10 || rollback "acceptance"
  echo "[5/5] done"
fi
# the tag it replaced is the ./harness config rollback (only an exact tag: this script checks out tags)
. "$REPO/scripts/lib-pins.sh"
OLD_TAG=$(git -C "$DIR" describe --tags --exact-match "$OLD" 2>/dev/null)
pin_set OSMOS_TAG "" "$TAG" "$OLD_TAG" || echo "      WARN: could not write $PINS"
RB=$([ -n "$OLD_TAG" ] && echo "./harness config" || echo "git -C $DDIR checkout ${OLD:0:9}")
echo "OK: osmos $CUR → $TAG, $([ "$BUILD_ONLY" = 1 ] && echo built || echo running) (rollback: $RB)"
MODELS=${OSMOS_MODELS:-$([ -d "$HOME/LLMBench/models" ] && echo "$HOME/LLMBench/models" || echo "$HOME/models")}
python3 - "$TAG" "$MODELS" "$DDIR" <<'PY' 2>/dev/null || true
import glob, json, os, re, sys
tag, models, ddir = sys.argv[1:]
m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", tag)
if not m or tuple(map(int, m.groups())) < (0, 30, 3) or not os.path.isdir(models):
    sys.exit(0)
stale = []
for cfg_p in sorted(glob.glob(os.path.join(glob.escape(models), "*", "osmos.json"))):
    name = os.path.basename(os.path.dirname(cfg_p))
    if not (name.startswith(("osmos-evo", "ud-", "gsq-rco-coder")) and "inkling" not in name):
        continue
    try:
        if not json.load(open(cfg_p)).get("engram"):
            stale.append(name)
    except Exception:
        pass
engram_dir = os.path.join(models, "engram")
has_copies = os.path.isdir(engram_dir) and any(os.scandir(engram_dir))
if stale or has_copies:
    packs = " ".join(stale) if stale else "<pack>"
    dmodels = models.replace(os.path.expanduser("~"), "~", 1) if models.startswith(os.path.expanduser("~")) else models
    print(f"Tip: {tag} shares one external Engram across DeepSeek packs (no 203 GB ext4 copy). Re-layout to migrate"
          f"{' and free ' + dmodels + '/engram' if has_copies else ''}: "
          f"python3 {ddir}/tools/install/osmos_install.py {packs} --models {dmodels} --no-build")
PY
