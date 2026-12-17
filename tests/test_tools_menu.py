"""python3 tests/test_tools_menu.py - the `── tools` group and the menu `next` hint."""
import os, sys, tempfile

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import common, tui  # noqa: E402

# no profile yet: run setup
assert common.next_hint() == "next  ./setup.sh   run setup"
# configured but down (or just saved): the doctor
common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": "gufo", "model": "m"})
assert common.next_hint() == "next  ./setup.sh --doctor   check why it is not ready"
assert common.next_hint({"strata": 8080}) == "next  ./setup.sh --doctor   check why it is not ready"
# up: start pi on a project; pi wiring off: start the engine only
assert common.next_hint({"gufo": 8080}) == "next  ./start.sh ~/your-project   start pi on a project"
open(os.path.join(AGENT, "harness-agent"), "w").write("none\n")
assert common.next_hint({"gufo": 8080}) == "next  ./start.sh   start the engine (pi wiring off)"
os.remove(os.path.join(AGENT, "harness-agent"))
# custom endpoint counts as configured and up while its profile has a url
common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": "custom", "model": "m", "provider": "custom", "url": "http://127.0.0.1:9"})
assert common.next_hint() == "next  ./start.sh ~/your-project   start pi on a project"

# tools rows are aligned and each maps back to its command; Ctrl-C in a tool returns to the menu
assert [k for k, _ in common.tool_rows()] == [k for k, _, _ in common.TOOLS] == ["monitor", "tune", "bench", "status", "doctor"]
assert all(len(r) <= 60 for _, r in common.tool_rows()) and len({r for _, r in common.tool_rows()}) == len(common.TOOLS)
run, real_run = [], common.subprocess.run
common.subprocess.run = lambda cmd, **kw: run.append((cmd, kw))
try:
    common.run_tool("tune")
    common.subprocess.run = lambda cmd, **kw: (_ for _ in ()).throw(KeyboardInterrupt)
    common.run_tool("doctor")
finally:
    common.subprocess.run = real_run
assert run == [(["./harness", "tune"], {"cwd": common.REPO})], run

# the config menu shows the tools group and the next hint as a note
import config_menu, hw, upkeep  # noqa: E402

common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": "gufo", "model": "m", "provider": "gufo"})
reals = {}
def stub(mod, **kw):
    for k, v in kw.items():
        reals[(mod, k)] = getattr(mod, k)
        setattr(mod, k, v)
stub(hw, running_engines=lambda: [{"engine": "gufo", "port": 8080, "models": ["m"]}], sidecar_up=lambda: False, measured=lambda e, m=None: (None, {}))
stub(upkeep, rollback_pins=lambda e: {}, prune_plans=lambda repos: ({}, 0), weight_plan=lambda engs, live=None: [], installed_version=lambda e: "v1")
seen = {}
real_choose = tui.choose
tui.choose = lambda q, opts, *a, **kw: seen.update(opts=opts, notes=kw.get("notes", ())) or "done"
try:
    config_menu._config_menu()
finally:
    tui.choose = real_choose
    for (mod, k), v in reals.items():
        setattr(mod, k, v)
assert "── tools" in seen["opts"] and any(o.startswith("monitor") and "./harness monitor" in o for o in seen["opts"]), seen["opts"]
assert any(n.startswith("next  ./start.sh ~/your-project") for n in seen["notes"]), seen["notes"]
# returning from a tool keeps the cached probes, so the menu redraws at once
calls = {"live": 0}
def live():
    calls["live"] += 1
    return [{"engine": "gufo", "port": 8080, "models": ["m"]}]
stub(hw, running_engines=live, sidecar_up=lambda: False, measured=lambda e, m=None: (None, {}))
stub(upkeep, rollback_pins=lambda e: {}, prune_plans=lambda repos: ({}, 0), weight_plan=lambda engs, live=None: [], installed_version=lambda e: "v1")
stub(common, run_tool=lambda k: None)
seq = iter(["monitor", "done"])
def choose_tool(q, opts, *a, **kw):
    pick = next(seq)
    return next(o for o in opts if o.startswith("monitor")) if pick == "monitor" else "done"
tui.choose = choose_tool
try:
    config_menu._config_menu()
finally:
    tui.choose = real_choose
    for (mod, k), v in reals.items():
        setattr(mod, k, v)
assert calls["live"] == 1, calls
print("ok: tools group and next hint")
