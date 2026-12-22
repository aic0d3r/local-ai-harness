"""python3 tests/test_tools_menu.py - the `── tools` group and the menu `next` hint."""
import os, sys, tempfile
os.environ.pop("NO_COLOR", None)  # the colour asserts below need it unset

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
assert [k for k, _ in common.tool_rows()] == [k for k, _, _ in common.TOOLS] == ["monitor", "tune", "bench", "status", "doctor", "prune"]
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
config_menu.versions.stale = lambda *a, **k: []  # the menus probe it in the background: never the CLIs installed on this box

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

# setup's tools section includes config (hidden inside ./harness config itself), and edits made via config survive Esc in setup
assert [k for k, _ in common.tool_rows(include_config=True)] == ["config", "monitor", "tune", "bench", "status", "doctor", "prune"]
assert all(len(r) <= 60 for _, r in common.tool_rows(include_config=True))
assert not any(o.startswith("config") for o in seen["opts"]), seen["opts"]
import harness  # noqa: E402
open(os.path.join(AGENT, "harness-sidecar"), "w").write("0\n")
harness.UNDO = harness.snapshot_answers()
run_cfg = []
real_run = common.subprocess.run
def fake_cfg_run(cmd, **kw):
    run_cfg.append(cmd)
    open(os.path.join(AGENT, "harness-sidecar"), "w").write("1\n")
common.subprocess.run = fake_cfg_run
try:
    common.run_tool("config")
finally:
    common.subprocess.run = real_run
assert run_cfg == [["./harness", "config"]], run_cfg
harness.restore_answers(harness.UNDO)
assert open(os.path.join(AGENT, "harness-sidecar")).read().strip() == "1"
harness.UNDO = None

# ./harness config opens immediately from disk cache while slow upkeep probes refresh in the background
import threading, time  # noqa: E402
cache_file = os.path.join(AGENT, "harness-config-cache.json")
common.jput(cache_file, {"reclaim": 42 * 10**9, "stale_tools": [["serena-agent", "1.7.0", "2.1.0", "uv tool upgrade serena-agent"]]})
common.jput(common.ENGINE_UPDATE, {"engine": "gufo", "line": "gufo v1 → v2"})
open(common.UPDATE_PREF, "w").write("1\n")
done_ev = threading.Event()
def slow_wp(engs, live=None):
    time.sleep(0.15)
    done_ev.set()
    return [("gufo", "old", "/tmp/x", 12 * 10**9, ("gufo",))]
def slow_stale(*a, **k):
    time.sleep(0.15)
    return []
def slow_upd(e):
    time.sleep(0.15)
    return ""
reals.clear()
stub(hw, running_engines=lambda: [], sidecar_up=lambda: False, measured=lambda e, m=None: (None, {}))
stub(upkeep, rollback_pins=lambda e: {}, prune_plans=lambda repos: ({}, 0), weight_plan=slow_wp,
     installed_version=lambda e: "v1", upgrader=lambda e: "/x", engine_update=slow_upd)
stub(config_menu.versions, stale=slow_stale)
cached_opts = []
t0 = time.monotonic()
def capture_fast(q, opts, *a, **kw):
    cached_opts.extend(opts)
    return "done"
tui.choose = capture_fast
try:
    config_menu._config_menu()
    open_s = time.monotonic() - t0
finally:
    tui.choose = real_choose
    for (mod, k), v in reals.items():
        setattr(mod, k, v)
assert open_s < 0.12, f"config menu blocked on slow probes: {open_s:.3f}s"
assert any("42.0 GB" in o for o in cached_opts), cached_opts
assert any("serena-agent 1.7.0 → 2.1.0" in o for o in cached_opts), cached_opts
assert any("gufo v1 → v2" in o for o in cached_opts), cached_opts
assert done_ev.wait(1.0)
time.sleep(0.05)  # allow background thread to persist refreshed values
refreshed = common.jget(cache_file, {})
assert refreshed.get("reclaim") == 12 * 10**9 and refreshed.get("stale_tools") == [], refreshed

# _read_qwen4_mtp reads .hf-verified.json directly without spawning bash/python3
q4_root = tempfile.mkdtemp()
q4_dir = os.path.join(q4_root, "UD-Q4_K_XL")
os.makedirs(q4_dir)
q4_shard = os.path.join(q4_dir, "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf")
open(q4_shard, "w").close()
common.jput(os.path.join(q4_root, ".hf-verified.json"), {
    "UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf": {
        "sha256": "df7f699db92f4950ec820c89925eb40d912ea6a4c3f0388610b37ffe8a9421e6"
    }
})
prev_gguf = os.environ.get("QWEN36_GGUF")
os.environ["QWEN36_GGUF"] = q4_shard
try:
    assert hw._read_qwen4_mtp() == "1207"
finally:
    if prev_gguf is None: os.environ.pop("QWEN36_GGUF", None)
    else: os.environ["QWEN36_GGUF"] = prev_gguf

# harness_update_offer checks local tags only (no blocking git fetch) and spawns background fetch when FETCH_HEAD is stale
fetched, popened = [], []
real_git, real_popen, real_stdin = upkeep.git, upkeep.subprocess.Popen, upkeep.sys.stdin
upkeep.git = lambda *a, **kw: (fetched.append(a), (0, ""))[1]
upkeep.subprocess.Popen = lambda cmd, **kw: popened.append(cmd)
upkeep.sys.stdin = type("T", (), {"isatty": lambda self: True})()
try:
    upkeep.harness_update_offer()
finally:
    upkeep.git, upkeep.subprocess.Popen, upkeep.sys.stdin = real_git, real_popen, real_stdin
assert not any(a and a[0] == "fetch" for a in fetched), fetched

# config_menu semantic colors on TTY + submenu current badge + speed_tail TTY styling
import benchmarks, fcntl, json, pty, select, struct, termios  # noqa: E402
real_isatty = sys.stdout.isatty
try:
    sys.stdout.isatty = lambda: True
    assert "\033[32mon\033[0m" == config_menu._paint_val("sidecar", "on", 0, False)
    assert "\033[2moff\033[0m" == config_menu._paint_val("sidecar", "off", 0, False)
    assert "\033[36mgufo v1\033[0m" == config_menu._paint_val("engine", "gufo v1", 0, True)
    assert "\033[33m25.0 GB\033[0m" == config_menu._paint_val("prune", "25.0 GB", 25e9, False)
finally:
    sys.stdout.isatty = real_isatty

_st_dir = tempfile.mkdtemp()
with open(os.path.join(_st_dir, "harness-speed.jsonl"), "w") as _f:
    _f.write(json.dumps({"t": "2026-12-19T02:10:11.000Z", "provider": "osmos", "prompt": 9000, "ttft": 2.1, "pf_tps": 4285, "tps": 74.8}) + "\n")
_pid, _fd = pty.fork()
if _pid == 0:
    os.environ["COLORTERM"] = "truecolor"
    os.environ["PI_CODING_AGENT_DIR"] = _st_dir
    os.execvp(sys.executable, [sys.executable, "-c",
        f"import sys; sys.path.insert(0, {os.path.join(os.path.dirname(__file__), '..', 'setup')!r}); "
        "import benchmarks; benchmarks.speed_tail(once=True, provider='osmos')"])
fcntl.ioctl(_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
_buf, _end = b"", time.time() + 2.0
while time.time() < _end:
    if select.select([_fd], [], [], 0.05)[0]:
        try:
            _c = os.read(_fd, 8192)
            if not _c: break
            _buf += _c
        except OSError:
            break
os.waitpid(_pid, 0)
os.close(_fd)
_st_out = _buf.decode("utf-8", "replace")
assert "── recent replies" in _st_out and "38;2;255;122;26" in _st_out and "36m" in _st_out, _st_out

print("ok: tools group, setup config entry, instant config cache, TUI styling, and setup speedups")

# [running-row] ./harness config: a stop that fails says so (it reported "stopped")
import contextlib, io  # noqa: E402


def menu(row, engine, **stubs):
    """One pick of `row` in ./harness config, every question answered -> the output."""
    common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": engine, "model": "m", "provider": engine})
    todo, out = [row], io.StringIO()
    def choose(q, opts, *a, **kw):
        if q != "Change which setting?":
            return next(o for o in opts if o.startswith("interactive "))
        if not todo:
            return "done"
        want = todo.pop()
        return next(o for o in opts if o.startswith(want))
    reals.clear()
    stub(hw, running_engines=lambda: [{"engine": engine, "port": 8080, "models": ["m"]}], sidecar_up=lambda: False,
         measured=lambda e, m=None: (None, {}), stop_sidecar=lambda: None, mem_after_stop=lambda: "")
    stub(upkeep, rollback_pins=lambda e: {}, prune_plans=lambda repos: ({}, 0), weight_plan=lambda engs, live=None: [],
         installed_version=lambda e: "v1", engine_update=lambda e: "")
    stub(config_menu.versions, stale=lambda *a, **k: [])
    stub(tui, choose=choose, ask_yn=lambda *a, **k: True)
    stub(harness, **stubs)
    try:
        with contextlib.redirect_stdout(out):
            config_menu._config_menu()
    finally:
        for (mod, k), v in reals.items():
            setattr(mod, k, v)
    return out.getvalue()


out = menu("running ", "gufo", stop_engine=lambda e, r: False)
assert "could not stop gufo" in out and "stopped ·" not in out, out

# [preset] a failed CIRU preset restart puts back the preset only: what was set during the restart stays
open(common.MODEL_FILE, "w").write("qwen4-q4\n")
if os.path.exists(common.EXTRAS):
    os.remove(common.EXTRAS)
def slow_plan(e, running, **kw):
    common.jput(common.EXTRAS, {**common.jget(common.EXTRAS, {}), "sandbox": "off"})  # set in another terminal meanwhile
out = menu("preset ", "ciru", plan_start=slow_plan)
assert "restart failed" in out and common.jget(common.EXTRAS) == {"sandbox": "off"}, (common.jget(common.EXTRAS), out)
print("ok: config menu reports a failed stop; a failed preset restart keeps other answers")
