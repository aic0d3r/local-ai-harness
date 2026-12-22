#!/usr/bin/env bash
# upgrade-ciru.sh - upgrade CIRU (hrx-loom + Hugging Face package rev for Qwen4, or git tag for Inkling 2 Mini),
# restart on it, run the acceptance battery, and only move the pin if everything passes.
#   scripts/upgrade-ciru.sh [version|sha|tag]  (default: latest PyPI hrx-loom + HF rev, or highest git v* tag)
# Rollback is automatic: any failed check restores the previous version and restarts it (if CIRU was up).
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
START="$REPO/server/start-ciru.sh"
PORT=${CIRU_PORT:-18753}; export CIRU_PORT=$PORT
POLL=${CIRU_POLL_S:-10}
WAIT=${CIRU_WAIT_S:-600}
URL=http://127.0.0.1:$PORT
mkdir -p "$HOME/.cache"; LOG="$HOME/.cache/ciru-upgrade.log"

. "$REPO/scripts/lib-pins.sh"
. "$REPO/scripts/lib-docker.sh"

AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
FAMILY="${CIRU_FAMILY:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}"
LOOM=0
case "$FAMILY" in
  tess-4.5) echo "FAIL: tess-4.5 uses its bundled runtime (v1.6.0) - nothing to upgrade"; exit 1 ;;
  qwen4-q4|qwen4|qwen4-crown|qwen4-ultra|mistral-5-nano|mistral-5-nano-crown) LOOM=1 ;;
esac

# loom-serve (Qwen4, Mistral), or vLLM (Inkling): serve.sh execs it as a python process, so only the served name says it is ours
ciru_pids(){ ps -eo pid=,args= | awk -v me=$$ -v pp=$PPID '$1!=me && $1!=pp && ($0 ~ /\/loom-serve([[:space:]]|$)/ || $0 ~ /served-model-name ciru-/) && !/awk/ {print $1}'; }
up(){ curl -sf -m 3 "$URL/v1/models" | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("data") else 1)' 2>/dev/null; }

ARG="${1:-}"
CUR_REV="" NEW_REV="" DEF_REV="" REV_PIN="" HF_REPO=""
if [ "$LOOM" = 1 ]; then
  DEF=$(grep -oE '^DEFAULT_LOOM_VERSION=[0-9.]+' "$START" | cut -d= -f2)
  LOOM_VENV=${CIRU_LOOM_VENV:-$HOME/.venvs/ciru-loom}
  CUR=$(ls -d "$LOOM_VENV"/lib/python*/site-packages/hrx_loom-*.dist-info 2>/dev/null | head -1 | sed 's|.*/hrx_loom-||;s|\.dist-info$||')
  CUR=${CUR:-$(pin_value CIRU_LOOM_VERSION "$DEF")}
  PIN=CIRU_LOOM_VERSION
  read -r HF_REPO PIN_REV < <(CIRU_FAMILY="$FAMILY" bash "$START" --print-hf)
  MDIR=$(dirname "$(CIRU_FAMILY="$FAMILY" bash "$START" --print-model)")
  DISK_REV=$(cat "$MDIR/.hf-rev" 2>/dev/null || true)
  CUR_REV="${DISK_REV:-$PIN_REV}"
  if [ "$FAMILY" = qwen4-ultra ]; then
    REV_PIN=CIRU_ULTRA_REV; DEF_REV=$(grep -oE '^DEFAULT_ULTRA_REV=[0-9a-f]+' "$START" | cut -d= -f2)
  elif [ "$FAMILY" = qwen4-crown ]; then
    REV_PIN=CIRU_CROWN_REV; DEF_REV=$(grep -oE '^DEFAULT_CROWN_REV=[0-9a-f]+' "$START" | cut -d= -f2)
  elif [ "$FAMILY" = mistral-5-nano ]; then
    REV_PIN=CIRU_M5N_REV; DEF_REV=$(grep -oE '^DEFAULT_M5N_REV=[0-9a-f]+' "$START" | cut -d= -f2)
  elif [ "$FAMILY" = mistral-5-nano-crown ]; then
    REV_PIN=CIRU_M5N_CROWN_REV; DEF_REV=$(grep -oE '^DEFAULT_M5N_CROWN_REV=[0-9a-f]+' "$START" | cut -d= -f2)
  else
    REV_PIN=CIRU_QWEN4_REV; DEF_REV=$(grep -oE '^DEFAULT_QWEN4_REV=[0-9a-f]+' "$START" | cut -d= -f2)
  fi
  TAG="$CUR"; NEW_REV="$CUR_REV"
  if [[ "$ARG" =~ ^[0-9a-f]{40}$ ]]; then
    NEW_REV="$ARG"
  elif [ -n "$ARG" ]; then
    TAG="${ARG#v}"
  else
    TAG=$(curl -sf -m 10 https://pypi.org/pypi/hrx-loom/json | python3 -c 'import json,sys; print(json.load(sys.stdin)["info"]["version"])' 2>/dev/null)
    NEW_REV=$(curl -sf -m 10 "https://huggingface.co/api/models/$HF_REPO" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("sha",""))' 2>/dev/null)
    [ -n "$TAG" ] || [ -n "$NEW_REV" ] || { echo "FAIL: could not reach PyPI or Hugging Face (offline?)"; exit 1; }
    TAG="${TAG:-$CUR}"; NEW_REV="${NEW_REV:-$CUR_REV}"
  fi
  # pre-.hf-rev install: if the launcher default was already bumped to $NEW_REV, force a sync so disk catches up
  NEED_REV=0
  [ "$NEW_REV" != "$CUR_REV" ] || [ "$NEW_REV" != "$PIN_REV" ] || { [ -z "$DISK_REV" ] && [ -d "$MDIR" ] && [ -z "$ARG" ]; } && NEED_REV=1
  [ "$TAG" = "$CUR" ] && [ "$NEED_REV" = 0 ] && { echo "already on hrx-loom $CUR (${CUR_REV:0:7}) - nothing to do"; exit 0; }
  OLD_VER=$(sed -nE 's/^# .*\b(v[0-9]+(\.[0-9]+)+)\b.*/\1/p' "$MDIR/README.md" 2>/dev/null | head -1)
  NEW_VER=""
  if [ "$NEED_REV" = 1 ]; then
    NEW_VER=$(curl -sf -m 8 "https://huggingface.co/$HF_REPO/raw/$NEW_REV/README.md" 2>/dev/null | head -c 2048 | sed -nE 's/^# .*\b(v[0-9]+(\.[0-9]+)+)\b.*/\1/p' | head -1)
  fi
  if [ "$TAG" != "$CUR" ] && [ "$NEED_REV" = 1 ]; then
    OLD_LABEL="hrx-loom $CUR (${OLD_VER:-${CUR_REV:0:7}})"
    LABEL="hrx-loom $TAG (${NEW_VER:-${NEW_REV:0:7}})"
  elif [ "$TAG" != "$CUR" ]; then
    OLD_LABEL="hrx-loom $CUR"
    LABEL="hrx-loom $TAG"
  else
    OLD_LABEL="${OLD_VER:-${CUR_REV:0:7}}"
    LABEL="${NEW_VER:-${NEW_REV:0:7}}"
  fi
else
  DEF=$(grep -oE '^DEFAULT_TAG=[^ ]+' "$START" | cut -d= -f2)
  SRC=$(bash "$START" --print-dir)
  CUR=$(git -C "$SRC" describe --tags 2>/dev/null || pin_value CIRU_TAG "$DEF")
  PIN=CIRU_TAG
  TAG="$ARG"
  if [ -z "$TAG" ]; then
    [ -d "$SRC/.git" ] && git -C "$SRC" fetch -q --tags origin 2>/dev/null || true
    TAG=$(curl -sf -m 10 "https://api.github.com/repos/ciru-ai/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151/tags?per_page=100" \
      | python3 -c 'import json,re,sys; ts=[t["name"] for t in json.load(sys.stdin) if re.search(r"\d+\.\d+", t["name"])]; print(max(ts, key=lambda s: tuple(map(int, re.findall(r"\d+", s)))) if ts else "")' 2>/dev/null)
    [ -n "$TAG" ] || [ ! -d "$SRC/.git" ] || TAG=$(git -C "$SRC" tag -l 'v[0-9]*' | sort -V | tail -1)
    [ -n "$TAG" ] || { echo "FAIL: could not list CIRU tags (offline?)"; exit 1; }
  fi
  [ "$TAG" = "$CUR" ] && { echo "already on $CUR - nothing to do"; exit 0; }
  LABEL="$TAG"; OLD_LABEL="$CUR"
fi

refuse_if_other_engine ciru

WAS_UP=$([ -n "$(ciru_pids)" ] || up && echo 1 || echo 0)
INSTALLED_LOOM=0 INSTALLED_REV=0 INSTALLED_TAG=0

stop_ciru(){
  local p; p=$(ciru_pids)
  [ -n "$p" ] || return 0
  kill $p 2>/dev/null
  for _ in $(seq 1 30); do sleep 1; [ -n "$(ciru_pids)" ] || return 0; done  # vLLM needs a while to end its GPU worker; -9 orphans it
  kill -9 $(ciru_pids) 2>/dev/null; sleep 1
}

start_ver(){
  if [ "$LOOM" = 1 ]; then
    CIRU_LOOM_VERSION="$1" CIRU_HF_REV="$2" setsid nohup bash "$START" > "$3" 2>&1 < /dev/null &
  else
    CIRU_TAG="$1" setsid nohup bash "$START" > "$3" 2>&1 < /dev/null &
  fi
}

rollback(){
  trap - INT TERM HUP
  echo "FAIL: $1 - rolling back to $OLD_LABEL"
  stop_ciru
  if [ "$LOOM" = 1 ]; then
    [ "$INSTALLED_LOOM" = 1 ] && [ -x "$LOOM_VENV/bin/python" ] && { uv pip install -q --python "$LOOM_VENV/bin/python" "hrx-loom[hf]==$CUR" huggingface_hub || echo "      WARN: could not reinstall hrx-loom $CUR"; }
    [ "$INSTALLED_REV" = 1 ] && { CIRU_LOOM_VERSION="$CUR" CIRU_HF_REV="$CUR_REV" bash "$START" --install >/dev/null 2>&1 || echo "      WARN: could not restore ${CUR_REV:0:7}"; }
  elif [ "$INSTALLED_TAG" = 1 ]; then
    CIRU_TAG="$CUR" bash "$START" --install >/dev/null 2>&1 || echo "      WARN: could not reinstall $CUR"
  fi
  if [ "$WAS_UP" = 1 ]; then
    start_ver "$CUR" "$CUR_REV" "$LOG.rollback"
    local pid=$!
    echo "      restarting on $OLD_LABEL (log: $LOG.rollback); pin unchanged"
    for _ in $(seq 1 $((WAIT / POLL + 1))); do kill -0 "$pid" 2>/dev/null || break; up && break; sleep "$POLL"; done
    up && echo "      $OLD_LABEL is serving again" || echo "      $OLD_LABEL did not come back (see $LOG.rollback)"
  else
    echo "      CIRU was not running before; left stopped. pin unchanged"
  fi
  exit 1
}

trap 'echo; rollback interrupted' INT TERM HUP

if [ "$OLD_LABEL" = "$LABEL" ]; then
  echo "[1/4] syncing CIRU $LABEL"
else
  echo "[1/4] installing CIRU $LABEL (was: $OLD_LABEL)"
fi
stop_ciru
# the checks below ask the port: anything still on it would answer them in the new version's place
up && { trap - INT TERM HUP; echo "FAIL: something that is not CIRU still answers on :$PORT - stop it first (./harness config, running); nothing installed"; exit 1; }
if [ "$LOOM" = 1 ]; then
  if [ "$TAG" != "$CUR" ]; then
    INSTALLED_LOOM=1
    if [ -x "$LOOM_VENV/bin/python" ]; then
      uv pip install -q --python "$LOOM_VENV/bin/python" "hrx-loom[hf]==$TAG" huggingface_hub || rollback "install hrx-loom $TAG"
    else
      CIRU_LOOM_VERSION="$TAG" CIRU_HF_REV="$NEW_REV" bash "$START" --install || rollback "install hrx-loom $TAG"
    fi
  fi
  if [ "$NEED_REV" = 1 ]; then
    INSTALLED_REV=1
    CIRU_LOOM_VERSION="$TAG" CIRU_HF_REV="$NEW_REV" bash "$START" --install || rollback "install HF ${NEW_REV:0:7}"
  fi
else
  INSTALLED_TAG=1
  CIRU_TAG="$TAG" bash "$START" --install || rollback "install $TAG"
fi

echo "[2/4] starting CIRU on $LABEL"
rm -f "$LOG"
start_ver "$TAG" "$NEW_REV" "$LOG"
PID=$!
for i in $(seq 1 $((WAIT / POLL + 1))); do
  sleep "$POLL"
  kill -0 "$PID" 2>/dev/null || break
  up && break
done
up || { tail -10 "$LOG" 2>/dev/null; rollback "not healthy after ${WAIT}s (log: $LOG)"; }

echo "[3/4] acceptance check"
python3 "$REPO/scripts/engine-acceptance.py" "$URL" 20 || rollback "acceptance"

if [ "$OLD_LABEL" = "$LABEL" ]; then
  echo "[4/4] pinning CIRU $LABEL"
else
  echo "[4/4] updating pin $OLD_LABEL → $LABEL"
fi
if [ "$LOOM" = 1 ]; then
  if [ "$TAG" != "$CUR" ]; then
    pin_set "$PIN" "$DEF" "$TAG" "$CUR" || { echo "FAIL: could not write $PINS - pin unchanged"; exit 1; }
  fi
  if [ "$NEW_REV" != "$CUR_REV" ] || [ "$NEW_REV" != "$PIN_REV" ]; then
    pin_set "$REV_PIN" "$DEF_REV" "$NEW_REV" "${PIN_REV:-$CUR_REV}" || { echo "FAIL: could not write $PINS - pin unchanged"; exit 1; }
  fi
else
  pin_set "$PIN" "$DEF" "$TAG" "$CUR" || { echo "FAIL: could not write $PINS - pin unchanged"; exit 1; }
fi
if [ "$OLD_LABEL" = "$LABEL" ]; then
  echo "OK: CIRU $LABEL, validated and pinned"
else
  echo "OK: CIRU $OLD_LABEL → $LABEL, validated and pinned"
fi
