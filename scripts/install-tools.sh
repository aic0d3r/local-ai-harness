#!/usr/bin/env bash
# Offers the two isolated user-space tools the harness needs: pi (its own installer) and Serena (uv tool install).
# Also offers to upgrade them when an installed version is older than config/tested-versions.json.
# Docker and the inference engines are never installed here: those stay manual (docs/ENGINES.md).
#   install-tools.sh          ask [y/N] for each missing or stale tool (needs a terminal)
#   install-tools.sh --yes    install/upgrade without asking (setup.sh --install-tools)
# A failed install only warns: setup.sh's own checks then report the missing/older tool.
YES=0; [ "${1:-}" = --yes ] && YES=1
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
. "$REPO/scripts/lib-prompt.sh"
want(){ [ "$YES" = 1 ] || prompt_yn "$@"; }

if ! command -v pi >/dev/null && want "Install pi (coding agent, user-space)?" n "runs the official installer: curl -fsSL https://pi.dev/install.sh | sh"; then
  f=$(mktemp) && curl -fsSL https://pi.dev/install.sh -o "$f" && sh "$f"  # a file, not a pipe: the installer keeps the terminal
  rc=$?; rm -f "$f"
  command -v pi >/dev/null && echo "  ✓ pi installed" || echo "  ! pi install failed (exit $rc): see https://pi.dev, then re-run" >&2
fi

if [ ! -x "$HOME/.local/bin/serena" ]; then
  if ! command -v uv >/dev/null; then
    echo "  ! serena needs uv (https://docs.astral.sh/uv/): install uv, then re-run ./setup.sh --install-tools" >&2
  elif want "Install Serena (symbol-level code navigation, user-space)?" n "runs: uv tool install -p 3.13 serena-agent"; then
    uv tool install -p 3.13 serena-agent && echo "  ✓ serena installed" || echo "  ! serena install failed: run uv tool install -p 3.13 serena-agent" >&2
  fi
fi

# Offer upgrades for already-installed CLIs that are strictly older than config/tested-versions.json.
# Read from fd 3 so fd 0 stays attached to the user's terminal for prompt_yn.
while IFS=$'\t' read -r -u 3 tool have need hint; do
  case "$tool" in
    serena-agent)
      if command -v uv >/dev/null && want "Upgrade Serena ($have → $need)?" n "runs: $hint"; then
        uv tool upgrade serena-agent && echo "  ✓ serena upgraded" || echo "  ! serena upgrade failed: run $hint" >&2
      fi
      ;;
    pi)
      if [[ "$hint" == *"package manager"* ]]; then
        echo "  ! pi $have is older than tested $need ($hint)"
      elif want "Upgrade pi ($have → $need)?" n "runs: $hint"; then
        if [[ "$hint" == npm* ]]; then
          npm i -g @earendil-works/pi-coding-agent && echo "  ✓ pi upgraded" || echo "  ! pi upgrade failed: run $hint" >&2
        else
          f=$(mktemp) && curl -fsSL https://pi.dev/install.sh -o "$f" && sh "$f"
          rc=$?; rm -f "$f"
          [ "$rc" = 0 ] && echo "  ✓ pi upgraded" || echo "  ! pi upgrade failed (exit $rc): run $hint" >&2
        fi
      fi
      ;;
    uv)
      if want "Upgrade uv ($have → $need)?" n "runs: $hint"; then
        uv self update && echo "  ✓ uv upgraded" || echo "  ! uv upgrade failed: run $hint" >&2
      fi
      ;;
  esac
done 3< <(python3 "$REPO/setup/versions.py" stale --cli-only 2>/dev/null)
exit 0
