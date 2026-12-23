"""python3 tests/test_mcp.py - setup/mcp.py rewrites the user's mcp.json: stale layouts migrate, customised ones stay."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import mcp

# Keep baseline migration tests independent of whatever Serena version is installed on the test host.
mcp.serena_is_v2 = lambda: False

d = tempfile.mkdtemp()
p = os.path.join(d, "mcp.json")


def put(servers):
    json.dump({"mcpServers": servers}, open(p, "w"))


def get():
    return json.load(open(p))["mcpServers"]


# exact stale layout -> migrated, original kept once as a backup
put({"serena": {"command": "x", "args": ["start-mcp-server"], "exposure": "hidden", "toolExposure": dict(mcp.OLD_GENERATED)}})
mcp.cmd_migrate(p)
s = get()["serena"]
assert s["exposure"] == "codemode" and s["toolExposure"] == mcp.serena_exposure() and "--project-from-cwd" in s["args"]
assert "ddg" in get() and "semble" in get()
assert os.path.exists(p + ".pre-mcp-migration")

# the previous shipped layout (9 serena tools direct, semble direct) migrates to codemode only
put({"serena": {"command": "x", "args": ["--project-from-cwd"], "exposure": "codemode", "toolExposure": dict(mcp.OLD_NINE)},
     "ddg": {}, "semble": {"exposure": "hidden", "toolExposure": dict(mcp.OLD_SEMBLE)}})
mcp.cmd_migrate(p)
assert "direct" not in get()["serena"]["toolExposure"].values()
assert get()["semble"] == {"exposure": "codemode", "toolExposure": {"*": "codemode"}}

# a customised layout is left alone
custom = {"find_symbol": "direct", "*": "hidden"}
put({"serena": {"command": "x", "args": ["--project-from-cwd"], "exposure": "hidden", "toolExposure": custom}, "ddg": {}, "semble": {}})
mcp.cmd_migrate(p)
assert get()["serena"]["toolExposure"] == custom and get()["serena"]["exposure"] == "hidden"

# the old shipped serena note ("activate_project first") is updated; a user's own note is not
put({"serena": {"args": ["--project-from-cwd"], "description": mcp.OLD_SERENA_DESC}, "ddg": {}, "semble": {}})
mcp.cmd_migrate(p)
assert get()["serena"]["description"] == mcp.SERENA_DESC
put({"serena": {"args": ["--project-from-cwd"], "description": "mine"}, "ddg": {}, "semble": {}})
mcp.cmd_migrate(p)
mcp.cmd_refresh(p)
assert get()["serena"]["description"] == "mine"
# a Serena entry that names its own project keeps it: Serena refuses --project-from-cwd beside --project
put({"serena": {"args": ["start-mcp-server", "--project", "/home/u/work"]}, "ddg": {}, "semble": {}})
mcp.cmd_migrate(p)
mcp.cmd_refresh(p)
assert get()["serena"]["args"] == ["start-mcp-server", "--project", "/home/u/work"], get()["serena"]

# new writes pin every uvx tool (semble and ddg), so a re-pushed release cannot change what runs
assert all("==" in a for a in mcp.SEMBLE_ARGS[1:2] + mcp.DDG_ARGS[1:2])

# fresh write uses Serena 2.x --agent-interface tools and the bumped semble pin
fresh = os.path.join(d, "fresh.json")
mcp.cmd_write(fresh)
fw = json.load(open(fresh))["mcpServers"]
assert fw["serena"]["args"] == ["start-mcp-server", "--project-from-cwd", "--agent-interface", "tools"]
assert fw["semble"]["args"] == ["--from", "semble[mcp]==0.9.2", "semble"]
assert fw["ddg"]["args"] == ["--from", "duckduckgo-mcp-server[browser]==0.8.0", "duckduckgo-mcp-server"]

# old shipped semble pin migrates to the current pin; a user-customised pin stays untouched
put({"serena": {"args": ["--project-from-cwd"]}, "ddg": {}, "semble": {"args": ["--from", "semble[mcp]==0.6.2", "semble"]}})
mcp.cmd_migrate(p)
assert get()["semble"]["args"] == mcp.SEMBLE_ARGS
put({"serena": {"args": ["--project-from-cwd"]}, "ddg": {}, "semble": {"args": ["--from", "semble[mcp]==0.8.0", "semble"]}})
mcp.cmd_migrate(p)
assert get()["semble"]["args"] == ["--from", "semble[mcp]==0.8.0", "semble"]

# old shipped ddg pin migrates to the current pin (migrate & refresh); a user-customised pin stays untouched
put({"serena": {"args": ["--project-from-cwd"]}, "ddg": {"args": ["--from", "duckduckgo-mcp-server[browser]==0.7.0", "duckduckgo-mcp-server"]}, "semble": {}})
mcp.cmd_migrate(p)
assert get()["ddg"]["args"] == mcp.DDG_ARGS
put({"serena": {"args": ["--project-from-cwd"]}, "ddg": {"args": ["--from", "duckduckgo-mcp-server[browser]==0.7.0", "duckduckgo-mcp-server"]}, "semble": {}})
mcp.cmd_refresh(p)
assert get()["ddg"]["args"] == mcp.DDG_ARGS
put({"serena": {"args": ["--project-from-cwd"]}, "ddg": {"args": ["--from", "duckduckgo-mcp-server[browser]==0.7.1", "duckduckgo-mcp-server"]}, "semble": {}})
mcp.cmd_migrate(p)
mcp.cmd_refresh(p)
assert get()["ddg"]["args"] == ["--from", "duckduckgo-mcp-server[browser]==0.7.1", "duckduckgo-mcp-server"]

# Serena 2.x migration: adds --agent-interface tools only when Serena >= 2.0 is installed, and never duplicates it
put({"serena": {"args": ["start-mcp-server", "--project-from-cwd"]}, "ddg": {}, "semble": {}})
mcp.serena_is_v2 = lambda: False
mcp.cmd_migrate(p)
assert "--agent-interface" not in get()["serena"]["args"]
mcp.serena_is_v2 = lambda: True
mcp.cmd_migrate(p)
assert get()["serena"]["args"] == ["start-mcp-server", "--project-from-cwd", "--agent-interface", "tools"]
mcp.cmd_migrate(p)
mcp.cmd_refresh(p)
assert get()["serena"]["args"].count("--agent-interface") == 1
print("ok")
