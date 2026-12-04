#!/usr/bin/env bash
# upgrade-gufo.sh - pull a gufo image, restart on it, run a short acceptance battery, and only move the
# pin if everything passes. The pin is stored per user (harness-pins, scripts/lib-pins.sh); the tracked launcher is not edited.
#   scripts/upgrade-gufo.sh [tag]      (default: highest x.y.z tag on ghcr)
# Rollback is automatic: any failed check stops the new server and restarts the old pin (if gufo was up).
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
START="$REPO/server/start-gufo-flashnext.sh"
mkdir -p "$HOME/.cache"; LOG="$HOME/.cache/gufo-upgrade.log"  # per-user dir: a fixed /tmp name can be a planted symlink
R=gufo-org/toolboxes/gufo-runtime
IMG=ghcr.io/$R
PORT=${GUFO_PORT:-8080}; export GUFO_PORT=$PORT  # the launcher's own knob, not a shell-wide PORT
POLL=${GUFO_POLL_S:-15}
URL=http://127.0.0.1:$PORT
. "$REPO/scripts/lib-pins.sh"
. "$REPO/scripts/lib-docker.sh"
DEF_VER=$(grep -oE '^DEFAULT_VERSION=[0-9.]+' "$START" | cut -d= -f2)
DEF_DIGEST=$(grep -oE '^DEFAULT_DIGEST=sha256:[0-9a-f]+' "$START" | cut -d= -f2)
CUR=$(pin_value GUFO_VERSION "$DEF_VER")  # the pin in force: a stored upgrade on top of the launcher default, else the default
TAG="${1:-}"
if [ -z "$TAG" ]; then
  T=$(curl -sf -m 5 "https://ghcr.io/token?scope=repository:$R:pull" | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
  TAG=$(curl -sf -m 5 -H "Authorization: Bearer $T" "https://ghcr.io/v2/$R/tags/list?n=1000" \
    | python3 -c 'import sys,json;print("\n".join(json.load(sys.stdin)["tags"]))' | grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -1)
  [ -n "$TAG" ] || { echo "FAIL: could not list gufo tags (offline?)"; exit 1; }
fi
[ "$TAG" = "$CUR" ] && { echo "already on $CUR - nothing to do"; exit 0; }
# one big engine at a time: gufo and halogen share the GPU heap (device-lost if both run)
[ -n "$(container_ids 8731 halogen)" ] && { echo "FAIL: halogen is running - stop it first (gufo and halogen share the GPU memory)"; exit 1; }

echo "[1/4] pulling $IMG:$TAG (pinned: $CUR)"
docker pull "$IMG:$TAG" >/dev/null 2>&1 || { echo "FAIL: pull $IMG:$TAG"; exit 1; }
DIGEST=$(docker image inspect -f '{{index .RepoDigests 0}}' "$IMG:$TAG" 2>/dev/null | cut -d@ -f2)
case "$DIGEST" in sha256:*) ;; *) echo "FAIL: no registry digest for $IMG:$TAG"; exit 1 ;; esac
# a model file gone fails every image, the rollback's too: refuse before stopping anything (start-gufo names the file).
# Checked with the new image: Inkling's check asks gufo itself, and a pin older than the model cannot answer
GUFO_IMAGE="$IMG@$DIGEST" bash "$START" --check || { echo "FAIL: the model is missing files (above), so no image would load it - nothing stopped"; exit 1; }
echo "      upgrading $CUR -> $TAG"

OLD_ID=$(container_ids $PORT gufo)
WAS_UP=$([ -n "$OLD_ID" ] && echo 1 || echo 0)
rollback(){
  trap - INT TERM HUP
  echo "FAIL: $1 - rolling back to $CUR"
  local id; id=$(container_ids $PORT gufo)
  [ -n "$id" ] && docker stop -t 30 "$id" >/dev/null
  if [ "$WAS_UP" = 1 ]; then
    setsid nohup bash "$START" > "$LOG.rollback" 2>&1 < /dev/null &
    local pid=$!
    echo "      restarting on $CUR (log: $LOG.rollback); pin unchanged"
    # wait for it: whoever sees this script exit (the wizard) must not start a second server on the same port
    for _ in $(seq 1 18); do kill -0 "$pid" 2>/dev/null || break; curl -sf -m 3 "http://127.0.0.1:$PORT/v1/models" >/dev/null 2>&1 && break; sleep "$POLL"; done
    curl -sf -m 5 "http://127.0.0.1:$PORT/v1/models" >/dev/null && echo "      $CUR is serving again" || echo "      $CUR did not come back (see $LOG.rollback)"
  else echo "      gufo was not running before; left stopped. pin unchanged"; fi
  exit 1
}

# gufo down but Strata or strix-llama.cpp on :$PORT: the new image could not bind, and the wait below would run out its 900 s
if [ "$WAS_UP" = 0 ] && { [ -n "$(docker ps -q --filter "publish=$PORT" 2>/dev/null)" ] || curl -s -m 3 -o /dev/null "$URL/"; }; then
  echo "FAIL: something else serves :$PORT - stop it first (./harness config, running)"; exit 1
fi

echo "[2/4] restarting on $TAG (first load of the model can take minutes)"
trap 'echo; rollback interrupted' INT TERM HUP  # Ctrl-C or a closed terminal from here on: back on $CUR
[ "$WAS_UP" = 1 ] && docker stop -t 30 "$OLD_ID" >/dev/null
rm -f "$LOG"
GUFO_IMAGE="$IMG@$DIGEST" setsid nohup bash "$START" > "$LOG" 2>&1 < /dev/null &
SPID=$!
up(){ curl -sf -m 3 "$URL/v1/models" | grep -q '"owned_by": *"gufo"'; }
for i in $(seq 1 60); do sleep "$POLL"; [ -t 1 ] && printf '\r      waiting for gufo to load ... %ss (gives up at 900s)' $((i*POLL)); up && break; kill -0 "$SPID" 2>/dev/null || break; done
[ -t 1 ] && printf '\r\033[K'
up || { tail -5 "$LOG"; rollback "not answering after $((i*POLL))s (log: $LOG)"; }
echo "      answering on :$PORT"

echo "[3/4] answer + decode check"
python3 "$REPO/scripts/engine-acceptance.py" "$URL" 15 || rollback "acceptance"

echo "[4/4] updating pin $CUR -> $TAG"
pin_set GUFO_VERSION "$DEF_VER" "$TAG" && pin_set GUFO_DIGEST "$DEF_DIGEST" "$DIGEST" \
  || { echo "FAIL: could not write $PINS - pin unchanged"; exit 1; }
# keep only $TAG and the rollback ($CUR): older images go (~7 GB each)
python3 "$REPO/setup/harness.py" prune gufo --yes --images-only || echo "      WARN: could not prune old versions (./harness prune)"
echo "OK: gufo $CUR → $TAG, running and pinned (a harness update that ships a newer reviewed pin replaces it)"
