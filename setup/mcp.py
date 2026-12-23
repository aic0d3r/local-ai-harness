#!/usr/bin/env python3
"""Canonical pi MCP configuration: fresh write, stale-layout migration, explicit refresh, doctor check.

  python3 setup/mcp.py write    PATH   # no mcp.json yet: write serena + ddg + jina + semble
  python3 setup/mcp.py migrate  PATH   # existing: add --project-from-cwd/ddg/semble; upgrade an exact stale layout
  python3 setup/mcp.py refresh  PATH   # existing: reset serena/semble exposure and ensure ddg (backup first)
  python3 setup/mcp.py check    PATH   # print drift lines for --doctor, or nothing

Stdlib only. Only exact-match stale layouts are migrated; customized exposure is left alone.
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jsonio
import versions

SERENA_COMMAND = "~/.local/bin/serena"
# Serena 2.0+ sets agent_interface: REPL in serena_config.template.yml for new installs; the harness wraps
# Serena's discrete tools in pi's own codemode (toolExposure + AGENTS.md), so force --agent-interface tools.
SERENA_ARGS = ["start-mcp-server", "--project-from-cwd", "--agent-interface", "tools"]
SERENA_DESC = "Serena LSP toolbox: symbol-precise code navigation, diagnostics, and edits"
# "activate_project first" made small models call it with guessed args; --project-from-cwd already activates
OLD_SERENA_DESC = SERENA_DESC + " (activate_project first)"

CORE_DIRECT = {
    "activate_project": "direct",
    "find_symbol": "direct",
    "get_symbols_overview": "direct",
    "find_referencing_symbols": "direct",
    "search_for_pattern": "direct",
    "get_diagnostics_for_file": "direct",
    "replace_symbol_body": "direct",
    "insert_after_symbol": "direct",
    "rename_symbol": "direct",
}
HIDDEN = {
    "safe_delete_symbol": "hidden",
    "delete_memory": "hidden",
    "rename_memory": "hidden",
    "edit_memory": "hidden",
    "execute_shell_command": "hidden",
    "create_text_file": "hidden",
    "read_file": "hidden",
    "list_dir": "hidden",
    "find_file": "hidden",
    "open_dashboard": "hidden",
    "get_current_config": "hidden",
    "onboarding": "hidden",
    "initial_instructions": "hidden",
}

SEMBLE_COMMAND = "uvx"
SEMBLE_ARGS = ["--from", "semble[mcp]==0.9.2", "semble"]
OLD_SEMBLE_ARGS = (["--from", "semble[mcp]==0.6.2", "semble"],)
SEMBLE_DESC = ("Semble instant semantic code search (local or remote git repos; replaced the NPU rag "
               "pipeline - A/B 17/18 vs 13/18, 2026-10-10)")
# serena and semble are script-only (codemode): their ~6k tokens of declarations were read again on every cold
# prompt (~12 s at osmos's ~440 tok/s prefill); only the core tools and ddg are declared to the model
SEMBLE_EXPOSURE = {"*": "codemode"}
OLD_SEMBLE = {"search": "direct", "find_related": "direct", "*": "hidden"}

DDG_COMMAND = "uvx"
DDG_ARGS = ["--from", "duckduckgo-mcp-server[browser]==0.8.0", "duckduckgo-mcp-server"]
OLD_DDG_ARGS = (["--from", "duckduckgo-mcp-server[browser]==0.7.0", "duckduckgo-mcp-server"],)
DDG_DESC = "DuckDuckGo web search + page reading (no API key; lightweight Jina alternative)"
DDG_EXPOSURE = {"search": "direct", "fetch_content": "direct", "expand_link": "direct", "*": "hidden"}
DDG_ENV = {"DDG_PARSE_MODE": "markdown"}

JINA_DESC = "Jina web search and page reading (enable via /mcp; needs the key file)"
JINA_KEY = "~/.config/opencode/jina.key"


def serena_exposure():
    """Shipped serena map: destructive/duplicate tools hidden, everything else script-only (codemode)."""
    return {**HIDDEN, "*": "codemode"}


# Exact layouts written by older setup.sh / config examples. Anything else is user customization.
OLD_NINE = {**CORE_DIRECT, **HIDDEN, "*": "codemode"}  # shipped until 2026-11-22: 9 tools direct
OLD_GENERATED = {**CORE_DIRECT, "*": "hidden"}
OLD_16 = {
    "activate_project": "direct",
    "find_symbol": "direct",
    "get_symbols_overview": "direct",
    "find_referencing_symbols": "direct",
    "search_for_pattern": "direct",
    "get_diagnostics_for_file": "direct",
    "replace_symbol_body": "direct",
    "insert_after_symbol": "direct",
    "rename_symbol": "direct",
    "onboarding": "direct",
    "list_memories": "direct",
    "read_memory": "direct",
    "write_memory": "direct",
    "replace_content": "direct",
    "find_declaration": "direct",
    "find_implementations": "direct",
    "*": "hidden",
}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, data):
    jsonio.put(path, data, 2)  # atomic: temp file + rename


def backup_once(path, suffix):
    """Keep the pre-change file; never overwrite the first backup on later runs."""
    bak = path + suffix
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
    return bak


def semble_server():
    return {
        "command": SEMBLE_COMMAND,
        "args": list(SEMBLE_ARGS),
        "exposure": "codemode",
        "toolExposure": dict(SEMBLE_EXPOSURE),
        "description": SEMBLE_DESC,
    }


def ddg_server():
    return {
        "command": DDG_COMMAND,
        "args": list(DDG_ARGS),
        "enabled": True,
        "exposure": "hidden",
        "toolExposure": dict(DDG_EXPOSURE),
        "env": dict(DDG_ENV),
        "description": DDG_DESC,
    }


def canonical_servers():
    servers = {
        "serena": {
            "command": SERENA_COMMAND,
            "args": list(SERENA_ARGS),
            "exposure": "codemode",
            "toolExposure": serena_exposure(),
            "description": SERENA_DESC,
        },
        "ddg": ddg_server(),
        "jina": {
            "url": "https://mcp.jina.ai/v1",
            "headers": {"Authorization": "!echo Bearer $(cat %s)" % JINA_KEY},
            "enabled": False,
            "description": JINA_DESC,
        },
        "semble": semble_server(),
    }
    if not os.path.exists(os.path.expanduser(JINA_KEY)):
        servers["jina"]["headers"] = {"Authorization": "${JINA_API_KEY}"}
    return servers


def cmd_write(path):
    save(path, {"mcpServers": canonical_servers()})
    print("  wrote mcp.json (ddg direct x3; serena and semble via codemode; jina disabled)")


def names_project(args):
    """--project-from-cwd already there, or a --project <path> of the user's: Serena refuses the two together."""
    return any(str(a).startswith("--project") for a in args)


def has_agent_interface(args):
    return any(str(a).startswith("--agent-interface") for a in args)


def serena_is_v2():
    """True only when installed Serena is 2.0+; Serena 1.x rejects --agent-interface."""
    have = versions.installed("serena-agent")
    return bool(have) and versions.key(have) >= (2, 0)


def cmd_migrate(path):
    m = load(path)
    servers = m.setdefault("mcpServers", {})
    changed = False

    s = servers.get("serena")
    if s is not None:
        args = s.setdefault("args", [])
        if not names_project(args):
            args.append("--project-from-cwd")
            changed = True
            print("  serena: added --project-from-cwd (auto-activates the cwd project)")
        if serena_is_v2() and not has_agent_interface(args):
            args.extend(["--agent-interface", "tools"])
            changed = True
            print("  serena: added --agent-interface tools (Serena 2.x defaults to REPL; harness expects discrete tools)")
        if s.get("description") == OLD_SERENA_DESC:
            s["description"] = SERENA_DESC
            changed = True
            print("  serena: dropped 'activate_project first' from its note (the cwd project is auto-activated)")
        te = s.get("toolExposure")
        if (s.get("exposure") == "hidden" and (te == OLD_GENERATED or te == OLD_16)) or (
                s.get("exposure") == "codemode" and te == OLD_NINE):
            s["exposure"] = "codemode"
            s["toolExposure"] = serena_exposure()
            changed = True
            print("  serena: migrated a stale layout to codemode only (no tools declared directly)")

    if "ddg" not in servers:
        servers["ddg"] = ddg_server()
        changed = True
        print("  ddg: added to existing mcp.json (search + fetch, no key)")
    elif servers["ddg"].get("args") in OLD_DDG_ARGS:
        servers["ddg"]["args"] = list(DDG_ARGS)
        changed = True
        print("  ddg: bumped pinned version to %s" % DDG_ARGS[1])

    if "semble" not in servers:
        servers["semble"] = semble_server()
        changed = True
        print("  semble: added to existing mcp.json")
    else:
        if servers["semble"].get("exposure") == "hidden" and servers["semble"].get("toolExposure") == OLD_SEMBLE:
            servers["semble"]["exposure"] = "codemode"
            servers["semble"]["toolExposure"] = dict(SEMBLE_EXPOSURE)
            changed = True
            print("  semble: migrated to codemode only")
        if servers["semble"].get("args") in OLD_SEMBLE_ARGS:
            servers["semble"]["args"] = list(SEMBLE_ARGS)
            changed = True
            print("  semble: bumped pinned version to %s" % SEMBLE_ARGS[1])

    if changed:
        backup_once(path, ".pre-mcp-migration")
        save(path, m)


def cmd_refresh(path):
    m = load(path)
    servers = m.setdefault("mcpServers", {})
    bak = backup_once(path, ".pre-refresh")

    if "ddg" not in servers:
        servers["ddg"] = ddg_server()
        print("  ddg: added to existing mcp.json (search + fetch, no key)")
    elif servers["ddg"].get("args") in OLD_DDG_ARGS:
        servers["ddg"]["args"] = list(DDG_ARGS)

    s = servers.setdefault("serena", {})
    s.setdefault("command", SERENA_COMMAND)
    args = s.setdefault("args", list(SERENA_ARGS))
    if not names_project(args):
        args.append("--project-from-cwd")
    if serena_is_v2() and not has_agent_interface(args):
        args.extend(["--agent-interface", "tools"])
    s["exposure"] = "codemode"
    s["toolExposure"] = serena_exposure()
    if s.get("description", OLD_SERENA_DESC) == OLD_SERENA_DESC:
        s["description"] = SERENA_DESC

    sm = servers.setdefault("semble", {})
    sm.setdefault("command", SEMBLE_COMMAND)
    sm.setdefault("args", list(SEMBLE_ARGS))
    if sm.get("args") in OLD_SEMBLE_ARGS:
        sm["args"] = list(SEMBLE_ARGS)
    sm["exposure"] = "codemode"
    sm["toolExposure"] = dict(SEMBLE_EXPOSURE)
    sm.setdefault("description", SEMBLE_DESC)

    save(path, m)
    print("  refreshed serena + semble exposure; ddg ensured (backup: %s)" % bak)


def cmd_check(path):
    try:
        servers = load(path).get("mcpServers", {})
    except Exception as e:
        print("mcp.json unreadable (%s) - fix it or re-run ./setup.sh" % e)
        return

    s = servers.get("serena")
    if s is None:
        print("serena MCP server missing - ./setup.sh --refresh-mcp")
    else:
        te = s.get("toolExposure") or {}
        direct = sum(1 for v in te.values() if v == "direct")
        if s.get("exposure") == "hidden" and (te == OLD_GENERATED or te == OLD_16):
            print("serena MCP uses the old %d-direct hidden layout - ./setup.sh migrates it (or --refresh-mcp)" % direct)
        elif te.get("*") != "codemode" or direct:
            print("serena MCP exposure differs from the shipped config (%d direct, %s tail) - ./setup.sh --refresh-mcp"
                  % (direct, te.get("*") or "no wildcard"))
    if "ddg" not in servers:
        print("ddg MCP server missing - ./setup.sh")
    if "semble" not in servers:
        print("semble MCP server missing - ./setup.sh")


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("write", "migrate", "refresh", "check"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    cmd, path = sys.argv[1], sys.argv[2]
    try:
        globals()["cmd_" + cmd](path)
    except Exception as e:
        print("  mcp.py %s failed: %s" % (cmd, e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
