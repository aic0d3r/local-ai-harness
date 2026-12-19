#!/usr/bin/env python3
"""Installed pi / serena-agent / uv / MCP servers vs config/tested-versions.json, for ./setup.sh --doctor.

  versions.py check [mcp.json]                one "ok TEXT" or "warn TEXT" line per finding; always exits 0
  versions.py stale [mcp.json] [--cli-only]   tab-separated "TOOL\tHAVE\tTESTED\tHINT" for tools older than tested

A flag error after an upstream release then reads "tested on serena-agent 1.7.0, you have 1.8.2" instead of a harness bug."""
import json, os, re, shutil, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTED = os.path.join(REPO, "config", "tested-versions.json")
# tool -> command whose output carries the version; MCP servers run through uvx at the pin in mcp.json, so that pin is what runs
COMMANDS = {"pi": ["pi", "--version"], "serena-agent": [os.path.expanduser("~/.local/bin/serena"), "--version"], "uv": ["uv", "--version"]}
MCP = {"semble": "semble", "duckduckgo-mcp-server": "ddg"}


def version_of(out):
    m = re.search(r"\d+\.\d+(?:\.\d+)?", out or "")
    return m.group(0) if m else ""


def installed(tool, mcp=None):
    """The version that runs, '' when the tool is absent or will not say (other doctor lines report a missing tool)."""
    if tool in MCP:
        args = ((mcp or {}).get("mcpServers", {}).get(MCP[tool]) or {}).get("args") or []
        return next((a.split("==", 1)[1] for a in args if re.match(rf"{re.escape(tool)}(\[[^\]]*\])?==", a)), "")
    try:
        r = subprocess.run(COMMANDS[tool], capture_output=True, text=True, timeout=10)
        return version_of(r.stdout + r.stderr)
    except (OSError, subprocess.TimeoutExpired):
        return ""


def key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def pi_upgrade_hint(pi_path=None):
    """Best-guess upgrade command for pi based on where the binary lives (never overwrite distro packages)."""
    p = pi_path if pi_path is not None else (shutil.which("pi") or "")
    if p.startswith(("/usr/bin/", "/bin/")):
        return "update pi via your package manager"
    if any(seg in p for seg in ("node_modules", "/npm/", "/.nvm/", "/fnm/", "/volta/", "/pnpm/")):
        return "npm i -g @earendil-works/pi-coding-agent"
    return "curl -fsSL https://pi.dev/install.sh | sh"


def upgrade_hint(tool):
    if tool == "serena-agent":
        return "uv tool upgrade serena-agent"
    if tool == "uv":
        return "uv self update"
    if tool == "pi":
        return pi_upgrade_hint()
    if tool in MCP:
        return "./setup.sh --refresh-mcp"
    return ""


def compare(tool, tested, have):
    """-> (level, text). "0.14" tested matches any 0.14.x."""
    if have == tested or have.startswith(tested + "."):
        return "ok", f"{tool} {have}"
    side = "newer" if key(have) > key(tested) else "older"
    hint = f" (update: {upgrade_hint(tool)})" if side == "older" and upgrade_hint(tool) else ""
    return "warn", (f"{tool}: tested on {tested}, you have {have} ({side}){hint}. If a flag or tool call errors, this is the likely "
                    f"cause, not the harness; config/tested-versions.json lists what each release was tested with")


def _load(mcp_path=None):
    tested = {k: v for k, v in json.load(open(TESTED)).items() if not k.startswith("_")}
    try:
        mcp = json.load(open(mcp_path)) if mcp_path else None
    except (OSError, ValueError):
        mcp = None
    return tested, mcp


def stale(mcp_path=None, cli_only=False):
    """-> [(tool, have, tested, hint)] for installed tools strictly older than tested-versions.json."""
    tested, mcp = _load(mcp_path)
    items = [(t, v) for t, v in tested.items() if not (cli_only and t in MCP)]
    if len(items) > 1:
        import threading
        haves, err = [None] * len(items), []
        def _run(i, tool):
            try:
                haves[i] = installed(tool, mcp)
            except Exception as e:
                err.append(e)
        ts = [threading.Thread(target=_run, args=(i, t), daemon=True) for i, (t, _) in enumerate(items)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        if err:
            raise err[0]
    else:
        haves = [installed(t, mcp) for t, _ in items]
    return [(t, have, v, upgrade_hint(t)) for (t, v), have in zip(items, haves)
            if have and have != v and not have.startswith(v + ".") and key(have) < key(v)]


def check(mcp_path=None):
    tested, mcp = _load(mcp_path)
    found = [compare(t, v, have) for t, v in tested.items() if (have := installed(t, mcp))]
    oks = [txt for lvl, txt in found if lvl == "ok"]
    return [f for f in found if f[0] == "warn"] + ([("ok", "tested versions: " + ", ".join(oks))] if oks else [])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    rest = sys.argv[2:]
    if cmd == "check":
        for lvl, txt in check(rest[0] if rest else None):
            print(lvl, txt)
    elif cmd == "stale":
        cli_only = "--cli-only" in rest
        paths = [a for a in rest if a != "--cli-only"]
        for t, have, need, hint in stale(paths[0] if paths else None, cli_only=cli_only):
            print(f"{t}\t{have}\t{need}\t{hint}")
    else:
        sys.exit(__doc__)
