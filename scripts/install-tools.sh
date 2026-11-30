#!/usr/bin/env bash
# Offers the two isolated user-space tools the harness needs: pi (its own installer) and Serena (uv tool install).
# Docker and the inference engines are never installed here: those stay manual (docs/ENGINES.md).
#   install-tools.sh          ask [y/N] for each missing tool (needs a terminal)
#   install-tools.sh --yes    install the missing ones without asking (setup.sh --install-tools)
# A failed install only warns: setup.sh's own checks then report the missing tool.
YES=0; [ "${1:-}" = --yes ] && YES=1
. "$(dirname "$(readlink -f "$0")")/lib-prompt.sh"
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
exit 0
