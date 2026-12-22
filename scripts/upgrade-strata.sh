#!/usr/bin/env bash
# upgrade-strata.sh - update Strata with its own ./update.sh, restart it exactly the way it was running,
# run the acceptance battery, and roll back to the previous commit if anything fails.
#   scripts/upgrade-strata.sh      (starts Strata first if it is down: the restart reuses its folder and command line)
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${STRATA_PORT:-8080}  # the launcher's own knob (server/start-strata.sh); the waits too, so the test can shorten them
URL=http://127.0.0.1:$PORT
POLL=${STRATA_POLL_S:-3} WAIT=${STRATA_WAIT_S:-1200}
mkdir -p "$HOME/.cache"; LOG="$HOME/.cache/strata-upgrade.log"  # per-user dir: a fixed /tmp name can be a planted symlink
DLOG="${LOG/#$HOME/\~}"; P="${HARNESS_INDENT:-}"
. "$REPO/scripts/lib-docker.sh"  # container_ids: by port AND image name, gufo shares :8080 and is not ours to stop
refuse_if_other_engine strata

# Strata in Docker: pull the newest tag of the same image, restart it the same way, roll back to the old digest on failure
# the moving tag, not a rollback pin on top of it (that pin is what the upgrade moves off)
IMAGE=$(STRATA_FLOAT=1 bash "$REPO/server/start-strata.sh" --print-image)
if [ -n "$IMAGE" ]; then
  . "$REPO/scripts/lib-pins.sh"
  # read on each use: a Strata that never started has no key file yet, its first start writes it
  key(){ cat "${STRATA_DATA:-${XDG_CACHE_HOME:-$HOME/.cache}/local-ai-harness/strata-data}/harness-key" 2>/dev/null; }
  up(){ curl -sf -m 3 -K - "$URL/v1/models" >/dev/null 2>&1 <<< "header = \"Authorization: Bearer $(key)\""; }  # on stdin: arguments show in `ps`
  stop_it(){ local ids; ids=$(container_ids "$PORT" strata); [ -z "$ids" ] || docker stop -t 30 $ids >/dev/null 2>&1; }
  start_it(){ STRATA_IMAGE="$IMAGE" setsid nohup bash "$REPO/server/start-strata.sh" > "$1" 2>&1 < /dev/null & SPID=$!; }
  wait_strata(){
    local log=$1 pid=${2:-} t last line cols
    cols=${COLUMNS:-$(tput cols 2>/dev/null || echo 100)}
    for ((t = 0; t < WAIT; t += POLL)); do
      sleep "$POLL"
      up && { [ -t 1 ] && printf '\r\033[K'; return 0; }
      [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null && break
      if [ -t 1 ]; then
        last=$(tr '\r' '\n' < "$log" 2>/dev/null | awk 'NF{s=$0} END{gsub(/^[ \t]+|[ \t]+$/, "", s); print s}')
        line="${P}      waiting for Strata ... $((t + POLL))s${last:+ | $last}"
        printf '\r\033[K%s' "${line:0:$((cols - 1))}"
      fi
    done
    [ -t 1 ] && printf '\r\033[K'
    return 1
  }
  # what to roll back to: the image the running container was started on. After an earlier rollback that is the old digest while
  # the tag already points at the failed one; with nothing running, the tag as pulled locally
  CID=$(container_ids "$PORT" strata | head -1)
  # no Strata container but something answers on the port (gufo shares :8080): the new image would fail to bind and that answer would pass the checks
  if [ -z "$CID" ] && { [ -n "$(docker ps -q --filter "publish=$PORT" 2>/dev/null)" ] || curl -s -m 3 -o /dev/null "$URL/"; }; then
    echo "FAIL: something else serves :$PORT - stop it first (./harness config, running)"; exit 1
  fi
  # down: the image a start would really run is the pinned one (after a rollback that is the old digest), not the moved tag
  if [ -n "$CID" ]; then OLDREF=$(docker inspect -f '{{.Config.Image}}' "$CID"); else OLDREF=$(env -u STRATA_FLOAT -u STRATA_IMAGE bash "$REPO/server/start-strata.sh" --print-image); fi
  OLD=$(docker image inspect -f '{{index .RepoDigests 0}}' "${OLDREF:-$IMAGE}" 2>/dev/null)
  # every failed check lands here: stop the new image, pull and restart the OLD DIGEST (the launcher would recompute the
  # moving tag and run the new one again), and confirm it answers before this script exits
  rollback(){
    trap - INT TERM HUP
    echo "FAIL: $1 - rolling back to ${OLD##*@}"
    [ -n "$OLD" ] || { echo "      no digest of the previous image is known - nothing to roll back to; Strata left as it is"; exit 1; }
    docker image inspect "$OLD" >/dev/null 2>&1 || docker pull "$OLD" >/dev/null 2>&1 || { echo "      could not pull $OLD - Strata left stopped"; exit 1; }
    stop_it
    # the pull moved the tag onto the failed image: pin the old digest so the next start runs it too
    pin_set STRATA_IMAGE "$IMAGE" "$OLD" "$(_pin_get PREV_STRATA_IMAGE)" || echo "      WARN: could not write $PINS - the next start runs the failed image"
    STRATA_IMAGE="$OLD" setsid nohup bash "$REPO/server/start-strata.sh" > "$LOG.rollback" 2>&1 < /dev/null &
    local rpid=$!
    wait_strata "$LOG.rollback" "$rpid" && { echo "${P}      ${OLD##*@} is serving again (log: $DLOG.rollback)"; exit 1; }
    echo "${P}      ${OLD##*@} did not come back (see $DLOG.rollback)"; exit 1
  }
  # a shard gone fails the new image and the old one alike: refuse before stopping anything
  if ! MISS=$(bash "$REPO/server/start-strata.sh" --check); then
    echo "${P}FAIL: the model is missing files, so no image would load it - nothing stopped:"; echo "$MISS" | sed "s/^/${P}      /"; exit 1
  fi
  ver(){ docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' "$1" 2>/dev/null | sed 's/^<no value>$//'; }
  OLDV=$(ver "$OLD")
  echo "${P}[1/3] pulling the newest $IMAGE (log: $DLOG.pull)"
  docker pull "$IMAGE" > "$LOG.pull" 2>&1 || { tail -3 "$LOG.pull"; echo "${P}FAIL: docker pull failed (offline, or the tag moved) - nothing changed"; exit 1; }
  NEWD=$(docker image inspect -f '{{index .RepoDigests 0}}' "$IMAGE" 2>/dev/null)
  # the running container is already on what the tag holds: a restart would change nothing
  [ -n "$CID" ] && [ "$NEWD" = "$OLD" ] && { echo "${P}OK: Strata ${OLDV:+v$OLDV }is already the newest image - nothing restarted"; exit 0; }
  echo "${P}[2/3] $([ -n "$CID" ] && echo restarting || echo starting) Strata (log: $DLOG.server)"
  trap 'echo; rollback interrupted' INT TERM HUP  # Ctrl-C or a closed terminal from here on: back on the old digest
  stop_it
  start_it "$LOG.server"
  if ! wait_strata "$LOG.server" "$SPID"; then
    tail -5 "$LOG.server"
    rollback "not answering after ${WAIT}s (log: $DLOG.server)"
  fi
  echo "${P}[3/3] answer + decode check"
  # the image serves only with its key: without it the battery is a 401, and every upgrade "failed" and rolled back
  STRATA_KEY="$(key)" python3 "$REPO/scripts/engine-acceptance.py" "$URL" 15 || rollback "acceptance failed (log: $DLOG.server)"
  # float on the tag again (drops a rollback pin); the digest that ran before is the ./harness config rollback
  # (already on the newest image: keep the rollback that was offered before, do not drop it)
  PREV=$([ "$OLD" != "$NEWD" ] && echo "$OLD"); [ -n "$PREV" ] || PREV=$(_pin_get PREV_STRATA_IMAGE)
  pin_set STRATA_IMAGE "$IMAGE" "$IMAGE" "$PREV" || echo "${P}      WARN: could not write $PINS"
  # keep only the new image and the rollback: older ones go
  python3 "$REPO/setup/harness.py" prune strata --yes --images-only || echo "${P}      WARN: could not prune old versions (./harness prune)"
  NEWV=$(ver "$IMAGE")
  echo "${P}OK: Strata ${OLDV:+v$OLDV → }${NEWV:+v$NEWV }updated and answering ($IMAGE)"
  exit 0
fi

up(){ curl -sf -m 3 "$URL/v1/models" >/dev/null; }
PID=$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2)
if [ -z "$PID" ]; then
  echo "[0/4] Strata is not running - starting it (server/start-strata.sh) so the upgrade can restart it the same way"
  setsid nohup bash "$REPO/server/start-strata.sh" > "$LOG.start" 2>&1 < /dev/null &
  wait_engine Strata "$WAIT" $!
  PID=$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2)
  [ -n "$PID" ] || tail -3 "$LOG.start"
fi
if [ -z "$PID" ] || ! tr '\0' ' ' < "/proc/$PID/cmdline" 2>/dev/null | grep -q 'serve/server.py'; then
  echo "FAIL: Strata is not running on :$PORT - start it first (the upgrade restarts it the same way)"; exit 1
fi
DIR=$(readlink "/proc/$PID/cwd")
mapfile -d '' CMD < "/proc/$PID/cmdline"
[ -f "$DIR/update.sh" ] && [ -d "$DIR/.git" ] || { echo "FAIL: $DIR is not a git clone of Strata - use its own UPDATE instead"; exit 1; }
[ -z "$(git -C "$DIR" status --porcelain --untracked-files=no)" ] || { echo "FAIL: $DIR has local changes to tracked files - commit or stash them first"; exit 1; }
# same ROCm redirect as scripts/install-strata.sh: the rebuild must use the wheels the install built with
SYS=${ROCM_PATH:-/opt/rocm}
[ -x "$SYS/bin/hipcc" ] && [ ! -x "$SYS/llvm/bin/clang++" ] && export ROCM_PATH="$DIR/.no-system-rocm"
OLD=$(git -C "$DIR" rev-parse HEAD)
CUR=$(git -C "$DIR" describe --tags 2>/dev/null || echo "${OLD:0:9}")
BRANCH=$(git -C "$DIR" symbolic-ref --short -q HEAD || echo main)

# jobs: the server this script started opens its port only once loaded, so the port alone misses it on Ctrl-C or a timeout
stop(){
  local p; p="$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2) $(jobs -pr)"
  kill $p 2>/dev/null
  for _ in $(seq 1 30); do [ -z "$(ss -ltnH "sport = :$PORT")$(jobs -pr)" ] && return 0; sleep 2; done
  kill -9 $p 2>/dev/null; sleep 2
}
# BROWSER=true: Strata's --open would pop a browser tab on every restart
start(){ { cd "$DIR" && exec env BROWSER=true setsid nohup "${CMD[@]}"; } > "$1" 2>&1 < /dev/null & }
rollback(){
  trap - INT TERM HUP
  echo "FAIL: $1 - rolling back to $CUR"
  stop
  git -C "$DIR" checkout -q -B "$BRANCH" "$OLD" \
    && (cd "$DIR" && sh ./setup.sh --update --yes < /dev/null > "$LOG.rollback" 2>&1) \
    || echo "      could not rebuild $CUR (log: $LOG.rollback)"
  start "$LOG.rollback-server"
  echo "      restarted on $CUR (log: $LOG.rollback-server)"
  wait_engine Strata "$WAIT" $! && echo "      $CUR is serving again" || echo "      $CUR did not come back (see $LOG.rollback-server)"
  exit 1
}

echo "[1/4] stopping Strata $CUR (pid $PID, $DIR)"
trap 'echo; rollback interrupted' INT TERM HUP  # Ctrl-C or a closed terminal from here on: back on $CUR
stop
echo "[2/4] ./update.sh: git pull + engine and packages (log: $LOG)"
(cd "$DIR" && sh ./update.sh --yes < /dev/null > "$LOG" 2>&1) || { tail -5 "$LOG"; rollback "update.sh failed (log: $LOG)"; }
NEW=$(git -C "$DIR" describe --tags 2>/dev/null || git -C "$DIR" rev-parse --short HEAD)
echo "[3/4] restarting on $NEW (loading the model takes a minute or two)"
start "$LOG.server"
wait_engine Strata "$WAIT" $! || { tail -5 "$LOG.server"; rollback "$WHY (log: $LOG.server)"; }
echo "[4/4] answer + decode check"
python3 "$REPO/scripts/engine-acceptance.py" "$URL" 15 || rollback "acceptance"
echo "OK: Strata $CUR -> $NEW, running (previous commit kept as rollback point: git -C $DIR checkout $OLD)"
