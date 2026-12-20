#!/usr/bin/env bash
# Install Project Maya (github.com/mw00/project-maya) from source for the saved model, the way its README describes:
# git clone the pinned release (MAYA_TAG, default: server/start-maya.sh's tested DEFAULT_TAG), then its own
# ./setup.sh --yes --no-start --model <setup id> --download-model. It compiles Maya's engine for this PC (20-40 min
# the first time) and fetches the model's files into Maya's models folder. Other models (./harness config -> model;
# MAYA_MODEL overrides) are installed by the same setup with their catalog setup id.
#   scripts/install-maya.sh [--yes]   asks first unless --yes; folder: $MAYA_DIR, else ~/coding/project-maya
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/scripts/lib-prompt.sh"
AGENT_DIR="${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}"
HP="$REPO/setup/harness.py"
START="$REPO/server/start-maya.sh"
MODEL_ID="${MAYA_MODEL:-$(cat "$AGENT_DIR/harness-model" 2>/dev/null)}"; MODEL_ID=${MODEL_ID:-glm-5.3-flash}
ID=$(python3 "$HP" model-info "$MODEL_ID" maya 2>/dev/null) || { MODEL_ID=glm-5.3-flash; ID=glm-maya-s; }
LABEL=$(python3 "$HP" model-info "$MODEL_ID" label 2>/dev/null | cut -d'(' -f1 | sed 's/[[:space:]]*$//'); LABEL=${LABEL:-$MODEL_ID}
WHAT=$(python3 "$HP" model-info "$MODEL_ID" maya_label 2>/dev/null)
GB=$(python3 "$HP" model-info "$MODEL_ID" maya_gb 2>/dev/null || python3 "$HP" model-info "$MODEL_ID" download_gb 2>/dev/null)
ABLATE="${MAYA_ABLATION:-$(cat "$AGENT_DIR/harness-maya-ablation" 2>/dev/null)}"
case "$ABLATE" in on|off) [ "$(python3 "$HP" model-info "$MODEL_ID" maya_ablate 2>/dev/null)" = 1 ] || ABLATE="" ;; *) ABLATE="" ;; esac

if MAYA_MODEL=$MODEL_ID bash "$START" --check 2>/dev/null && [ "${MAYA_REINSTALL:-0}" != 1 ]; then
  echo "  Maya already installed for $MODEL_ID ($ID)"; exit 0
fi

DIR="${MAYA_DIR:-}"
if [ -z "$DIR" ]; then
  for d in "$HOME/coding/project-maya" "$HOME/project-maya" "$HOME/maya" "$HOME/src/project-maya"; do
    [ -f "$d/maya.py" ] && { DIR=$d; break; }
  done
fi
DIR=${DIR:-$HOME/coding/project-maya}
TAG="${MAYA_TAG:-$(bash "$START" --print-tag 2>/dev/null)}"
FRESH=0

if [ ! -f "$DIR/maya.py" ] && [ ! -f "$DIR/maya.sh" ] && [ ! -f "$DIR/setup.sh" ]; then
  echo "  Project Maya ($MODEL_ID · ${WHAT:-$ID}): clone into $DIR${GB:+, then its setup downloads ~$GB GB}${TAG:+, pinned at $TAG}"
  if [ "${1:-}" != --yes ]; then
    prompt_yn "install now?" n || { echo "  aborted" >&2; exit 1; }
  fi
  mkdir -p "$(dirname "$DIR")"
  git clone https://github.com/mw00/project-maya.git "$DIR" || { echo "  git clone failed" >&2; exit 1; }
  FRESH=1
fi
if [ "$FRESH" = 1 ] && [ -n "$TAG" ]; then
  if git -C "$DIR" rev-parse -q --verify "refs/tags/v${TAG#v}^{commit}" >/dev/null 2>&1; then
    git -C "$DIR" checkout -q "v${TAG#v}"
  elif git -C "$DIR" rev-parse -q --verify "refs/tags/${TAG}^{commit}" >/dev/null 2>&1; then
    git -C "$DIR" checkout -q "$TAG"
  elif git -C "$DIR" rev-parse -q --verify "${TAG}^{commit}" >/dev/null 2>&1; then
    git -C "$DIR" checkout -q "$TAG"
  else
    echo "  ! tag $TAG not found in $DIR - using its default branch" >&2
  fi
fi
[ -f "$DIR/setup.sh" ] || { echo "  $DIR is not a Project Maya checkout (no setup.sh)" >&2; exit 1; }

EXTRA=()
[ -n "${MAYA_MODELS_DIR:-}" ] && EXTRA+=(--models-dir "$MAYA_MODELS_DIR")
[ "${MAYA_REINSTALL:-0}" = 1 ] && EXTRA+=(--setup)
[ -n "$ABLATE" ] && EXTRA+=(--ablation "$ABLATE")
[ "${MAYA_DOWNLOAD_EXTRAS:-0}" = 1 ] && EXTRA+=(--download-extras)
[ "${MAYA_NO_BUILD:-0}" = 1 ] && EXTRA+=(--no-build)
echo "  Maya setup: $DIR/setup.sh --yes --no-start --model $ID --download-model ${EXTRA[*]}"
case "$ID" in
  qwen4-*)
    if [ "${1:-}" != --yes ] || [ "${MAYA_PREVIEW:-0}" = 1 ]; then
      echo "  What Maya would download and build (plan only, nothing changed yet):"
      BROWSER=true MAYA_NO_OPEN=1 bash "$DIR/setup.sh" --yes --plan --model "$ID" --download-model "${EXTRA[@]}" \
        < /dev/null 2>&1 | sed 's/^/    /' || true
    fi ;;
esac
if [ "${1:-}" != --yes ] && [ "$FRESH" = 0 ]; then
  prompt_yn "run Maya's setup for $MODEL_ID${GB:+ (~$GB GB download)}?" n || { echo "  aborted" >&2; exit 1; }
fi
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/local-ai-harness"
mkdir -p "$CACHE"; LOG="$CACHE/maya-setup.log"  # per-user dir: a fixed /tmp name can be a planted symlink
echo "  (full Maya output: $LOG)"
BROWSER=true MAYA_NO_OPEN=1 bash "$DIR/setup.sh" --yes --no-start --model "$ID" --download-model "${EXTRA[@]}" < /dev/null 2>&1 \
  | tee "$LOG" | python3 "$REPO/scripts/quiet-maya.py"
[ "${PIPESTATUS[0]}" = 0 ] \
  || { echo "  Maya setup failed - re-run to resume (full output: $LOG), or run ./setup.sh in $DIR to see its questions" >&2; exit 1; }
CFG=$(MAYA_MODEL=$MODEL_ID bash "$START" --print-config 2>/dev/null)
[ -n "$CFG" ] || { echo "  Maya setup finished but wrote no config for $MODEL_ID ($ID) in $DIR" >&2; exit 1; }
if [ -n "$ABLATE" ]; then
  python3 - "$CFG" "$ABLATE" <<'PY'
import json, sys
p, want = sys.argv[1], sys.argv[2]
yy = json.load(open(p))
a = yy.get("ablate")
if want == "on":
    if isinstance(a, dict):
        a["default"] = True
        json.dump(yy, open(p, "w"), indent=1)
    else:
        print("  ! Maya has no refusal-direction file for this model in its config; ablation stays off")
elif want == "off":
    yy.pop("ablate", None)
    json.dump(yy, open(p, "w"), indent=1)
PY
fi
echo "  Maya installed in $DIR ($MODEL_ID: $ID${ABLATE:+, ablation $ABLATE})"
