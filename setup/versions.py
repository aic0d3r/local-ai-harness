#!/usr/bin/env python3
"""Installed pi / serena-agent / uv / MCP servers vs config/tested-versions.json, for ./setup.sh --doctor.

  versions.py check [mcp.json]   one "ok TEXT" or "warn TEXT" line per finding; always exits 0 (drift is a hint, not a failure)

A flag error after an upstream release then reads "tested on serena-agent 1.7.0, you have 1.8.2" instead of a harness bug."""
import json, os, re, subprocess, sys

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


def compare(tool, tested, have):
    """-> (level, text). "0.13" tested matches any 0.13.x."""
    if have == tested or have.startswith(tested + "."):
        return "ok", f"{tool} {have}"
    side = "newer" if key(have) > key(tested) else "older"
    return "warn", (f"{tool}: tested on {tested}, you have {have} ({side}). If a flag or tool call errors, this is the likely "
                    f"cause, not the harness; config/tested-versions.json lists what each release was tested with")


def check(mcp_path=None):
    tested = {k: v for k, v in json.load(open(TESTED)).items() if not k.startswith("_")}
    try:
        mcp = json.load(open(mcp_path)) if mcp_path else None
    except (OSError, ValueError):
        mcp = None
    found = [compare(t, v, have) for t, v in tested.items() if (have := installed(t, mcp))]
    oks = [txt for lvl, txt in found if lvl == "ok"]
    return [f for f in found if f[0] == "warn"] + ([("ok", "tested versions: " + ", ".join(oks))] if oks else [])


if __name__ == "__main__":
    if sys.argv[1:2] != ["check"]:
        sys.exit(__doc__)
    for lvl, txt in check(sys.argv[2] if len(sys.argv) > 2 else None):
        print(lvl, txt)
