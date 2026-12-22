#!/usr/bin/env bash
# upgrade-maya.sh - check out a Project Maya release, restart Maya, run the acceptance battery, and roll back the
# previous commit if anything fails. Maya recompiles changed engine sources itself at the next start.
#   scripts/upgrade-maya.sh [tag]    (starts Maya first if it is down: the restart reuses its config and port)
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
START="$REPO/server/start-maya.sh"
PORT=${MAYA_PORT:-8080}
URL=http://127.0.0.1:$PORT
POLL=${MAYA_POLL_S:-10} WAIT=${MAYA_WAIT_S:-1800}
mkdir -p "$HOME/.cache"; LOG="$HOME/.cache/maya-upgrade.log"  # per-user dir: a fixed /tmp name can be a planted symlink
DLOG="${LOG/#$HOME/\~}"

DIR=$(bash "$START" --print-dir)
[ -n "$DIR" ] && [ -d "$DIR/.git" ] && { [ -f "$DIR/maya.py" ] || [ -f "$DIR/maya.sh" ]; } || { echo "FAIL: $DIR is not a Project Maya git checkout (set MAYA_DIR)"; exit 1; }
bash "$START" --check || { echo "FAIL: Maya has no config for the saved model - run scripts/install-maya.sh first"; exit 1; }

git -C "$DIR" fetch -q --tags origin || { echo "FAIL: could not reach the Project Maya remote (offline?)"; exit 1; }
OLD=$(git -C "$DIR" rev-parse HEAD)
CUR=$(git -C "$DIR" describe --tags 2>/dev/null || echo "${OLD:0:9}")
BRANCH=$(git -C "$DIR" symbolic-ref --short -q HEAD || true)

TAG="${1:-}"
if [ -z "$TAG" ]; then  # the latest release, else the highest vX.Y.Z tag in the checkout
  TAG=$(curl -sf -m 15 https://api.github.com/repos/mw00/project-maya/releases/latest | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' 2>/dev/null)
  if [ -z "$TAG" ] || ! git -C "$DIR" rev-parse -q --verify "refs/tags/$TAG^{commit}" >/dev/null 2>&1; then
    TAG=$(git -C "$DIR" tag -l 'v[0-9]*' | sort -V | tail -1)
  fi
fi
if ! git -C "$DIR" rev-parse -q --verify "refs/tags/$TAG^{commit}" >/dev/null 2>&1; then
  if git -C "$DIR" rev-parse -q --verify "refs/tags/v$TAG^{commit}" >/dev/null 2>&1; then TAG="v$TAG"
  elif git -C "$DIR" rev-parse -q --verify "${TAG}^{commit}" >/dev/null 2>&1; then :
  else echo "FAIL: no tag $TAG in $DIR"; exit 1; fi
fi
NEWC=$(git -C "$DIR" rev-parse "${TAG}^{commit}")
if [ "$NEWC" = "$OLD" ]; then echo "already on $CUR - nothing to do"; exit 0; fi

if [ -n "$BRANCH" ] && ! git -C "$DIR" describe --tags --exact-match "$OLD" >/dev/null 2>&1 \
   && ! git -C "$DIR" merge-base --is-ancestor "$OLD" "$NEWC"; then
  echo "FAIL: $DIR ($BRANCH) has commits that $TAG does not contain - update it by hand"; exit 1
fi
DIRTY=$(git -C "$DIR" status --porcelain --untracked-files=no)

co(){ if [ -n "$BRANCH" ]; then git -C "$DIR" checkout -q -B "$BRANCH" "$1"; else git -C "$DIR" checkout -q "$1"; fi; }
move(){  # carry local edits over a checkout; on a conflict undo and leave the checkout where it was
  local here; here=$(git -C "$DIR" rev-parse HEAD)
  [ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] && { co "$1"; return; }
  git -C "$DIR" stash push -q || return 1
  co "$1" && git -C "$DIR" stash pop -q && return 0
  git -C "$DIR" reset -q --hard; co "$here"; git -C "$DIR" stash pop -q; return 1
}

port_pid(){ ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2; }
maya_health(){ curl -sf -m 3 "$URL/health" >/dev/null 2>&1 || curl -sf -m 3 "$URL/v1/models" >/dev/null 2>&1; }
maya_marker(){
  curl -sf -m 3 "$URL/health" 2>/dev/null | python3 -c 'import json,sys; h=json.load(sys.stdin); sys.exit(0 if isinstance(h,dict) and h.get("service","maya")=="maya" and ("max_context" in h or "model_label" in h) else 1)' 2>/dev/null
}
is_maya_pid(){
  local pid=$1 cwd cmd
  [ -n "$pid" ] || return 1
  cwd=$(readlink "/proc/$pid/cwd" 2>/dev/null || true)
  cmd=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)
  [ "$cwd" = "$DIR" ] && return 0
  case "$cmd" in *maya.py*|*maya.sh*|*--engine\ maya*|*"$DIR"*) return 0 ;; esac
  maya_marker
}
stop(){
  local p; p=$(port_pid)
  [ -n "$p" ] && is_maya_pid "$p" || p=""
  if [ -n "$p" ]; then kill "$p" 2>/dev/null; fi
  for _ in $(seq 1 30); do [ -z "$(port_pid)" ] && return 0; sleep 2; done
  p=$(port_pid); [ -n "$p" ] && kill -9 "$p" 2>/dev/null; sleep 2
  return 0
}
start(){ setsid nohup bash "$START" > "$1" 2>&1 < /dev/null & }
wait_up(){
  local pid=$1 t last line cols
  cols=${COLUMNS:-$(tput cols 2>/dev/null || echo 100)}
  for ((t = 0; t < WAIT; t += POLL)); do
    sleep "$POLL"
    # the launcher first: one that died (port taken) must not pass on another server's answer
    [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null && break
    maya_health && { [ -t 1 ] && printf '\r\033[K'; return 0; }
    if [ -t 1 ]; then
      last=$(tr '\r' '\n' < "$2" 2>/dev/null | awk 'NF{s=$0} END{gsub(/^[ \t]+|[ \t]+$/, "", s); print s}')
      line="      waiting for Maya ... $((t + POLL))s${last:+ | $last}"
      printf '\r\033[K%s' "${line:0:$((cols - 1))}"
    fi
  done
  [ -t 1 ] && printf '\r\033[K'
  return 1
}

# another server on the port (Strata/gufo share :8080) must not be stopped or pass for Maya. A container's listener is root's
# docker-proxy, which ss shows without a pid: ask docker for the port too
. "$REPO/scripts/lib-docker.sh"
refuse_if_other_engine maya
P=$(port_pid)
if { [ -n "$P" ] && ! is_maya_pid "$P"; } || [ -n "$(docker ps -q --filter "publish=$PORT" 2>/dev/null)" ]; then
  echo "FAIL: something else serves :$PORT - stop it first (./harness config, running)"; exit 1
fi

rollback(){
  trap - INT TERM HUP
  echo "FAIL: $1 - rolling back to $CUR"
  stop
  move "$OLD" >/dev/null 2>&1 || echo "      could not restore $CUR's commit"
  start "$LOG.rollback-server"; local rpid=$!
  echo "      restarting on $CUR (log: $DLOG.rollback-server)"
  wait_up "$rpid" "$LOG.rollback-server" && echo "      $CUR is serving again" || echo "      $CUR did not come back (see $DLOG.rollback-server)"
  exit 1
}

echo "[1/3] checking out $TAG in ${DIR/#$HOME/~} ($([ -n "$P" ] && echo "running: $CUR" || echo "current: $CUR"))"
[ -n "$DIRTY" ] && echo "      keeping your local edits: $(echo "$DIRTY" | awk '{print $2}' | tr '\n' ' ')"
move "$TAG" || { echo "FAIL: $TAG changes the same lines as your local edits (kept, still on $CUR) - commit or stash them, then re-run"; exit 1; }
trap 'echo; rollback interrupted' INT TERM HUP

echo "[2/3] restarting Maya on $TAG (log: $DLOG.server)"
stop
start "$LOG.server"; SPID=$!
wait_up "$SPID" "$LOG.server" || { tail -5 "$LOG.server"; rollback "not answering after ${WAIT}s (log: $DLOG.server)"; }

echo "[3/3] answer + decode check"
python3 "$REPO/scripts/engine-acceptance.py" "$URL" 15 || rollback "acceptance failed (log: $DLOG.server)"

. "$REPO/scripts/lib-pins.sh"
OLD_TAG=$(git -C "$DIR" describe --tags --exact-match "$OLD" 2>/dev/null || true)
pin_set MAYA_TAG "" "$TAG" "$OLD_TAG" || echo "      WARN: could not write $PINS - the next start still runs the checked out commit"
echo "OK: Maya $CUR → $TAG, running (rollback: $([ -n "$OLD_TAG" ] && echo "./harness config" || echo "git -C ${DIR/#$HOME/~} checkout ${OLD:0:9}"))"
