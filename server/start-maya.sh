#!/usr/bin/env bash
# Start Project Maya (github.com/mw00/project-maya) on the saved model, from its own checkout. Maya serves an
# OpenAI-compatible API on :8080 (MAYA_PORT) and its dashboard at /; scripts/install-maya.sh clones the pinned
# release and runs Maya's setup for the model named in config/profiles.json (catalog "maya"/"maya_cfg").
# One big engine at a time: stop halogen/gufo/Strata first (the wizard does that for you).
#   --print-dir    the source checkout (empty when not installed)
#   --print-config the installed model's maya-*.json (empty when that model is not set up)
#   --print-run    the run script / config that starts the saved model (empty when not installed)
#   --print-model  the model weights path from the config, when it names one
#   --print-tag    the tested release install-maya.sh checks out on a fresh clone
#   --check        exit 0 when the checkout and the saved model's config are both present
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
DEFAULT_TAG=1.2.35  # tested here; update scripts/upgrade-maya.sh moves it, MAYA_TAG overrides
PORT=${MAYA_PORT:-8080}
HP="$HERE/../setup/harness.py"

DIR=""
for d in "${MAYA_DIR:-}" "$HOME/coding/project-maya" "$HOME/project-maya" "$HOME/maya" "$HOME/src/project-maya"; do
  [ -n "$d" ] && { [ -f "$d/maya.py" ] || [ -f "$d/maya.sh" ]; } && { DIR=$(cd "$d" && pwd); break; }
done

case "${1:-}" in
  --print-dir) [ -n "$DIR" ] && echo "$DIR"; exit 0 ;;
  --print-tag) echo "$DEFAULT_TAG"; exit 0 ;;
esac

MODEL="${MAYA_MODEL:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}"; MODEL=${MODEL:-glm-5.3-flash}
ID=$(python3 "$HP" model-info "$MODEL" maya 2>/dev/null) || {
  MODEL=glm-5.3-flash
  ID=$(python3 "$HP" model-info "$MODEL" maya 2>/dev/null) || ID=glm-maya-s
}
CFG_NAME=$(python3 "$HP" model-info "$MODEL" maya_cfg 2>/dev/null) || CFG_NAME="maya-$ID.json"
STATIC_ID=$(python3 "$HP" model-info "$MODEL" maya_default 2>/dev/null) || STATIC_ID="$ID"
STATIC_CFG=$(python3 "$HP" model-info "$MODEL" maya_cfg_default 2>/dev/null) || STATIC_CFG="maya-$STATIC_ID.json"

cfg_file() {
  if [ -n "${MAYA_CONFIG:-}" ]; then [ -f "$MAYA_CONFIG" ] && echo "$MAYA_CONFIG"; return 0; fi
  [ -n "$DIR" ] || return 0
  local base f
  for base in "${CFG_NAME%.json}" "${STATIC_CFG%.json}" "maya-$ID" "maya-$STATIC_ID"; do
    for f in "$DIR/$base.json" "$DIR/$base-hip.json" "$DIR/$base-metal.json" "$DIR/$base-intel.json" "$DIR/$base-cpu.json"; do
      [ -f "$f" ] && { echo "$f"; return 0; }
    done
  done
  [ -f "$DIR/$CFG_NAME" ] && { echo "$DIR/$CFG_NAME"; return 0; }
  [ -f "$DIR/$STATIC_CFG" ] && { echo "$DIR/$STATIC_CFG"; return 0; }
  return 0
}

case "${1:-}" in
  --print-config) cfg_file; exit 0 ;;
  --print-run)
    CFG=$(cfg_file)
    if [ -n "$CFG" ]; then
      RUN="$DIR/run-$(basename "${CFG%.json}").sh"
      if [ -f "$RUN" ]; then echo "$RUN"; else echo "$CFG"; fi
      exit 0
    fi
    for RUN in "$DIR/run-$(basename "${CFG_NAME%.json}").sh" "$DIR/run-$(basename "${STATIC_CFG%.json}").sh" "$DIR/run-maya-$ID.sh" "$DIR/run-maya-$STATIC_ID.sh"; do
      [ -n "$DIR" ] && [ -f "$RUN" ] && { echo "$RUN"; exit 0; }
    done
    exit 0 ;;
  --print-model)
    CFG=$(cfg_file); [ -n "$CFG" ] || exit 0
    python3 - "$CFG" <<'PY' 2>/dev/null
import json, sys
c = json.load(open(sys.argv[1]))
out = c.get("model_dir") or c.get("model") or ""
if not out:
    args = [str(x) for x in (c.get("args") or [])]
    for flag in ("--model", "--glm-pack", "--pack", "--gguf", "--gguf-dir"):
        if flag in args[:-1]:
            out = args[args.index(flag) + 1]
            break
if out: print(out)
PY
    exit 0 ;;
  --check) [ -n "$DIR" ] && [ -n "$(cfg_file)" ] && exit 0 || exit 1 ;;
  --install) shift; exec bash "$HERE/../scripts/install-maya.sh" "$@" ;;
esac

if [ -z "$DIR" ]; then
  echo "Project Maya not found (looked in \$MAYA_DIR, ~/coding/project-maya, ~/project-maya, ~/maya, ~/src/project-maya)" >&2
  echo "install it with scripts/install-maya.sh (or ./setup.sh, which offers it), or set MAYA_DIR" >&2
  exit 1
fi
CFG=$(cfg_file)
if [ -z "$CFG" ]; then
  echo "Maya has no config for $MODEL ($CFG_NAME) in $DIR: scripts/install-maya.sh sets it up (or ./harness use maya)" >&2
  exit 1
fi
. "$HERE/../scripts/lib-docker.sh"
refuse_second_copy Maya "$DIR" maya.py maya.sh serve/server.py
export MAYA_NO_OPEN="${MAYA_NO_OPEN:-1}"  # background service: do not pop a browser tab
cd "$DIR" || exit 1
exec bash "$DIR/maya.sh" --config "$CFG" --port "$PORT"
