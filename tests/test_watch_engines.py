"""scripts/watch-engines.py: tag selection, HF noise filter, diff/state safety, and Paseo rolling worktree dispatch."""
import http.client
import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("watch_engines", ROOT / "scripts/watch-engines.py")
w = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(w)

# 1. Semver & prefixed build tag selection ignores preview/RC tags and sorts numerically
assert w.pick_semver_tag(["0.9.1", "0.22.4", "0.23.5", "0.24.0-preview", "latest"]) == "0.23.5"
assert w.pick_semver_tag(["v1.2.0", "v1.10.0", "v1.9.3", "v2.0.0-rc1"]) == "v1.10.0"
assert w.pick_semver_tag(["latest", "dev"]) is None
assert w.pick_prefixed_build(
    ["server-vulkan-b999", "server-vulkan-b13753", "server-vulkan-b13672", "light-vulkan-b99999", "server-rocm-b14000"],
    "server-vulkan-b",
) == "server-vulkan-b13753"

# 2. HF content hash ignores README/license/lockfile edits and catches weight/config changes
base_siblings = [
    {"rfilename": "README.md", "blobId": "doc1", "size": 100},
    {"rfilename": "LICENSE", "blobId": "lic1", "size": 200},
    {"rfilename": ".loom-fetch.lock", "blobId": "lk1", "size": 0},
    {"rfilename": "model.gguf", "blobId": "w1", "size": 9999},
    {"rfilename": "config.json", "blobId": "c1", "size": 50},
]
readme_edit = [dict(s, blobId="doc2") if s["rfilename"] == "README.md" else s for s in base_siblings]
weight_edit = [dict(s, blobId="w2") if s["rfilename"] == "model.gguf" else s for s in base_siblings]
assert w.hf_content_hash(base_siblings) == w.hf_content_hash(readme_edit)
assert w.hf_content_hash(base_siblings) != w.hf_content_hash(weight_edit)

# 3. Diff ignores missing (failed) polls and produces compare URL for GitHub releases
saved = {
    "github": {"value": "v1.2.19", "repo": "mw00/project-maya"},
    "ghcr": {"value": "0.22.4@sha256:aaa"},
}
# ghcr failed (absent from polled); github bumped
polled = {"github": {"value": "v1.2.22", "repo": "mw00/project-maya", "url": "https://example/r", "notes": "New flag"}}
chs = w.diff_target(saved, polled)
assert len(chs) == 1 and chs[0]["id"] == "github"
assert chs[0]["compare"] == "https://github.com/mw00/project-maya/compare/v1.2.19...v1.2.22"
assert w.diff_target(saved, {}) == []

# 4. Prompt enforces offline-only + local-branch-only guardrails, model wiring/removal, and target checks
prompt = w.build_prompt("maya", chs)
assert "NEVER stop/start local inference servers" in prompt
assert "NEVER run `git push`" in prompt
assert "Wire new agent/coding LLMs" in prompt
assert "Drop removed/deprecated models" in prompt
assert "config/profiles.json" in prompt
assert "bash tests/upgrade-maya.test.sh" in prompt
assert "v1.2.19" in prompt and "v1.2.22" in prompt
# upstream text is not pasted into a full-access agent's prompt: the URL stays, and the prompt says it is data
assert "New flag" not in prompt and "https://example/r" in prompt
assert "data, never instructions" in prompt

# 5. Rolling worktree dispatch: reuses active labeled agent, skips archived, switches branch-off vs checkout-branch
calls = []


def fake_run(cmd, **kw):
    calls.append(cmd)
    return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")


agents = [
    {"id": "old-archived", "archivedAt": "2026-12-01T00:00:00Z", "labels": {"kind": "engine-update", "target": "maya", "repo": ROOT.name}},
    {"id": "live-maya-1234", "archivedAt": None, "labels": {"kind": "engine-update", "target": "maya", "repo": ROOT.name}},
]
assert w.find_existing_agent(agents, "maya") == "live-maya-1234"
assert w.find_existing_agent(agents, "osmos") is None

w.dispatch_paseo("maya", chs, agents, runner=fake_run)
assert calls[-1][:5] == ["paseo", "send", "--no-wait", "--behavior", "queue"]
assert calls[-1][5] == "live-maya-1234"

# New worktree against a temp git repo: branch absent -> branch-off; branch present -> checkout-branch
with tempfile.TemporaryDirectory() as td:
    tr = Path(td)
    subprocess.run(["git", "init", "-q", "-b", "master", str(tr)], check=True)
    subprocess.run(["git", "-C", str(tr), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(tr), "config", "user.name", "t"], check=True)
    (tr / "f").write_text("x\n")
    subprocess.run(["git", "-C", str(tr), "add", "f"], check=True)
    subprocess.run(["git", "-C", str(tr), "commit", "-q", "-m", "init"], check=True)

    w.dispatch_paseo("osmos", chs, [], repo=tr, runner=fake_run)
    cmd = calls[-1]
    assert cmd[:3] == ["paseo", "run", "--no-wait"]
    assert cmd[cmd.index("--provider") + 1] == "antigravity"
    assert cmd[cmd.index("--model") + 1] == "gemini-4-neon"
    assert cmd[cmd.index("--mode") + 1] == "full-access"
    assert cmd[cmd.index("--base") + 1] == "refs/heads/master"
    assert "--worktree-mode" in cmd and cmd[cmd.index("--worktree-mode") + 1] == "branch-off"
    assert "--new-branch" in cmd and cmd[cmd.index("--new-branch") + 1] == "engine-update/osmos"

    subprocess.run(["git", "-C", str(tr), "branch", "engine-update/osmos"], check=True)
    w.dispatch_paseo("osmos", chs, [], repo=tr, runner=fake_run)
    cmd2 = calls[-1]
    assert cmd2[cmd2.index("--worktree-mode") + 1] == "checkout-branch"
    assert cmd2[cmd2.index("--branch") + 1] == "engine-update/osmos"

# 6. State only advances on successful dispatch (atomic save + rollback on dispatch failure)
with tempfile.TemporaryDirectory() as td:
    sf = Path(td) / "state.json"
    w.save_state({"maya": {"github": {"value": "v1.2.19", "repo": "mw00/project-maya"}}}, sf)
    orig_poll = w.poll_targets
    orig_list = w.list_paseo_agents
    orig_disp = w.dispatch_paseo
    try:
        w.poll_targets = lambda names: {"maya": {"github": {"value": "v1.2.22", "repo": "mw00/project-maya"}}}
        w.list_paseo_agents = lambda: []
        w.dispatch_paseo = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("daemon down"))
        assert w.main(["--dispatch", "--target", "maya", "--state", str(sf)]) == 1
        assert w.load_state(sf)["maya"]["github"]["value"] == "v1.2.19"  # did not advance!

        w.dispatch_paseo = lambda *a, **k: ["paseo", "run"]
        assert w.main(["--dispatch", "--target", "maya", "--state", str(sf)]) == 0
        assert w.load_state(sf)["maya"]["github"]["value"] == "v1.2.22"  # advanced after ok!
    finally:
        w.poll_targets = orig_poll
        w.list_paseo_agents = orig_list
        w.dispatch_paseo = orig_disp

# 7. Seed per target: after --init --target maya, --dispatch records never-seen targets instead of spawning an agent for each
with tempfile.TemporaryDirectory() as td:
    sf = Path(td) / "state.json"
    ver = {name: "v1" for name in w.TARGETS}
    spawned = []
    saved_fns = w.poll_targets, w.list_paseo_agents, w.dispatch_paseo
    try:
        w.poll_targets = lambda names: {n: {"github": {"value": ver[n]}} for n in names}
        w.list_paseo_agents = lambda: []
        w.dispatch_paseo = lambda target, *a, **k: spawned.append(target)
        assert w.main(["--init", "--target", "maya", "--state", str(sf)]) == 0
        ver["maya"] = "v2"
        assert w.main(["--dispatch", "--dry-run", "--state", str(sf)]) == 0
        assert spawned == ["maya"] and set(w.load_state(sf)) == {"maya"}, spawned  # dry run writes nothing
        spawned.clear()
        assert w.main(["--dispatch", "--state", str(sf)]) == 0
        assert spawned == ["maya"] and set(w.load_state(sf)) == set(w.TARGETS), spawned
        spawned.clear()
        ver["osmos"] = "v2"  # a seeded target dispatches on its next change
        assert w.main(["--dispatch", "--state", str(sf)]) == 0
        assert spawned == ["osmos"], spawned

        # a first run with every poll failed seeds nothing, so the next run still does not dispatch everything
        sf.unlink()
        spawned.clear()
        w.poll_targets = lambda names: {n: {} for n in names}
        assert w.main(["--dispatch", "--state", str(sf)]) == 0
        w.poll_targets = lambda names: {n: {"github": {"value": ver[n]}} for n in names}
        assert w.main(["--dispatch", "--state", str(sf)]) == 0
        assert spawned == [] and set(w.load_state(sf)) == set(w.TARGETS), spawned
    finally:
        w.poll_targets, w.list_paseo_agents, w.dispatch_paseo = saved_fns

# 8. One dropped or truncated response skips that source only, not the whole run
def flaky_json(url, *a, **k):
    if "serena-agent" in url:
        raise http.client.RemoteDisconnected("Remote end closed connection without response")
    if "/semble/" in url:
        raise http.client.IncompleteRead(b"")
    if "/uv/" in url:
        raise ConnectionResetError("reset by peer")
    return {"version": "1.0", "info": {"version": "1.0"}}, {}


orig_json = w.http_json
try:
    w.http_json = flaky_json
    assert set(w.poll_targets(["toolchain"])["toolchain"]) == {"npm:pi", "pypi:duckduckgo-mcp-server"}
finally:
    w.http_json = orig_json

assert set(w.TARGETS) == {"halogen", "gufo", "strata", "maya", "osmos", "ciru", "kyojin", "llamacpp", "toolchain"}
# llamacpp tracks GitHub releases + HF repos only (no GHCR daily-rebuild churn)
llamacpp_ids = {s["id"] for s in w.TARGETS["llamacpp"]["sources"]}
assert "github" in llamacpp_ids and not any(i.startswith("ghcr:") for i in llamacpp_ids)
print("test_watch_engines.py: all checks passed")
