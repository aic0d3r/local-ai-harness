"""setup/versions.py: installed CLI versions vs config/tested-versions.json (doctor warns on drift, never fails)."""
import json, os, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import versions as v

# the file parses, names only tools the check knows, and every entry is a version
t = json.load(open(v.TESTED))
assert set(k for k in t if not k.startswith("_")) <= set(v.COMMANDS) | set(v.MCP), t
assert all(v.version_of(x) == x for k, x in t.items() if not k.startswith("_")), t

assert v.version_of("Serena 1.7.0") == "1.7.0" and v.version_of("uv 0.13.10 (e3e7c1eac 2026-11-24)") == "0.13.10" and v.version_of("") == ""
assert v.compare("uv", "0.13", "0.13.10") == ("ok", "uv 0.13.10")  # a minor-only pin matches any patch
assert v.compare("pi", "1.7.0", "1.7.0")[0] == "ok"
lvl, txt = v.compare("serena-agent", "1.7.0", "1.10.2")
assert lvl == "warn" and "tested on 1.7.0, you have 1.10.2 (newer)" in txt, txt  # numeric, not string, order
assert "(older)" in v.compare("pi", "1.7.0", "1.6.9")[1]
assert v.compare("uv", "0.13", "0.130.1")[0] == "warn"  # a prefix match needs the dot

# MCP servers: the uvx pin in the user's mcp.json is what runs; no server, no line
mcp = {"mcpServers": {"semble": {"args": ["--from", "semble[mcp]==0.7.0", "semble"]}, "ddg": {"args": ["--from", "duckduckgo-mcp-server[browser]==0.7.0", "x"]}}}
assert v.installed("semble", mcp) == "0.7.0" and v.installed("duckduckgo-mcp-server", mcp) == "0.7.0" and v.installed("semble", {}) == ""

# check(): warnings first, then one ok line; a missing tool is skipped (other doctor lines report it)
v.installed = lambda tool, m=None: {"pi": "1.11.0", "uv": "0.13.4"}.get(tool, "")
out = v.check()
assert out[0][0] == "warn" and "pi: tested on 1.10.0, you have 1.11.0" in out[0][1] and out[-1] == ("ok", "tested versions: uv 0.13.4"), out
assert len(out) == 2, out
bad = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False); bad.write("{not json"); bad.close()
assert v.check(bad.name) == out  # an unreadable mcp.json is not this check's problem

# upgrade hints: included on older tools, omitted on newer tools; pi_upgrade_hint respects distro vs npm vs user-space
assert "update: uv tool upgrade serena-agent" in v.compare("serena-agent", "2.1.0", "1.7.0")[1]
assert "update:" not in v.compare("serena-agent", "1.7.0", "2.1.0")[1]
assert "package manager" in v.pi_upgrade_hint("/usr/bin/pi")
assert "npm i -g" in v.pi_upgrade_hint("/home/u/.nvm/versions/node/v24/bin/pi")
assert "pi.dev/install.sh" in v.pi_upgrade_hint("/home/u/.local/bin/pi")

# stale(): returns only strictly older tools; cli_only omits MCP entries
v.installed = lambda tool, m=None: {"pi": "1.11.0", "serena-agent": "1.7.0", "uv": "0.13.4", "semble": "0.6.2"}.get(tool, "")
st_all = v.stale()
assert [t for t, *_ in st_all] == ["serena-agent", "semble"], st_all
assert st_all[0] == ("serena-agent", "1.7.0", "2.1.0", "uv tool upgrade serena-agent")
st_cli = v.stale(cli_only=True)
assert [t for t, *_ in st_cli] == ["serena-agent"], st_cli
print("ok")
