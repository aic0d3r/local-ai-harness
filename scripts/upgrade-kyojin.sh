#!/usr/bin/env bash
# upgrade-kyojin.sh - pull a Kyojin release image, restart Kyojin on it, run the acceptance battery, and only move the
# pin if everything passes. The pin is stored per user (harness-pins, scripts/lib-pins.sh); the tracked launcher is not edited.
#   scripts/upgrade-kyojin.sh [tag]      (default: newest GitHub release; GitHub tags are v1.9.3, ghcr tags 1.9.3)
# Rollback is automatic: any failed check stops the new server and restarts the old pin (if Kyojin was up).
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
START="$REPO/server/start-kyojin.sh"
mkdir -p "$HOME/.cache"; LOG="$HOME/.cache/kyojin-upgrade.log"  # per-user dir: a fixed /tmp name can be a planted symlink
R=yamz-labs/kyojin-glm
IMG=ghcr.io/$R
PORT=${KYOJIN_PORT:-8092}; export KYOJIN_PORT=$PORT  # the launcher's own knob, not a shell-wide PORT
POLL=${KYOJIN_POLL_S:-15} WAIT=${KYOJIN_WAIT_S:-1200}
URL=http://127.0.0.1:$PORT
unset KYOJIN_IMAGE KYOJIN_VERSION KYOJIN_FLOAT  # the launcher must run the pin (or the candidate we hand it), not a stray override
. "$REPO/scripts/lib-pins.sh"
. "$REPO/scripts/lib-docker.sh"
DEF_VER=$(grep -oE '^DEFAULT_VERSION=[0-9.]+' "$START" | cut -d= -f2)
DEF_DIGEST=$(grep -oE '^DEFAULT_DIGEST=sha256:[0-9a-f]+' "$START" | cut -d= -f2)
CUR_IMG=$(bash "$START" --print-image)  # the pin in force
CUR=$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' "$CUR_IMG" 2>/dev/null)
[ -n "$CUR" ] && [ "$CUR" != "<no value>" ] || CUR=$(pin_value KYOJIN_VERSION "$DEF_VER")
TAG="${1:-}"
if [ -z "$TAG" ]; then
  TAG=$(curl -sf -m 10 https://api.github.com/repos/Yamz-Labs/kyojin/releases/latest \
    | python3 -c 'import sys,json;print(json.load(sys.stdin)["tag_name"])' 2>/dev/null)
  [ -n "$TAG" ] || { echo "FAIL: could not read the latest Kyojin release (offline?)"; exit 1; }
fi
TAG=${TAG#v}  # GitHub release tags are v1.9.3; the ghcr image tags are 1.9.3
case "$TAG" in [0-9]*) ;; *) echo "FAIL: '$TAG' is not an image tag like 1.9.3"; exit 1 ;; esac
[ "$TAG" = "$CUR" ] && { echo "already on $CUR - nothing to do"; exit 0; }
# one big engine at a time: halogen and the :8080 engines share the GPU heap (device-lost if both run)
OTHER=$(container_ids 8080 'gufo\|strata\|strix-llama'; container_ids 8731 halogen)
[ -n "$OTHER" ] && { echo "FAIL: another engine holds the GPU (container $(echo $OTHER)) - stop it first (./harness config)"; exit 1; }

echo "[1/4] pulling $IMG:$TAG (pinned: $CUR)"
docker pull "$IMG:$TAG" >/dev/null 2>&1 || { echo "FAIL: pull $IMG:$TAG"; exit 1; }
DIGEST=$(docker image inspect -f '{{index .RepoDigests 0}}' "$IMG:$TAG" 2>/dev/null | cut -d@ -f2)
case "$DIGEST" in sha256:*) ;; *) echo "FAIL: no registry digest for $IMG:$TAG"; exit 1 ;; esac
NEW="$IMG@$DIGEST"
bash "$START" --check || { echo "FAIL: the GLM-5.3-Flash pack is missing files (above), so no image would load it - nothing stopped"; exit 1; }
echo "      upgrading $CUR -> $TAG"

OLD_ID=$(container_ids "$PORT" kyojin)
WAS_UP=$([ -n "$OLD_ID" ] && echo 1 || echo 0)
stop_it(){ local ids; ids=$(container_ids "$PORT" kyojin); [ -z "$ids" ] || docker stop -t 30 $ids >/dev/null 2>&1; }
up(){ curl -sf -m 3 "$URL/v1/models" >/dev/null 2>&1; }
wait_up(){
  local i
  for i in $(seq 1 $((WAIT / POLL))); do
    sleep "$POLL"; [ -t 1 ] && printf '\r      waiting for Kyojin to load ... %ss (gives up at %ss)' $((i*POLL)) "$WAIT"; up && break
  done
  [ -t 1 ] && printf '\r\033[K'; up
}
rollback(){
  trap - INT TERM HUP
  echo "FAIL: $1 - rolling back to $CUR"
  stop_it
  if [ "$WAS_UP" = 1 ]; then
    setsid nohup bash "$START" > "$LOG.rollback" 2>&1 < /dev/null &
    echo "      restarting on $CUR (log: $LOG.rollback); pin unchanged"
    # wait for it: whoever sees this script exit (the wizard) must not start a second server on the same port
    wait_up && echo "      $CUR is serving again" || echo "      $CUR did not come back (see $LOG.rollback)"
  else echo "      Kyojin was not running before; left stopped. pin unchanged"; fi
  exit 1
}
if [ "$WAS_UP" = 0 ] && { [ -n "$(docker ps -q --filter "publish=$PORT" 2>/dev/null)" ] || curl -s -m 3 -o /dev/null "$URL/"; }; then
  echo "FAIL: something else serves :$PORT - stop it first (./harness config, running)"; exit 1
fi

echo "[2/4] restarting on $TAG (first start compiles kernels, the model load takes minutes)"
trap 'echo; rollback interrupted' INT TERM HUP
stop_it
rm -f "$LOG"
KYOJIN_IMAGE="$NEW" setsid nohup bash "$START" > "$LOG" 2>&1 < /dev/null &
wait_up || { tail -5 "$LOG"; rollback "not answering after ${WAIT}s (log: $LOG)"; }
echo "      answering on :$PORT"

echo "[3/4] answer + decode check"
python3 "$REPO/scripts/engine-acceptance.py" "$URL" 15 || rollback "acceptance"

echo "[4/4] updating pin $CUR → $TAG"
pin_set KYOJIN_VERSION "$DEF_VER" "$TAG" && pin_set KYOJIN_DIGEST "$DEF_DIGEST" "$DIGEST" \
  || { echo "FAIL: could not write $PINS - pin unchanged"; exit 1; }
# keep only $TAG and the rollback ($CUR): older images go
python3 "$REPO/setup/harness.py" prune kyojin --yes --images-only || echo "      WARN: could not prune old versions (./harness prune)"
echo "OK: Kyojin $CUR → $TAG, running and pinned (a harness update that ships a newer reviewed pin replaces it)"
