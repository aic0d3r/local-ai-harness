"""Pure bundle manifest and flag/env builders for the Harbor adapter (importable without `harbor`)."""

from __future__ import annotations

import json
import shlex
import tomllib
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCK_DIR = Path(__file__).resolve().parent / "lock"
REMOTE_ROOT = PurePosixPath("/tmp/local-ai-harness")
REMOTE_LOCK = PurePosixPath("/tmp/local-ai-harness-lock")

# Exact repo files uploaded into each Harbor task container.
# Relative layout mirrors extensions/ so every `../harness-profile/index.ts` import works verbatim.
BUNDLE_FILES: tuple[tuple[Path, str], ...] = (
    (REPO_ROOT / "extensions" / "harness-profile" / "index.ts", "harness-profile/index.ts"),
    (REPO_ROOT / "extensions" / "tool-hardening" / "core.ts", "tool-hardening/core.ts"),
    (REPO_ROOT / "extensions" / "tool-hardening" / "index.ts", "tool-hardening/index.ts"),
    (REPO_ROOT / "extensions" / "tool-trim" / "core.ts", "tool-trim/core.ts"),
    (REPO_ROOT / "extensions" / "tool-trim" / "index.ts", "tool-trim/index.ts"),
    (REPO_ROOT / "extensions" / "syntax-guard.ts", "syntax-guard.ts"),
    (REPO_ROOT / "extensions" / "image-prune.ts", "image-prune.ts"),
    (REPO_ROOT / "harness_harbor" / "harbor-mode" / "core.ts", "harbor-mode/core.ts"),
    (REPO_ROOT / "harness_harbor" / "harbor-mode" / "index.ts", "harbor-mode/index.ts"),
)

EXTENSION_ENTRYPOINTS: tuple[str, ...] = (
    "harbor-mode/index.ts",
    "tool-hardening/index.ts",
    "tool-trim/index.ts",
    "syntax-guard.ts",
    "image-prune.ts",
)

DEFAULT_ENV: dict[str, str] = {
    "HARNESS_BASH_TIMEOUT": "300",
    "TOOL_TRIM_MAX_CHARS": "12000",
    "TOOL_TRIM_MAX_READ_CHARS": "20000",
    "TOOL_TRIM_NO_SERENA_NUDGE": "1",
    "PI_MAX_HISTORY_IMAGES": "4",
}

PASSTHROUGH_ENV: tuple[str, ...] = (
    "HARNESS_BASH_TIMEOUT",
    "HARNESS_TRIAL_TIMEOUT_S",
    "HARNESS_FINISH_GATE",
    "HARNESS_HARBOR_NO_SEMBLE",
    "HARNESS_HARBOR_FORCE_SEMBLE",
    "TOOL_TRIM_MAX_CHARS",
    "TOOL_TRIM_MAX_READ_CHARS",
    "TOOL_TRIM_NO_SERENA_NUDGE",
    "PI_MAX_HISTORY_IMAGES",
    "PI_IMAGE_PRUNE_AT",
)


def lock_pi_version(lock_dir: Path = LOCK_DIR) -> str | None:
    """Return the pinned Pi version in harness_harbor/lock/package.json, or None if absent."""
    pkg = lock_dir / "package.json"
    if not pkg.is_file() or not (lock_dir / "package-lock.json").is_file():
        return None
    try:
        deps = json.loads(pkg.read_text(encoding="utf-8")).get("dependencies", {})
        val = deps.get("@earendil-works/pi-coding-agent")
        return str(val) if isinstance(val, str) and val else None
    except (OSError, ValueError):
        return None


def build_extension_flags(remote_root: PurePosixPath = REMOTE_ROOT) -> str:
    return " ".join(f"--extension {shlex.quote((remote_root / ep).as_posix())}" for ep in EXTENSION_ENTRYPOINTS)


def task_agent_timeout(task_toml: Path) -> float | None:
    """[agent].timeout_sec from a Harbor task.toml: Harbor (0.30) keeps the trial timeout to itself."""
    try:
        value = tomllib.loads(task_toml.read_text(encoding="utf-8")).get("agent", {}).get("timeout_sec")
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def merge_agent_env(overrides: dict[str, str | None], trial_timeout_s: float | int | None = None) -> dict[str, str]:
    env = dict(DEFAULT_ENV)
    if trial_timeout_s and trial_timeout_s > 0:
        env["HARNESS_TRIAL_TIMEOUT_S"] = str(int(trial_timeout_s))
    for key in PASSTHROUGH_ENV:
        val = overrides.get(key)
        if val is not None and val != "":
            env[key] = str(val)
    return env


def semble_install_command() -> str:
    """Best-effort install + offline model pre-warm for `semble` during Harbor container setup.
    Skips small non-repo workspaces (<100 source files, e.g. Terminal-Bench tasks where search_code
    is unused and install adds ~50s), and never fails if a container lacks Python 3.10+ or wheel tools."""
    return (
        "set +e; "
        'if [ "${HARNESS_HARBOR_FORCE_SEMBLE:-0}" != "1" ]; then '
        '  n=$(find . /app -maxdepth 4 -type f \\( '
        '-name "*.py" -o -name "*.ts" -o -name "*.tsx" -o -name "*.js" -o -name "*.jsx" '
        '-o -name "*.go" -o -name "*.rs" -o -name "*.java" -o -name "*.c" -o -name "*.cpp" -o -name "*.h" '
        '\\) -not -path "*/.git/*" -not -path "*/node_modules/*" -not -path "*/.venv/*" 2>/dev/null | head -n 100 | wc -l); '
        '  if [ "${n:-0}" -lt 100 ]; then exit 0; fi; '
        "fi; "
        "if ! command -v semble >/dev/null 2>&1; then "
        "  if command -v uv >/dev/null 2>&1; then uv tool install --quiet semble==0.9.2 || true; "
        "  elif command -v python3 >/dev/null 2>&1; then "
        "    python3 -m pip install --quiet --break-system-packages semble==0.9.2 2>/dev/null "
        "    || python3 -m pip install --quiet --user semble==0.9.2 2>/dev/null || true; "
        "  fi; "
        "fi; "
        'export PATH="$HOME/.local/bin:$PATH"; '
        "if command -v semble >/dev/null 2>&1; then "
        "  mkdir -p /tmp/semble-warm && printf 'def warm(): return 1\\n' > /tmp/semble-warm/a.py "
        "  && semble search warm /tmp/semble-warm >/dev/null 2>&1 || true; "
        "  rm -rf /tmp/semble-warm; "
        "fi; "
        "exit 0"
    )
