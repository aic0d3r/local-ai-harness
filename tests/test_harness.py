"""python3 tests/test_harness.py - wizard core against a mock OpenAI server (no real engine needed)."""
import json, os, pty, re, shutil, subprocess, sys, tempfile, threading, time, types, http.server, urllib.request
os.environ.pop("NO_COLOR", None)  # the colour asserts below need it unset

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
os.environ["CIRU_MODELS"] = os.path.join(AGENT, "ciru-models")  # isolate from host's ~/models CIRU weights
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import harness as h

PRISTINE = {n: getattr(h, n) for n in ("served_models", "server_ctx")}  # the tests below stub these; the last block needs the real ones


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _j(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/v1/models": self._j({"data": [{"id": "Qwen3-8B", **({"owned_by": "gufo", "context_length": 65536, "architecture": {"input_modalities": ["text", "image"]}} if GUFO else {} if STRATA else {"owned_by": "llamacpp"})}]})
        elif self.path == "/props" and GUFO: self.send_response(400); self.end_headers()
        elif self.path == "/props": self._j({"default_generation_settings": {"n_ctx": 32768}})
        else: self._j({"ok": 1})
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200); self.end_headers()
        for c in ('{"choices":[{"delta":{"content":"x"}}]}', '{"choices":[],"usage":{"prompt_tokens":900}}', "[DONE]"):
            self.wfile.write(f"data: {c}\n\n".encode())


STRATA = GUFO = False
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()
h.PROFILES["engines"]["llamacpp"]["port"] = h.PROFILES["engines"]["llama-server"]["port"] = srv.server_port

assert h.model_profile("Qwen3-8B")["reasoning"] and h.model_profile("unknown-x")["maxTokens"] == 8192
assert h.server_ctx(srv.server_port) == 32768
# owned_by=llamacpp: strix-llama.cpp when our llamacpp-<port> container serves it, else a llama-server of your own
real_strix, h.strix_container = h.strix_container, lambda port: False
mine = [e["engine"] for e in h.detect()["engines"] if e["port"] == srv.server_port]
assert mine == ["llama-server"], mine
h.strix_container = lambda port: True
d = h.detect()
assert [e["engine"] for e in d["engines"] if e["port"] == srv.server_port] == ["llamacpp"], d["engines"]
h.strix_container = real_strix
t = h.tune("llamacpp", "Qwen3-8B")
assert t["prefill_tps"] > 0 and t["decode_tps"] > 0 and t["protocol"] == h.BENCH_ID and t["samples"] == 5, t
assert h.engine_title("osmos", "osmos-osmos-evo") == "osmos · DeepSeek-V4.1-Flash-1214 (osmos-evo-1214-s)" and h.engine_title("llamacpp", "Qwen3-8B") == "strix-llama.cpp · Qwen3-8B" and h.engine_title("halogen", "flash-next") == "halogen · Qwen3.8-Flash-Next (halogen .hgn)"
# setup shows the installed version beside the engine: 'v'-prefixed, blank when it cannot be told (a down HTTP engine raises)
_have = h.engine_have
for got, want in (("0.34.0", "v0.34.0"), ("v0.11.3", "v0.11.3"), ("", ""), ("llama.cpp b5432", "b5432")):
    h.engine_have = lambda e, g=got: g
    assert h.installed_version("gufo") == want, (got, h.installed_version("gufo"))
assert h.versioned_title("osmos", "osmos-osmos-evo").startswith("osmos b5432 · ")
h.engine_have = lambda e: (_ for _ in ()).throw(OSError("down"))
assert h.installed_version("vllm") == "" and h.versioned_title("gufo", None) == "gufo · no model"
h.engine_have = _have
# "A | B" in profiles.json: the first source that tells (Strata: its Docker image's label, else its source checkout's tag)
_src = h._have
for img, d, want in (("0.2.13", "v0.2.9", "0.2.13"), ("", "v0.2.9", "v0.2.9"), ("", "", "")):
    h._have = lambda e, s, i=img, dd=d: {"image": i, "dir": dd}[s[0]]
    assert h.engine_have("strata") == want, (img, d)
h._have = _src
# strix-llama.cpp, releases only: offered when the running image's commit (revision label) does not contain the latest release
_eh, _http, _tool = h.engine_have, h.http, h.tool
h.engine_have = lambda e: "b13600"
h.tool = lambda *a, **k: types.SimpleNamespace(stdout="abc123\n")
seen = []
for status, want in (("behind", True), ("diverged", True), ("ahead", False), ("identical", False)):
    h.http = lambda url, *a, _s=status, **k: (seen.append(url), __import__("io").BytesIO(json.dumps({"tag_name": "v1.2.0", "status": _s}).encode()))[1]
    msg = h.engine_update("llamacpp")
    assert bool(msg) == want and (not want or "b13600 → v1.2.0" in msg), (status, msg)
assert seen[-1].endswith("/compare/v1.2.0...abc123"), seen
h.engine_have, h.http, h.tool = _eh, _http, _tool
assert h.upgrader("llamacpp").endswith("upgrade-llamacpp.sh")
assert h.engine_title("gufo", None) == "gufo · no model" and "/" not in h.engine_title("strata", "flash-next-iq3_s")
q = h.bench("llamacpp", "Qwen3-8B", runs=2, quick=True)  # tune is this quick subset: one prefill cell, decode repeats
assert set(q["median"]) == {"decode_code", "prefill_8192"} and q["quick"], q
# bench: fixed protocol, medians per cell, depths over half the window skipped (the mock reports n_ctx 32768)
b = h.bench("llamacpp", "Qwen3-8B", runs=2, depths=(2048, 65536))
assert b["protocol"] == "bench-v1" and set(b["median"]) == {"decode_code", "decode_prose", "prefill_2048", "decode_code_at_2048"}, b
assert b["median"]["prefill_2048"] > 0 and b["runs"] == 2
assert h.bench_text(100, "x") == h.bench_text(100, "x") != h.bench_text(100, "y")  # same text on every engine, new text per seed
prov, mid, ctx = h.apply("llamacpp", "Qwen3-8B", {"maxTokens": 8192})  # a stale cached maxTokens no longer sticks
m = json.load(open(f"{AGENT}/models.json"))["providers"]["llamacpp"]["models"][0]
assert (prov, mid, ctx) == ("llamacpp", "Qwen3-8B", 32768) and m["maxTokens"] == 4096 and "chatTemplateKwargs" in m["compat"]
assert json.load(open(f"{AGENT}/harness-profile.json"))["npu"] is False
assert "llamacpp-tiny" in json.load(open(f"{AGENT}/models.json"))["providers"]  # sidecar reachable by registry lookups
# a provider the user extended by hand keeps its other models and own key
_mj = json.load(open(f"{AGENT}/models.json"))
_mj["providers"]["llamacpp"]["models"].append({"id": "mine"})
_mj["providers"]["llamacpp"]["apiKey"] = "sk-mine"
json.dump(_mj, open(f"{AGENT}/models.json", "w"))
h.apply("llamacpp", "Qwen3-8B", {"maxTokens": 4096})
_p = json.load(open(f"{AGENT}/models.json"))["providers"]["llamacpp"]
assert [x["id"] for x in _p["models"]] == ["Qwen3-8B", "mine"] and _p["apiKey"] == "sk-mine", _p
# /tune's maxTokens and temperature and the user's inputLimits survive the next apply; a default apply() wrote itself still updates
def _tuned(maxt, temp, **more):
    mj = json.load(open(f"{AGENT}/models.json"))
    x = mj["providers"]["llamacpp"]["models"][0]
    x.update(maxTokens=maxt, samplingParams={**x["samplingParams"], "temperature": temp}, **more)
    h.jput(f"{AGENT}/models.json", mj)


def _entry():
    h.apply("llamacpp", "Qwen3-8B", {})
    return json.load(open(f"{AGENT}/models.json"))["providers"]["llamacpp"]["models"][0]


_def = _entry()
_tuned(2000, 0.2, inputLimits={"images": {"resize": {"maxWidth": 900}}})
for _ in range(2):  # twice: the record keeps the harness default, not the carried value
    x = _entry()
    assert (x["maxTokens"], x["samplingParams"]["temperature"], x["inputLimits"]["images"]["resize"]["maxWidth"]) == (2000, 0.2, 900), x
_tuned(1500, 0.5)
_pf = h.jget(f"{AGENT}/harness-profile.json")
_pf["wrote"]["llamacpp/Qwen3-8B"] = {"maxTokens": 1500, "temperature": 0.5}  # as an older profile default would have been recorded
h.jput(f"{AGENT}/harness-profile.json", _pf)
x = _entry()
assert (x["maxTokens"], x["samplingParams"]["temperature"]) == (_def["maxTokens"], _def["samplingParams"].get("temperature")), x
# vision off (./harness config): only where a launcher can leave it out, and pi's entry drops image there
_saved_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
_si, h._hw.server_input = h._hw.server_input, lambda port: ["text", "image"]
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
assert h.common.vision_on() and h.common.vision_switch("llamacpp") and h.common.vision_switch("halogen") and not h.common.vision_switch("gufo")
assert h._hw.build_entry("llamacpp", "q4", 32768, {})["models"][0]["input"] == ["text", "image"]
open(h.common.VISION, "w").write("0\n")
assert h._hw.build_entry("llamacpp", "q4", 32768, {})["models"][0]["input"] == ["text"]
assert h._hw.build_entry("gufo", "q4", 32768, {})["models"][0]["input"] == ["text", "image"]  # gufo has no off switch
open(h.MODEL_FILE, "w").write("flash-next\n")
assert h.common.vision_switch("halogen") and not h.common.vision_switch("llamacpp")
open(h.MODEL_FILE, "w").write("qwen4-ht5\n")
assert h.common.vision_switch("halogen") and not h.common.vision_switch("llamacpp")
os.remove(h.common.VISION); h._hw.server_input = _si
open(h.MODEL_FILE, "w").write(_saved_model) if _saved_model is not None else os.remove(h.MODEL_FILE)
# halogen: setup.sh's provider stays; Flint's preview adds its entry first (no NPU tools on it), Flash-Next moves back to first
_mj = json.load(open(f"{AGENT}/models.json"))
_mj["providers"]["halogen"] = h.entries.halogen_provider(h.PROFILES)
json.dump(_mj, open(f"{AGENT}/models.json", "w"))
_saved_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("flint-q4\n")
h.apply("halogen", "halogen-flint", {})
_p = json.load(open(f"{AGENT}/models.json"))["providers"]["halogen"]
assert [x["id"] for x in _p["models"]] == ["halogen-flint", h.entries.HALOGEN_MODEL] and _p["models"][0]["samplingParams"]["top_k"] == 20, _p
assert json.load(open(f"{AGENT}/harness-profile.json"))["npu"] is False
open(h.MODEL_FILE, "w").write("flash-next\n")
h.apply("halogen", h.entries.HALOGEN_MODEL, {})
_p = json.load(open(f"{AGENT}/models.json"))["providers"]["halogen"]
assert [x["id"] for x in _p["models"]] == [h.entries.HALOGEN_MODEL, "halogen-flint"] and json.load(open(f"{AGENT}/harness-profile.json"))["npu"] is True
os.remove(h.MODEL_FILE) if _saved_model is None else open(h.MODEL_FILE, "w").write(_saved_model)
# a provider key makes models.json owner-only, as ./harness endpoint does: Strata's key on a 0644 file used to stay readable by every local user
kroot = tempfile.mkdtemp(); old_sd = os.environ.get("STRATA_DATA")
os.environ["STRATA_DATA"] = kroot
open(os.path.join(kroot, "harness-key"), "w").write("k" * 32 + "\n")
os.chmod(f"{AGENT}/models.json", 0o644)
_ec, _si = h.engine_ctx, h.server_input
h.engine_ctx, h.server_input = lambda e: 131072, lambda port: ["text"]
try:
    h.apply("strata", "qwen3.6-35b-a3b-ud-q4_k_xl", {})
    assert json.load(open(f"{AGENT}/models.json"))["providers"]["strata"]["apiKey"] == "k" * 32 and os.stat(f"{AGENT}/models.json").st_mode & 0o077 == 0
finally:
    h.engine_ctx, h.server_input = _ec, _si
    if old_sd is None: os.environ.pop("STRATA_DATA")
    else: os.environ["STRATA_DATA"] = old_sd
h.apply("llamacpp", "Qwen3-8B", {"maxTokens": 4096})  # the tests below expect llamacpp as the saved engine
# Strata shares :8080 and also serves /props (seen on Strata 0.1.44) but no owned_by=llamacpp
STRATA = True
h.PROFILES["engines"]["strata"]["port"] = srv.server_port
up = [e["engine"] for e in h.detect()["engines"] if e["port"] == srv.server_port]  # real engines on this box may also be up
assert up == ["strata"], up
# gufo shares :8080: selectable by name once gufo itself answers there
h.PROFILES["engines"]["gufo"]["port"] = srv.server_port
STRATA, GUFO = False, True
assert h.pick_target(h.detect(), True, "gufo")[0] == "gufo"
STRATA, GUFO = True, False
# `use gufo` while gufo is down plans the start (stop the holder, download, start) instead of printing "stop halogen first"
gport = h.PROFILES["engines"]["gufo"]["port"]
h.PROFILES["engines"]["gufo"]["port"] = 1  # nothing answers there
real_plan = h.plan_start
h.plan_start = lambda e, r, ask_start=True, **kw: {"stop": "halogen", "download": False, "weights": None, "for": e}
assert h.pick_engine({"engines": []}, True, "gufo") == ("gufo", {"stop": "halogen", "download": False, "weights": None, "for": "gufo"})
h.plan_start = lambda e, r, ask_start=True, **kw: None  # the user declined
try:
    h.pick_engine({"engines": []}, True, "gufo")
    raise AssertionError("declined start must exit")
except SystemExit as e:
    assert "gufo not started" in str(e)
assert h.pick_engine({"engines": []}, True, "gufo", esc=h.BACK) == (h.BACK, None)  # ./harness config: back, not exit
h.plan_start = real_plan
assert h.pick_engine({"engines": []}, True, "vllm") == ("vllm", None)  # no launcher: bring_up prints how to start it
h.PROFILES["engines"]["gufo"]["port"] = gport
# a Strata that detect names on :8080 is not gufo: `use gufo` plans the switch (stop Strata, start gufo); it used to wire pi to
# Strata's model under gufo's name, and the next ./start.sh opened pi on a model gufo does not serve
h.plan_start = lambda e, r, ask_start=True, **kw: {"stop": sorted(r), "download": False, "weights": None, "for": e}
eng, plan = h.pick_engine(h.detect(), True, "gufo")
assert eng == "gufo" and "strata" in plan["stop"] and "gufo" not in plan["stop"], (eng, plan)
h.plan_start = real_plan
# start_engine waits for the engine it launched, not for whatever answers the port: a llama-server of your own on :8080
# used to pass for Strata ("up after 0s"), pi was wired to it, and the Strata container died on the busy port
LOGDIR, S_SCRIPT = h.LOGDIR, h.PROFILES["engines"]["strata"]["script"]
h.LOGDIR = tempfile.mkdtemp()  # the wait line reads the launcher's log: keep it out of the real cache
h.PROFILES["engines"]["strata"]["script"] = os.path.join(AGENT, "launcher.sh")  # stays alive, like an engine still loading
open(h.PROFILES["engines"]["strata"]["script"], "w").write("#!/bin/sh\nsleep 6\n")
STRATA = False  # the mock answers like a llama-server you run yourself: owned_by=llamacpp and no llamacpp-<port> container
plan = {"stop": [], "download": False, "weights": None}
assert h.start_engine("strata", {}, plan, wait_s=0.1) is False, "a llama-server on the port passed for the Strata we launched"
STRATA = True
assert h.start_engine("strata", {}, plan) is True
# a second start while an engine loads launches no second copy and leaves its log; a dead holder is a failure
import contextlib, fcntl, io
runs, klog = os.path.join(h.LOGDIR, "runs"), h.common.engine_log("strata")
open(h.PROFILES["engines"]["strata"]["script"], "w").write(f"#!/bin/sh\necho run >> {runs}\nexec sleep 30\n")
open(klog + ".lock", "w").close()  # no launcher recorded from the cases above
STRATA = False


def _start(wait_s=0.1):
    with contextlib.redirect_stdout(io.StringIO()):
        ok = h.start_engine("strata", {}, plan, wait_s=wait_s)
    time.sleep(0.2)  # the launcher writes its line
    return ok, open(runs).read().count("run")


def _kill():
    os.kill(int(open(klog + ".lock").read().split()[0]), 9)


assert _start() == (False, 1)  # gave up waiting (as after Ctrl-C): the launcher loads on
open(klog, "a").write("marker\n")
assert _start(2) == (False, 1) and "marker" in open(klog).read(), "a second copy was launched over a loading one"
_kill()
real_stop = h.stop_process, h.tool, h.engine_containers
h.stop_process, h.engine_containers = lambda e, p: True, lambda e: []
h.tool = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
open(klog + ".lock", "w").write("1 1")
with contextlib.redirect_stdout(io.StringIO()):
    assert h.stop_engine("strata", {})
h.stop_process, h.tool, h.engine_containers = real_stop
assert os.path.getsize(klog + ".lock") == 0, "a stopped engine still counts as loading"
assert _start() == (False, 2)
os.utime(klog, (0, 0))  # silent for longer than wait_s and not answering: hung, it does not block forever
hung = open(klog + ".lock").read().split()[0]
assert _start(1) == (False, 3)
os.kill(int(hung), 9)
_kill()
with open(klog + ".lock", "a") as other:  # another start holds the flock ...
    fcntl.flock(other, fcntl.LOCK_EX)
    os.truncate(klog + ".lock", 0)
    assert _start() == (False, 3)
    threading.Timer(0.5, lambda: fcntl.flock(other, fcntl.LOCK_UN)).start()  # ... and dies with no launcher left
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert h.start_engine("strata", {}, plan, wait_s=10) is False
    assert "failed to start" in out.getvalue() and open(runs).read().count("run") == 3, out.getvalue()
STRATA = True
h.LOGDIR, h.PROFILES["engines"]["strata"]["script"] = LOGDIR, S_SCRIPT
# no /proc/meminfo (macOS): the memory probes say n/a instead of failing ./harness status and ./harness config
import builtins
real_open = builtins.open
def no_meminfo(p, *a, **k):
    if str(p) == "/proc/meminfo":
        raise FileNotFoundError(2, "No such file or directory", str(p))
    return real_open(p, *a, **k)
builtins.open = no_meminfo
try:
    m = h.mem_pools()
finally:
    builtins.open = real_open
assert m["ram_total"] == 0 and not m["gpu"] and h.fmt_free(m) == "n/a" and h.fmt_free(h.mem_pools()) != "n/a", m
# a failed plan names only the engines that really went down: the failed step can be the stop itself
real_up, h._hw.running_engines = h._hw.running_engines, lambda: [{"engine": "maya"}]
assert h.stopped_note(["maya"]) == h.stopped_note(None) == "" and h.stopped_note(["maya", "gufo"]).startswith(" gufo was stopped")
h._hw.running_engines = real_up
# a real gufo (owned_by=gufo) is detected as gufo, not strata, and its context_length is read
GUFO = True
assert [e["engine"] for e in h.detect()["engines"] if e["port"] == srv.server_port] == ["gufo"]
assert h.server_ctx(srv.server_port) == 65536
assert h.server_input(srv.server_port) == ["text", "image"] and h.server_input(1) == ["text"]
# sync_ctx: a stale window and a launcher-owned reserve follow the served window; a /tune reserve that still fits stays
h.jput(f"{AGENT}/models.json", {"providers": {"gufo": {"models": [{"id": "Qwen3-8B", "contextWindow": 262144}]}}})
saved_profile = h.jget(f"{AGENT}/harness-profile.json")
h.jput(f"{AGENT}/harness-profile.json", {"engine": "gufo", "model": "Qwen3-8B"})
h.jput(f"{AGENT}/settings.json", {"compaction": {"reserveTokens": 60000}})
h.sync_ctx("gufo")
assert json.load(open(f"{AGENT}/models.json"))["providers"]["gufo"]["models"][0]["contextWindow"] == 65536
assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == 16384
h.jput(f"{AGENT}/settings.json", {"compaction": {"reserveTokens": 12345}})
h.sync_ctx("gufo")
assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == 12345
# the halogen launcher's sync runs this same rule (it imports hw.reserve_is_ours): run its block as the launcher does, on a
# 131072-day marker now served at 262144: the stale reserve moves (the inline copy used to keep it, and rewrite /tune values by a literal list)
h.jput(f"{AGENT}/models.json", {"providers": {"halogen": {"models": [{"id": "halogen-qwen3.8-flash-next", "contextWindow": 131072}]}}})
sh = open(os.path.join(h.REPO, "server", "start-halogen.sh")).read()
sync = sh[sh.index("import json, os, sys\nctx = int(sys.argv[1])"):]; sync = sync[:sync.index("\nPY\n")]
for reserve, marker, want in ((32768, 32768, 60000), (50000, 60000, 50000)):
    h.jput(f"{AGENT}/settings.json", {"compaction": {"enabled": True, "reserveTokens": reserve}})
    h.jput(f"{AGENT}/harness-profile.json", {"engine": "halogen", "reserveTokens": marker})
    r = subprocess.run([sys.executable, "-", "262144", os.path.join(h.REPO, "setup")], input=sync, text=True, capture_output=True)
    assert r.returncode == 0 and not r.stderr, (r.returncode, r.stderr)
    assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == want, (reserve, marker)
h.jput(f"{AGENT}/harness-profile.json", saved_profile)
# started gufo but detect names the port something else: keep the engine we started
d = {"engines": [{"engine": "strata", "port": srv.server_port, "models": ["m"]}]}
assert h.bring_up(d, "gufo", None, True) == ("gufo", "m")
GUFO = False
# halogen's NPU helper models are not offered as chat models
h.PROFILES["engines"]["vllm"]["hide"] = "^Qwen3"
assert h.served_models(srv.server_port, "vllm") == []
# serena: detect project languages and enable matching language servers (idempotent)
proj = tempfile.mkdtemp()
os.makedirs(f"{proj}/.serena")
open(f"{proj}/.serena/project.yml", "w").write('project_name: "x"\nlanguage_servers:\n- python\nencoding: "utf-8"\n')
for i in range(3):
    open(f"{proj}/a{i}.py", "w").write("x=1")
    open(f"{proj}/b{i}.ts", "w").write("let x=1")
open(f"{proj}/lone.go", "w").write("package x")  # one file: below the 3-file bar
assert h.serena_languages(proj) == ["typescript"] and h.serena_languages(proj) == []
assert "- typescript\nencoding" in open(f"{proj}/.serena/project.yml").read()
# extras answers: no terminal -> not asked, remembered answer used
assert h.ask_once("voice", "?", False) is False
# sidecar opt-out answer: not asked without a terminal; read back from the file setup.sh and the extensions share
assert h.sidecar_pref() == ""
h.ask_sidecar()
assert h.sidecar_pref() == ""
open(f"{AGENT}/harness-sidecar", "w").write("0\n")
assert h.sidecar_pref() == "0"
# on a terminal: asked once; a saved answer is not asked again unless --reconfigure
real_in, real_yn, asked = h.sys.stdin, h.ask_yn, []
h.sys.stdin, h.ask_yn = types.SimpleNamespace(isatty=lambda: True), (lambda q, d=False, notes=(): asked.append(d) or True)
h.ask_sidecar()
assert asked == [] and h.sidecar_pref() == "0"
h.ask_sidecar(True)
assert asked == [False] and h.sidecar_pref() == "1"  # the saved answer pre-filled
h.sys.stdin, h.ask_yn = real_in, real_yn
os.remove(f"{AGENT}/harness-sidecar")
# wizard summary on a narrow window: rows wrap at words within the width, continuations keep the label column, and choices only break after a ' ·'
items = ["model qwen3.8-flash-next", "weights stock", "sidecar on", "voice off", "update check on"]
row = h.summary_row("choices", [f"{it} ·" for it in items[:-1]] + [items[-1], "(change: ./harness config)"], 52).split("\n")
assert len(row) > 1 and all(len(l) <= 52 for l in row), row
assert all(l.startswith(" " * 11) and not l[11:].startswith("·") for l in row[1:]), row
assert re.sub(r"\033\[[0-9;]*m", "", " ".join(" ".join(row).split())) == "choices model qwen3.8-flash-next · weights stock · sidecar on · voice off · update check on (change: ./harness config)"
assert h.summary_row("speed", "1808 t/s prefill, 66.1 t/s decode (short code)") == "  speed    1808 t/s prefill, 66.1 t/s decode (short code)"
# colour: only on a terminal, off under NO_COLOR; the dimmed label does not change the wrap width
import io, re
class _Tty(io.StringIO):
    def isatty(self): return True
real_out = sys.stdout
sys.stdout = _Tty()
try:
    assert h.paint("1;32", "ok") == "\033[1;32mok\033[0m"
    os.environ["NO_COLOR"] = "1"
    assert h.paint("1;32", "ok") == "ok"
    del os.environ["NO_COLOR"]
    ct = os.environ.pop("COLORTERM", None)
    assert h.orange() == "38;5;208"  # 256-colour fallback
    os.environ["COLORTERM"] = "truecolor"
    assert h.orange() == "38;2;255;122;26" and h.BRAND == "#ff7a1a"  # same orange as docs/brand
    os.environ.pop("COLORTERM") if ct is None else os.environ.update(COLORTERM=ct)
    tty_row = h.summary_row("choices", [f"{it} ·" for it in items[:-1]] + [items[-1], "(change: ./harness config)"], 52)
    assert tty_row.startswith("  \033[2mchoices  \033[0mmodel"), tty_row
    plain = re.sub(r"\033\[[0-9;]*m", "", tty_row).split("\n")
    assert all(len(l) <= 52 for l in plain), plain
finally:
    sys.stdout = real_out
assert "\033[" not in h.summary_row("choices", items, 52)  # piped (this run) stays plain
# engine menu: running first, labels map back to engine names; engines without a launcher print how to start
run = {"strata": {"engine": "strata", "port": 1, "models": ["m"]}}
assert h.engine_menu(run) == "llamacpp"  # no tty: first entry, which is the saved current engine
run2 = dict(run)
assert h.heap_holder({"gufo": 1, "halogen": 1}) == ["gufo", "halogen"] and h.heap_holder(run) == ["strata"] and h.heap_holder({"vllm": 1}) == []
assert h.start_engine("vllm", run) is False  # no launcher: prints how to start it
# quiet install: full setup.sh output goes to setup.log, the exit code still decides success
fake = tempfile.mkdtemp()
open(f"{fake}/setup.sh", "w").write('echo "== 1. a =="; printf "  \\033[32m✓\\033[0m fine\\n"; echo "== 2. b =="; echo "  ! careful"; exit 3\n')
real_repo, h.REPO = h.REPO, fake
assert h.install_extensions("llamacpp", verbose=False) is False
h.REPO = real_repo
assert "! careful" in open(h.SETUP_LOG).read()
# engine update check: versions compare across the formats engines report; different schemes never compare
assert h._ver("Strata 0.1.44.1") < h._ver("v0.1.45") and h._ver("b6312-abc") == ("b", (6312,)) and h._ver("") is None
assert h.engine_update("lmstudio") == ""  # no update source: silent
# Strata in Docker: the latest is what the registry's moving tag holds, not the GitHub release (published first); notes link the release
_eh, _iv, _run, real_http_u = h.engine_have, h.image_version, h.subprocess.run, h.http
h.engine_have = lambda e: "0.2.22"
h.subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout="ghcr.io/niko1221/strata:latest-x\n") if "--print-image" in a[0] else _run(*a, **k)
for reg, want in (("0.2.22", ""), ("0.2.23", "strata v0.2.22 → v0.2.23 · notes: https://github.com/Niko1221/Strata/releases/tag/v0.2.23")):
    h.image_version = lambda ref, _r=reg: _r
    assert h.engine_update("strata") == want, (reg, h.engine_update("strata"))
    assert h.jget(h.ENGINE_UPDATE, {}) == {"engine": "strata", "line": want}  # what pi's footer shows
h.image_version = lambda ref: 1 / 0  # offline: no answer, the saved one stays
assert h.engine_update("strata") == "" and h.jget(h.ENGINE_UPDATE, {})["line"].startswith("strata v0.2.22")
h.engine_have, h.image_version, h.subprocess.run = _eh, _iv, _run
# a passing upgrade drops the saved line (it names what is now installed); a failed one keeps it
real_up = h.upgrader
for script, kept in (("exit 1", True), ("exit 0", False)):
    p = os.path.join(AGENT, "fake-upgrade.sh")
    open(p, "w").write(script + "\n")
    h.upgrader = lambda e, _p=p: _p
    assert h.run_upgrade("strata") is not kept and os.path.exists(h.ENGINE_UPDATE) is kept
h.upgrader = real_up
os.remove(p)
# halogen and gufo publish on ghcr only: their notes link comes from profiles.json
assert "notes: https://github.com/gufo-org/gufo/releases/tag/v0.37.0" in h.update_line("gufo", "0.36.0", "0.37.0", "")
# no upgrader: the line says how to update instead
h.engine_have, h.http = (lambda e: "v0.5.0"), (lambda url, *a, **k: __import__("io").BytesIO(b'{"tag_name": "v0.6.0"}'))
assert h.engine_update("vllm") == "vllm v0.5.0 → v0.6.0 · pip install -U vllm (or pull the new vllm image)", h.engine_update("vllm")
h.engine_have, h.http = _eh, real_http_u
# osmos: the running version is the libosmos checkout's tag (start-osmos.sh --print-dir), the latest the GitHub release; the upgrader is found
co = tempfile.mkdtemp()
for g in ("init -q", "-c user.name=t -c user.email=t@t commit -q --allow-empty -m x", "tag v0.7.1"):
    subprocess.run(["git", "-C", co, *g.split()], check=True)
real_http, real_od = h.http, os.environ.get("OSMOS_DIR")
os.environ["OSMOS_DIR"] = co
for latest, want in (("v0.7.5", True), ("v0.7.1", False), ("v0.7.0", False)):
    h.http = lambda url, *a, _l=latest, **k: __import__("io").BytesIO(json.dumps({"tag_name": _l}).encode())
    msg = h.engine_update("osmos")
    assert bool(msg) == want and (not want or msg == "osmos v0.7.1 → v0.7.5"), (latest, msg)
h.http = real_http
if real_od is None: os.environ.pop("OSMOS_DIR")
else: os.environ["OSMOS_DIR"] = real_od
assert h.upgrader("osmos") and h.upgrader("osmos").endswith("upgrade-osmos.sh")
# osmos serves its default DeepSeek-1214 pack when the saved preference is a non-osmos model
open(h.MODEL_FILE, "w").write("qwen38-27b\n")
assert "DeepSeek-V4.1-1214" in h.choices_line("osmos") and "qwen38-27b" not in h.choices_line("osmos")
assert "model qwen38-27b" in h.choices_line("gufo") and "model qwen38-27b" in h.choices_line()
# Strata serves its own ids (qwen3.6-35b-a3b-ud-q4_k_xl): the ready screen used to call that Qwen3.8-Flash-Next
assert h.catalog_id("qwen3.6-35b-a3b-ud-q4_k_xl") == "qwen36-q4" and "Qwen3.6-35B-A3B" in h.model_name(h.catalog_id("qwen3.6-35b-a3b-ud-q4_k_xl"))
# Qwen3.6-35B-A3B runs on llama.cpp (Docker, halo-box image) now, and the weights answer is moot for it
assert h.PROFILES["catalog"]["qwen36-q4"]["engines"][0] == "llamacpp" and h.PROFILES["engines"]["llamacpp"]["script"] == "server/start-qwen36.sh"
assert h.PROFILES["routes"]["qwen36"]["model"] == "qwen36-q4" and h.PROFILES["routes"]["qwen36"]["engines"][0]["engine"] == "llamacpp"
real_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else "qwen38-27b\n"
open(h.MODEL_FILE, "w").write("qwen36-q4\n")
assert "weights" not in h.choices_line("llamacpp"), h.choices_line("llamacpp")  # no abliterated build for this model
open(h.MODEL_FILE, "w").write("flash-next\n")
assert "weights" in h.choices_line("llamacpp"), h.choices_line("llamacpp")
open(h.MODEL_FILE, "w").write(real_model)
# the llama.cpp launcher is one docker run: it names the GGUF it serves and the image, and says what is missing
lc = os.path.join(h.REPO, "server", "start-qwen36.sh")
assert subprocess.run(["bash", lc, "--print-image"], capture_output=True, text=True).stdout.startswith("ghcr.io/halo-box/strix-llama.cpp@sha256:")
assert subprocess.run(["bash", lc, "--print-model"], capture_output=True, text=True,
                      env=dict(os.environ, QWEN36_GGUF="/tmp/x.gguf")).stdout.strip() == "/tmp/x.gguf"
none_env = dict(os.environ, QWEN36_GGUF="", QWEN36_DIR="/nonexistent", HOME="/nonexistent")
assert subprocess.run(["bash", lc, "--print-model"], capture_output=True, text=True, env=none_env).stdout.strip() == ""
assert "not on disk" in subprocess.run(["bash", lc], capture_output=True, text=True, env=none_env).stderr
# Flash-Next on llama.cpp: the stock GGUF gufo shares, abliterated = a LoRA beside it; says which file is missing
fn_dir = tempfile.mkdtemp()
fn_env = dict(os.environ, LLAMACPP_FAMILY="flash-next", ENGINE_DIR=fn_dir, LLAMACPP_WEIGHTS="abliterated")
assert subprocess.run(["bash", lc, "--print-lora"], capture_output=True, text=True, env=fn_env).stdout.strip() == f"{fn_dir}/HUIHUI-V2-Qwen3.8-Flash-Next-LoRA-F32.gguf"
assert subprocess.run(["bash", lc, "--print-model"], capture_output=True, text=True, env=fn_env).stdout.strip().endswith("UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-00001-of-00004.gguf")
assert "shard 1 of 4 missing" in subprocess.run(["bash", lc], capture_output=True, text=True, env=fn_env).stderr
os.makedirs(f"{fn_dir}/UD-Q4_K_XL")
for i in range(1, 5):
    open(f"{fn_dir}/UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-0000{i}-of-00004.gguf", "w").close()
assert "download-abliterated.sh llamacpp" in subprocess.run(["bash", lc], capture_output=True, text=True, env=fn_env).stderr
assert subprocess.run(["bash", lc, "--print-lora"], capture_output=True, text=True, env=dict(fn_env, LLAMACPP_FAMILY="qwen36-q4")).stdout == ""
# what reaches docker run (a fake docker on PATH echoes it): Flash-Next drafts with its MTP head once it is beside the shards
fake_bin = os.path.join(fn_dir, "bin"); os.makedirs(fake_bin)
open(f"{fake_bin}/docker", "w").write('#!/bin/sh\n[ "$1" = ps ] || echo "$@"\n'); os.chmod(f"{fake_bin}/docker", 0o755)
fd_env = dict(fn_env, LLAMACPP_WEIGHTS="stock", PATH=f"{fake_bin}:{os.environ['PATH']}")
args = subprocess.run(["bash", lc], capture_output=True, text=True, env=fd_env).stdout
assert "draft-mtp" not in args and "-c 262144" in args, args  # no MTP head on disk: no draft
# Ornith-1.5-35B-A3B: Qwen3.6's launcher with the publisher's Q4_K_M (it carries the MTP head) and its own served name
orn_dir = os.path.join(fn_dir, "LLMBench", "models", "ornith-1.5-35b-a3b")
orn_env = dict(os.environ, LLAMACPP_FAMILY="ornith-q4", QWEN36_GGUF="", HOME=fn_dir, PATH=fd_env["PATH"])
assert "hf download ornith-ai/Ornith-1.5-35B-A3B-GGUF Ornith-1.5-35B-Q4_K_M.gguf" in subprocess.run(["bash", lc], capture_output=True, text=True, env=orn_env).stderr
os.makedirs(orn_dir); open(f"{orn_dir}/Ornith-1.5-35B-Q4_K_M.gguf", "w").close()
args = subprocess.run(["bash", lc], capture_output=True, text=True, env=orn_env).stdout
assert "-m /models/Ornith-1.5-35B-Q4_K_M.gguf --alias ornith-q4" in args and "draft-mtp" in args, args
assert h.catalog_id("ornith-q4") == "ornith-q4" and h.catalog_id("ornith-1.5-35b-a3b-q4_k_m") == "ornith-q4"
assert h.entries.model_profile("ornith-q4", h.PROFILES)["reasoning"] and [e["engine"] for e in h.PROFILES["routes"]["ornith"]["engines"]] == ["llamacpp", "strata"]
# osmos serves osmos-<pack>: each pack is its own row, not the stock Inkling or Flash-Next one (their tune results stay apart)
assert [h.catalog_id(f"osmos-{p}") for p in ("inkling-2-mini", "inkling-2-mini-liberated", "inkling-2-mini-liberated-s", "minicpm5", "osmos35b", "qwen4-35b-a3b-fp8", "osmos-evo-inkling", "osmos-evo")] == \
    ["inkling2-mini", "inkling2-mini-liberated", "inkling2-mini-liberated-s", "minicpm5", "osmos35b", "qwen4-fp8", "inkling2-small", "flash-next"]
assert h.catalog_id("ciru-tess-4.5") == "tess-4.5"
# Strata's copy of Ornith sits in its run tag's folder (ornith-1.5-35b-a3b-<size>), and the launcher reuses it
orn_strata = os.path.join(fn_dir, ".cache", "local-ai-harness", "strata-data", "Strata-data", "models", "ornith-1.5-35b-a3b-Q4_K_M")
os.remove(f"{orn_dir}/Ornith-1.5-35B-Q4_K_M.gguf"); os.makedirs(orn_strata); open(f"{orn_strata}/Ornith-1.5-35B-Q4_K_M.gguf", "w").close()
assert subprocess.run(["bash", lc, "--print-model"], capture_output=True, text=True, env=dict(orn_env, XDG_CACHE_HOME=os.path.join(fn_dir, ".cache"))).stdout.strip() == f"{orn_strata}/Ornith-1.5-35B-Q4_K_M.gguf"
# Flint 40B A2.5B: the same launcher, ggml-org's Q4_K_M, its own name, and no MTP draft (it has no head)
fl_env = dict(orn_env, LLAMACPP_FAMILY="flint-q4")
err = subprocess.run(["bash", lc], capture_output=True, text=True, env=fl_env).stderr
assert "hf download ggml-org/Flint-GGUF Flint-Q4_K_M.gguf" in err and "Strata" not in err, err
fl_dir = os.path.join(fn_dir, "LLMBench", "models", "flint-40b-a2.5b")
os.makedirs(fl_dir); open(f"{fl_dir}/Flint-Q4_K_M.gguf", "w").close()
args = subprocess.run(["bash", lc], capture_output=True, text=True, env=fl_env).stdout
assert "-m /models/Flint-Q4_K_M.gguf --alias flint-q4" in args and "spec-type" not in args, args
assert h.entries.model_profile("flint-q4", h.PROFILES)["samplingParams"]["top_k"] == 20 and h.catalog()["ornith-q4"]["run"] == "run-ornith-1.5-35b-a3b-q4_k_m.sh"
open(f"{fn_dir}/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf", "w").close()
args = subprocess.run(["bash", lc], capture_output=True, text=True, env=fd_env).stdout
assert "-md /models/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf --spec-type draft-mtp --spec-draft-n-max 3 -lzm on-direct" in args, args
assert "draft-mtp" not in subprocess.run(["bash", lc], capture_output=True, text=True, env=dict(fd_env, FLASHNEXT_MTP="0")).stdout
assert "sha256:994fe520" in subprocess.run(["bash", lc], capture_output=True, text=True, env=dict(fd_env, LLAMACPP_BACKEND="rocm")).stdout
# Qwen4-35B-A3B on strix-llama.cpp: nested Unsloth UD-Q4_K_XL shards + MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf + mmproj-BF16.gguf
q4_env = dict(orn_env, LLAMACPP_FAMILY="qwen4-q4")
# Qwen3.6 has no pinned revision: its hint still prints (set -u stopped it at the unset HF_REV)
q36_err = subprocess.run(["bash", lc], capture_output=True, text=True, env=dict(orn_env, LLAMACPP_FAMILY="qwen36-q4")).stderr
assert "hf download unsloth/Qwen3.6-35B-A3B-GGUF" in q36_err and "unbound" not in q36_err, q36_err
q4_err = subprocess.run(["bash", lc], capture_output=True, text=True, env=q4_env).stderr
assert "hf download unsloth/Qwen4-35B-A3B-GGUF" in q4_err and "mmproj-BF16.gguf" in q4_err, q4_err
q4_dir = os.path.join(fn_dir, "LLMBench", "models", "qwen4-35b-a3b")
os.makedirs(f"{q4_dir}/UD-Q4_K_XL"); os.makedirs(f"{q4_dir}/MTP")
open(f"{q4_dir}/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "w").close()
assert "shard 2 of 2 missing" in subprocess.run(["bash", lc], capture_output=True, text=True, env=q4_env).stderr
open(f"{q4_dir}/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf", "w").close()
assert "MTP head missing" in subprocess.run(["bash", lc], capture_output=True, text=True, env=q4_env).stderr
open(f"{q4_dir}/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf", "w").close()
assert "vision projector missing" in subprocess.run(["bash", lc], capture_output=True, text=True, env=q4_env).stderr
open(f"{q4_dir}/mmproj-BF16.gguf", "w").close()
assert subprocess.run(["bash", lc, "--check"], capture_output=True, text=True, env=q4_env).returncode == 0
q4_args = subprocess.run(["bash", lc], capture_output=True, text=True, env=q4_env).stdout
assert f"-v {q4_dir}:/models:ro" in q4_args and "-m /models/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf --alias qwen4-q4 -c 262144" in q4_args, q4_args
assert "-md /models/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf --spec-type draft-mtp --spec-draft-n-max 3" in q4_args, q4_args
assert "-lm none -lzm on-direct -mm /models/mmproj-BF16.gguf --mmproj-offload" in q4_args, q4_args
# abliterated Qwen4: SC117's shards beside the stock ones on llama.cpp and gufo; --print-model and --check stay stock
q4a_env = dict(q4_env, LLAMACPP_WEIGHTS="abliterated")
q4a = f"{q4_dir}/UD-Q4_K_XL/Qwen4-35B-A3B-abliterated-UD-Q4_K_XL-00001-of-00002.gguf"
assert subprocess.run(["bash", lc, "--print-lora"], capture_output=True, text=True, env=q4a_env).stdout.strip() == q4a
assert "abliterated Qwen4 missing" in subprocess.run(["bash", lc], capture_output=True, text=True, env=q4a_env).stderr
assert subprocess.run(["bash", lc, "--check"], capture_output=True, text=True, env=q4a_env).returncode == 0
open(q4a, "w").close()
assert "shard 2 of 2 missing" in subprocess.run(["bash", lc], capture_output=True, text=True, env=q4a_env).stderr
open(q4a.replace("-00001-of-", "-00002-of-"), "w").close()
q4a_args = subprocess.run(["bash", lc], capture_output=True, text=True, env=q4a_env).stdout
assert "-m /models/UD-Q4_K_XL/Qwen4-35B-A3B-abliterated-UD-Q4_K_XL-00001-of-00002.gguf --alias qwen4-q4" in q4a_args and "-mm /models/mmproj-BF16.gguf" in q4a_args, q4a_args
assert subprocess.run(["bash", lc, "--print-model"], capture_output=True, text=True, env=q4a_env).stdout.strip().endswith("/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf")
q4g = os.path.join(h.REPO, "server", "start-gufo-flashnext.sh")
assert subprocess.run(["bash", q4g, "--print-model"], capture_output=True, text=True, env=dict(q4_env, GUFO_FAMILY="qwen4-q4", GUFO_WEIGHTS="abliterated")).stdout.strip() == q4a
assert h.has_abl("gufo", "qwen4-q4") and h.has_abl("llamacpp", "qwen4-q4") and h.has_abl("halogen", "qwen4-q4")
assert not h.has_abl("strata", "qwen4-q4") and not h.has_abl("osmos", "qwen4-q4") and not h.has_abl("ciru", "qwen4-q4")
# only gufo has an abliterated 27B (huihui-ai's): halogen's ht4 pack and strix-llama.cpp's GGUF are stock only
assert h.has_abl("gufo", "qwen38-27b") and not h.has_abl("halogen", "qwen38-27b") and not h.has_abl("llamacpp", "qwen38-27b")
assert h.catalog_id("qwen4-q4") == "qwen4-q4" and h.catalog_id("halogen-qwen4-35b-a3b") == "qwen4-q4" and [e["engine"] for e in h.PROFILES["routes"]["qwen4"]["engines"]] == ["halogen", "ciru", "gufo", "osmos", "strata", "llamacpp", "maya"]
assert h.catalog_id("Qwen4-35B-A3B-Ciru-MASTERCLASS") == "qwen4-q4" and h.catalog_id("Qwen4-35B-A3B-CiruHaloUltra") == "qwen4-ultra"
assert h.engine_title("ciru", "Qwen4-35B-A3B-CiruHaloUltra") == "CIRU · Qwen4-35B-A3B, CiruHaloUltra Q8_0"
assert h.entries.model_profile("Qwen4-35B-A3B-Ciru-MASTERCLASS", h.PROFILES)["compat"] == {"thinkingFormat": "openai"}
assert h.entries.model_profile("Qwen4-35B-A3B-CiruHaloUltra", h.PROFILES)["reasoning"] is True
assert h.engine_title("halogen", "halogen-qwen4-35b-a3b") == "halogen · Qwen4-35B-A3B, UD-Q4_K_XL"
assert h.engine_title("halogen", "halogen-flint") == "halogen · Flint 40B A2.5B, Q4_K_M"
q4_cat = h.catalog()["qwen4-q4"]
assert q4_cat["strata"] == ["qwen4-35b-a3b", "UD-Q4_K_XL"] and q4_cat["run"] == "run-qwen4-35b-a3b-ud-q4_k_xl.sh", q4_cat
q4_hal = os.path.join(h.REPO, "server", "start-halogen.sh")
assert 'HALOGEN_DRAFTER' in open(q4_hal).read() and 'HALOGEN_DF2_FILE' in open(q4_hal).read() and 'qwen4-35b-a3b-dflash2-ht5-mixed.hgn' in open(q4_hal).read()
assert ":0.24.2@" in subprocess.run(["bash", q4_hal, "--print-image"], capture_output=True, text=True, env=dict(os.environ, HALOGEN_FAMILY="qwen4-q4")).stdout
assert ":0.24.2@" in subprocess.run(["bash", q4_hal, "--print-image"], capture_output=True, text=True, env=dict(os.environ, HALOGEN_FAMILY="qwen4-ht5")).stdout
assert subprocess.run(["bash", q4_hal, "--print-ckpt"], capture_output=True, text=True, env=dict(os.environ, HALOGEN_FAMILY="qwen4-q4", HALOGEN_WEIGHTS="stock")).stdout.strip().endswith("/qwen4-35b-a3b-ht4.hgn")
assert subprocess.run(["bash", q4_hal, "--print-ckpt"], capture_output=True, text=True, env=dict(os.environ, HALOGEN_FAMILY="qwen4-q4", HALOGEN_WEIGHTS="abliterated")).stdout.strip().endswith("/qwen4-35b-a3b-ht4-abliterated.hgn")
assert subprocess.run(["bash", q4_hal, "--print-ckpt"], capture_output=True, text=True, env=dict(os.environ, HALOGEN_FAMILY="qwen4-ht5")).stdout.strip().endswith("/qwen4-35b-a3b-ht5.hgn")
assert h.catalog_id("halogen-qwen4-35b-a3b-ht5") == "qwen4-ht5" and h.engine_title("halogen", "halogen-qwen4-35b-a3b-ht5") == "halogen · Qwen4-35B-A3B, ht5"
assert ":0.25.0" in subprocess.run(["bash", q4_hal, "--print-image"], capture_output=True, text=True, env=dict(os.environ, HALOGEN_FAMILY="qwen4-q4", HALOGEN_IMAGE_TAG="0.25.0", HALOGEN_IMAGE_DIGEST="")).stdout
_q4m = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
assert h.engine_have("halogen") == "0.24.2"
_real_h_http, _real_h_open = h.http, urllib.request.urlopen
h.http = lambda url, *a, **k: __import__("io").BytesIO(b'{"token": "t"}')
urllib.request.urlopen = lambda req, *a, **k: __import__("io").BytesIO(b'{"tags": ["0.24.2", "0.25.0"]}')
assert h.engine_update("halogen").startswith("halogen v0.24.2 → v0.25.0"), h.engine_update("halogen")
open(h.MODEL_FILE, "w").write("qwen4-ht5\n")
assert h.engine_have("halogen") == "0.24.2" and h.engine_update("halogen").startswith("halogen v0.24.2 → v0.25.0")
h.http, urllib.request.urlopen = _real_h_http, _real_h_open
open(h.MODEL_FILE, "w").write("flint-q4\n")
assert h.engine_update("halogen") == ""  # Flint runs its own preview image
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
assert h.serves_other("halogen", {"halogen": {"models": ["halogen-qwen3.8-flash-next"]}}) and not h.serves_other("halogen", {"halogen": {"models": ["halogen-qwen4-35b-a3b"]}})
# CIRU: ghtag checks git tags (not GitHub Releases) for Inkling, PyPI hrx-loom + HF rev for Qwen4, and has scripts/upgrade-ciru.sh
assert h.upgrader("ciru") and h.upgrader("ciru").endswith("upgrade-ciru.sh")
_c_http, _c_eh = h.http, h.engine_have
h.http = lambda url, *a, **k: __import__("io").BytesIO(b'{"info": {"version": "0.4.0"}}')
assert h.engine_update("ciru").startswith("CIRU hrx-loom v0.3.0 → v0.4.0 · notes: https://pypi.org/project/hrx-loom/0.4.0/"), h.engine_update("ciru")
h.http = lambda url, *a, **k: __import__("io").BytesIO(
    b'{"info": {"version": "0.3.0"}}' if "pypi.org" in url
    else b'# Qwen4 35B A3B \xc2\xb7 Ciru Ultra\n' if "CiruHaloUltra" in url and "/raw/" in url
    else b'# Qwen4 35B A3B \xc2\xb7 Ciru MASTERCLASS v6.2\n' if "/raw/deadbeef" in url
    else b'# Qwen4 35B A3B \xc2\xb7 Ciru MASTERCLASS v6.1\n' if "/raw/7db3e37" in url
    else b'{"sha": "deadbeef00000000000000000000000000000000"}')
assert h.engine_update("ciru") == "CIRU · Ciru MASTERCLASS v6.1 → v6.2 · notes: https://huggingface.co/ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS/commits/main", h.engine_update("ciru")
# stale .hf-rev on disk matching remote must not hide a rolled-back pin
_c_mdir = os.path.dirname(h.launcher_out("server/start-ciru.sh", "--print-model", CIRU_FAMILY="qwen4-q4"))
os.makedirs(_c_mdir, exist_ok=True); open(os.path.join(_c_mdir, ".hf-rev"), "w").write("deadbeef00000000000000000000000000000000\n")
assert h.engine_update("ciru").startswith("CIRU · Ciru MASTERCLASS "), h.engine_update("ciru")
os.remove(os.path.join(_c_mdir, ".hf-rev"))
open(h.MODEL_FILE, "w").write("qwen4-ultra\n")
assert h.engine_update("ciru") == "CIRU · CiruHaloUltra Q8_0 002ba3a → deadbee · notes: https://huggingface.co/ciruai/Qwen4-35B-A3B-CiruHaloUltra/commits/main", h.engine_update("ciru")
h.http = lambda url, *a, **k: __import__("io").BytesIO(b'{"info": {"version": "0.3.0"}}' if "pypi.org" in url else b'{"sha": "002ba3a5f30a005f9593dc684dfde2412f4fc68f"}')
assert h.engine_update("ciru") == "", h.engine_update("ciru")
open(h.MODEL_FILE, "w").write("inkling2-mini\n")
h.engine_have = lambda e: "v1.7.0"
h.http = lambda url, *a, **k: __import__("io").BytesIO(b'[{"name": "v1.6.0"}, {"name": "v1.7.0"}, {"name": "v1.8.0"}]')
assert h.engine_update("ciru") == "CIRU v1.7.0 → v1.8.0 · notes: https://github.com/ciru-ai/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151/releases/tag/v1.8.0", h.engine_update("ciru")
h.http, h.engine_have = _c_http, _c_eh
os.remove(h.MODEL_FILE) if _q4m is None else open(h.MODEL_FILE, "w").write(_q4m)
shutil.rmtree(fn_dir)
# Inkling 2 Mini runs on osmos: the saved model picks its inkling-2-mini pack, anything else DeepSeek-1214 (osmos-evo-1214-s), OSMOS_PACK wins
so = os.path.join(h.REPO, "server", "start-osmos.sh")
ink_agent = tempfile.mkdtemp()
pack = lambda **e: subprocess.run(["bash", so, "--print-pack"], capture_output=True, text=True, env=dict(os.environ, PI_CODING_AGENT_DIR=ink_agent, **e)).stdout.strip()  # noqa: E731
assert pack() == "osmos-evo-1214-s"
open(f"{ink_agent}/harness-model", "w").write("inkling2-mini\n")
assert pack() == "inkling-2-mini" and pack(OSMOS_PACK="osmos-evo-1017") == "osmos-evo-1017"
# the other active packs the catalog names
for mid, want in (("qwen4-q4", "qwen4-35b-a3b-q4"), ("qwen4-fp8", "qwen4-35b-a3b-fp8"), ("qwen4-gsq-iq3xxs", "qwen4-35b-a3b-gsq-iq3xxs"), ("osmos35b", "osmos35b"), ("minicpm5", "minicpm5"), ("deepseek-1214-s", "osmos-evo-1214-s"), ("deepseek-1214-ud", "ud-iq1_m-1214"), ("deepseek-1214-ud-q2", "ud-q2_k_xl-1214"), ("deepseek-1214", "osmos-evo-1214"), ("mistral-5-nano", "nemochonk-nano"), ("mistral-5-nano-liberated", "nemochonk-nano-liberated"), ("mistral-5-nano-liberated-q1", "nemochonk-nano-liberated-q1"), ("mistral-5-flash", "nemochonk-flash"), ("muse-glimmer-1.5", "muse-glimmer-1.5"), ("inkling2-mini-liberated", "inkling-2-mini-liberated"), ("inkling2-mini-liberated-s", "inkling-2-mini-liberated-s"), ("inkling2-small", "osmos-evo-inkling"), ("qwen36-q4", "osmos-evo-1214-s")):
    open(f"{ink_agent}/harness-model", "w").write(mid + "\n")
    assert pack() == want, (mid, pack())
# DeepSeek-1214 packs have no abliterated overlay: start-osmos.sh preserves an existing --q5k-dense overlay even when
# harness-weights=abliterated, switches it cleanly when toggled, and passes --q5k-dense by default on --install (0.30.2+)
import hashlib as _hl
open(f"{ink_agent}/harness-model", "w").write("deepseek-1214-s\n")
open(f"{ink_agent}/harness-weights", "w").write("abliterated\n")
d1214_root = tempfile.mkdtemp()
os.makedirs(f"{d1214_root}/lib/bin", exist_ok=True)
os.makedirs(f"{d1214_root}/lib/tools/install", exist_ok=True)
os.makedirs(f"{d1214_root}/models/osmos-evo-1214-s", exist_ok=True)
os.makedirs(f"{d1214_root}/models/.hf/mrsirg97-rgb--osmos-evo-1214/patches", exist_ok=True)
open(f"{d1214_root}/lib/tools/install/osmos_install.py", "w").write("#!/usr/bin/env python3\nimport sys; print('install:' + ' '.join(sys.argv[1:]))\n")
open(f"{d1214_root}/lib/bin/osmos-api", "w").write("#!/bin/sh\nprintf 'served:%s\\n' \"$*\"\n")
for _p in (f"{d1214_root}/lib/tools/install/osmos_install.py", f"{d1214_root}/lib/bin/osmos-api"):
    os.chmod(_p, 0o755)
_q5k_bytes = b"q5k-dense-patch"
_q5k_hf = f"{d1214_root}/models/.hf/mrsirg97-rgb--osmos-evo-1214/patches/dense-Q5_K.gguf"
open(_q5k_hf, "wb").write(_q5k_bytes)
_q8_bytes = b"q8-dense-patch"
os.makedirs(f"{d1214_root}/models/.hf/mrsirg97-rgb--NemoChonk-Nano-95B-A7B-Preview-GGUF", exist_ok=True)
os.makedirs(f"{d1214_root}/models/nemochonk-nano", exist_ok=True)
_q8_hf = f"{d1214_root}/models/.hf/mrsirg97-rgb--NemoChonk-Nano-95B-A7B-Preview-GGUF/m5-nano-dense-q8.gguf"
open(_q8_hf, "wb").write(_q8_bytes)
_fq5_bytes, _fq8_bytes = b"m5-flash-q5k", b"m5-flash-q8"
os.makedirs(f"{d1214_root}/models/.hf/mrsirg97-rgb--NemoChonk-Flash-422B-A24B-Preview-GGUF", exist_ok=True)
os.makedirs(f"{d1214_root}/models/nemochonk-flash", exist_ok=True)
_fq5_hf = f"{d1214_root}/models/.hf/mrsirg97-rgb--NemoChonk-Flash-422B-A24B-Preview-GGUF/m5-flash-dense-q5k.gguf"
_fq8_hf = f"{d1214_root}/models/.hf/mrsirg97-rgb--NemoChonk-Flash-422B-A24B-Preview-GGUF/m5-flash-dense-q8.gguf"
open(_fq5_hf, "wb").write(_fq5_bytes)
open(_fq8_hf, "wb").write(_fq8_bytes)
open(f"{d1214_root}/lib/tools/install/packs.json", "w").write(json.dumps({
    "packs": {"osmos-evo-1214-s": {"dense_q5k": "evo-1214-dense-q5k"}, "ud-q2_k_xl-1214": {"dense_q5k": "evo-1214-dense-q5k"}, "osmos-evo-1214": {"dense_q5k": "evo-1214-dense-q5k"},
              "nemochonk-nano": {"dense_q8": "m5-nano-dense-q8"},
              "nemochonk-nano-liberated": {"dense_q5k": "m5-flash-dense-q5k", "dense_q8": "m5-nano-dense-q8"},
              "nemochonk-nano-liberated-q1": {"dense_q5k": "m5-flash-dense-q5k", "dense_q8": "m5-nano-dense-q8"},
              "nemochonk-flash": {"dense_q5k": "m5-flash-dense-q5k", "dense_q8": "m5-flash-dense-q8"}},
    "files": {"evo-1214-dense-q5k": {"repo": "mrsirg97-rgb/osmos-evo-1214", "path": "patches/dense-Q5_K.gguf",
                                     "bytes": len(_q5k_bytes), "sha256": _hl.sha256(_q5k_bytes).hexdigest()},
              "m5-nano-dense-q8": {"repo": "mrsirg97-rgb/NemoChonk-Nano-95B-A7B-Preview-GGUF", "path": "m5-nano-dense-q8.gguf",
                                   "bytes": len(_q8_bytes), "sha256": _hl.sha256(_q8_bytes).hexdigest()},
              "m5-flash-dense-q5k": {"repo": "mrsirg97-rgb/NemoChonk-Flash-422B-A24B-Preview-GGUF", "path": "m5-flash-dense-q5k.gguf",
                                     "bytes": len(_fq5_bytes), "sha256": _hl.sha256(_fq5_bytes).hexdigest()},
              "m5-flash-dense-q8": {"repo": "mrsirg97-rgb/NemoChonk-Flash-422B-A24B-Preview-GGUF", "path": "m5-flash-dense-q8.gguf",
                                    "bytes": len(_fq8_bytes), "sha256": _hl.sha256(_fq8_bytes).hexdigest()}},
}))
open(f"{d1214_root}/models/osmos-evo-1214-s/m.gguf", "w").write("x")
_q5k_link = f"{d1214_root}/models/osmos-evo-1214-s/dense-Q5_K.gguf"
os.symlink(_q5k_hf, _q5k_link)
_cfg1214 = f"{d1214_root}/models/osmos-evo-1214-s/osmos.json"
open(_cfg1214, "w").write(json.dumps({"model": f"{d1214_root}/models/osmos-evo-1214-s/m.gguf", "overlay": _q5k_link}))
_env1214 = dict(os.environ, PI_CODING_AGENT_DIR=ink_agent, XDG_CACHE_HOME=d1214_root, OSMOS_DIR=f"{d1214_root}/lib", OSMOS_MODELS=f"{d1214_root}/models")
_env1214.pop("OSMOS_Q5K_DENSE", None)
_r1214 = subprocess.run(["bash", so], capture_output=True, text=True, env=_env1214)
assert _r1214.returncode == 0 and _r1214.stdout.startswith("served:--config "), (_r1214.returncode, _r1214.stdout, _r1214.stderr)
assert json.load(open(_cfg1214)).get("overlay") == _q5k_link  # never stripped when osmos_q5k_dense is unset
_roff = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_env1214, OSMOS_Q5K_DENSE="0"))
assert _roff.returncode == 0 and "overlay" not in json.load(open(_cfg1214)), (_roff.stdout, _roff.stderr)
_ron = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_env1214, OSMOS_Q5K_DENSE="1"))
assert _ron.returncode == 0 and _ron.stdout.startswith("served:--config ") and json.load(open(_cfg1214)).get("overlay") == _q5k_link, (_ron.stdout, _ron.stderr)
_rinst = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=_env1214)
assert _rinst.returncode == 0 and "--q5k-dense" in _rinst.stdout and "--trust-size" in _rinst.stdout, (_rinst.returncode, _rinst.stdout, _rinst.stderr)
_rinst0 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_env1214, OSMOS_Q5K_DENSE="0"))
assert _rinst0.returncode == 0 and "--q5k-dense" not in _rinst0.stdout, (_rinst0.returncode, _rinst0.stdout, _rinst0.stderr)
# osmos-evo-1214 stays stock dense by default on --install unless explicitly opted in
_revo0 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_env1214, OSMOS_PACK="osmos-evo-1214"))
assert _revo0.returncode == 0 and "--q5k-dense" not in _revo0.stdout, (_revo0.returncode, _revo0.stdout, _revo0.stderr)
_revo1 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_env1214, OSMOS_PACK="osmos-evo-1214", OSMOS_Q5K_DENSE="1"))
assert _revo1.returncode == 0 and "--q5k-dense" in _revo1.stdout, (_revo1.returncode, _revo1.stdout, _revo1.stderr)
_rq2 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_env1214, OSMOS_PACK="ud-q2_k_xl-1214"))
assert _rq2.returncode == 0 and "--q5k-dense" in _rq2.stdout, (_rq2.returncode, _rq2.stdout, _rq2.stderr)
# Mistral 5 nemochonk-nano: --q8-dense defaults on for --install, preserved when unset, and fast-switched via OSMOS_Q8_DENSE
open(f"{d1214_root}/models/nemochonk-nano/m.gguf", "w").write("x")
_q8_link = f"{d1214_root}/models/nemochonk-nano/m5-nano-dense-q8.gguf"
os.symlink(_q8_hf, _q8_link)
_cfgm5 = f"{d1214_root}/models/nemochonk-nano/osmos.json"
open(_cfgm5, "w").write(json.dumps({"model": f"{d1214_root}/models/nemochonk-nano/m.gguf", "overlay": _q8_link}))
_envm5 = dict(_env1214, OSMOS_PACK="nemochonk-nano")
_envm5.pop("OSMOS_Q8_DENSE", None)
_rm5 = subprocess.run(["bash", so], capture_output=True, text=True, env=_envm5)
assert _rm5.returncode == 0 and _rm5.stdout.startswith("served:--config ") and json.load(open(_cfgm5)).get("overlay") == _q8_link, (_rm5.stdout, _rm5.stderr)
_rm5off = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5, OSMOS_Q8_DENSE="0"))
assert _rm5off.returncode == 0 and "overlay" not in json.load(open(_cfgm5)), (_rm5off.stdout, _rm5off.stderr)
_rm5on = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5, OSMOS_Q8_DENSE="1"))
assert _rm5on.returncode == 0 and _rm5on.stdout.startswith("served:--config ") and json.load(open(_cfgm5)).get("overlay") == _q8_link, (_rm5on.stdout, _rm5on.stderr)
_rm5inst = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=_envm5)
assert _rm5inst.returncode == 0 and "--q8-dense" in _rm5inst.stdout and "--q5k-dense" not in _rm5inst.stdout, (_rm5inst.returncode, _rm5inst.stdout, _rm5inst.stderr)
_rm5inst0 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5, OSMOS_Q8_DENSE="0"))
assert _rm5inst0.returncode == 0 and "--q8-dense" not in _rm5inst0.stdout, (_rm5inst0.returncode, _rm5inst0.stdout, _rm5inst0.stderr)
# Mistral 5 nemochonk-nano-liberated (--q8-dense default on) and nemochonk-nano-liberated-q1 (--q5k-dense default on) (v0.35.0+)
_rm5lib = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="nemochonk-nano-liberated"))
assert _rm5lib.returncode == 0 and "--q8-dense" in _rm5lib.stdout and "--q5k-dense" not in _rm5lib.stdout, (_rm5lib.stdout, _rm5lib.stderr)
_rm5libq1 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="nemochonk-nano-liberated-q1"))
assert _rm5libq1.returncode == 0 and "--q5k-dense" in _rm5libq1.stdout and "--q8-dense" not in _rm5libq1.stdout, (_rm5libq1.stdout, _rm5libq1.stderr)
_rm5libq1_q8 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="nemochonk-nano-liberated-q1", OSMOS_Q8_DENSE="1"))
assert _rm5libq1_q8.returncode == 0 and "--q8-dense" in _rm5libq1_q8.stdout and "--q5k-dense" not in _rm5libq1_q8.stdout, (_rm5libq1_q8.stdout, _rm5libq1_q8.stderr)
# Mistral 5 nemochonk-flash: supports both --q5k-dense (default on) and --q8-dense (never passes both), fast-switches between them
open(f"{d1214_root}/models/nemochonk-flash/m.gguf", "w").write("x")
_fq5_link = f"{d1214_root}/models/nemochonk-flash/m5-flash-dense-q5k.gguf"
_fq8_link = f"{d1214_root}/models/nemochonk-flash/m5-flash-dense-q8.gguf"
os.symlink(_fq5_hf, _fq5_link)
_cfgm5f = f"{d1214_root}/models/nemochonk-flash/osmos.json"
open(_cfgm5f, "w").write(json.dumps({"model": f"{d1214_root}/models/nemochonk-flash/m.gguf", "overlay": _fq5_link}))
_envm5f = dict(_envm5, OSMOS_PACK="nemochonk-flash")
_rm5finst = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=_envm5f)
assert _rm5finst.returncode == 0 and "--q5k-dense" in _rm5finst.stdout and "--q8-dense" not in _rm5finst.stdout, (_rm5finst.stdout, _rm5finst.stderr)
_rm5finst_q8 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5f, OSMOS_Q8_DENSE="1"))
assert _rm5finst_q8.returncode == 0 and "--q8-dense" in _rm5finst_q8.stdout and "--q5k-dense" not in _rm5finst_q8.stdout, (_rm5finst_q8.stdout, _rm5finst_q8.stderr)
_rm5finst0 = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5f, OSMOS_Q5K_DENSE="0"))
assert _rm5finst0.returncode == 0 and "--q5k-dense" not in _rm5finst0.stdout and "--q8-dense" not in _rm5finst0.stdout, (_rm5finst0.stdout, _rm5finst0.stderr)
_rm5fq8 = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5f, OSMOS_Q8_DENSE="1"))
assert _rm5fq8.returncode == 0 and _rm5fq8.stdout.startswith("served:--config ") and json.load(open(_cfgm5f)).get("overlay") == _fq8_link, (_rm5fq8.stdout, _rm5fq8.stderr)
_rm5fq5 = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5f, OSMOS_Q5K_DENSE="1"))
assert _rm5fq5.returncode == 0 and _rm5fq5.stdout.startswith("served:--config ") and json.load(open(_cfgm5f)).get("overlay") == _fq5_link, (_rm5fq5.stdout, _rm5fq5.stderr)
# Meta Muse-Glimmer-1.5: stock weights only (ignores harness-weights=abliterated)
os.makedirs(f"{d1214_root}/models/muse-glimmer-1.5", exist_ok=True)
open(f"{d1214_root}/models/muse-glimmer-1.5/m.gguf", "w").write("x")
open(f"{d1214_root}/models/muse-glimmer-1.5/d.gguf", "w").write("x")
_cfgmg = f"{d1214_root}/models/muse-glimmer-1.5/osmos.json"
open(_cfgmg, "w").write(json.dumps({"model": f"{d1214_root}/models/muse-glimmer-1.5/m.gguf", "drafter": f"{d1214_root}/models/muse-glimmer-1.5/d.gguf"}))
_rmg = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="muse-glimmer-1.5"))
assert _rmg.returncode == 0 and _rmg.stdout.startswith("served:--config ") and "overlay" not in json.load(open(_cfgmg)), (_rmg.stdout, _rmg.stderr)
# libosmos v0.34.0+: OSMOS_INT4=1|dense|0 forwards --int4/--int4-dense on --install (omitting --npu) and injects into osmos-run.json on serve
_ri4inst = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="muse-glimmer-1.5", OSMOS_INT4="1"))
assert _ri4inst.returncode == 0 and "--int4" in _ri4inst.stdout and "--int4-dense" not in _ri4inst.stdout and "--npu" not in _ri4inst.stdout, (_ri4inst.stdout, _ri4inst.stderr)
_ri4dinst = subprocess.run(["bash", so, "--install"], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="muse-glimmer-1.5", OSMOS_INT4="dense"))
assert _ri4dinst.returncode == 0 and "--int4-dense" in _ri4dinst.stdout and "--npu" not in _ri4dinst.stdout, (_ri4dinst.stdout, _ri4dinst.stderr)
_ri4srv = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="muse-glimmer-1.5", OSMOS_INT4="1"))
assert _ri4srv.returncode == 0 and _ri4srv.stdout.startswith("served:--config "), (_ri4srv.stdout, _ri4srv.stderr)
_ri4cfg = json.load(open(f"{d1214_root}/local-ai-harness/osmos-run.json"))
assert _ri4cfg.get("int4") is True and "sizing (~3 min, once)" not in _ri4srv.stderr, (_ri4cfg, _ri4srv.stderr)
_ri4dsrv = subprocess.run(["bash", so], capture_output=True, text=True, env=dict(_envm5, OSMOS_PACK="muse-glimmer-1.5", OSMOS_INT4="dense"))
assert _ri4dsrv.returncode == 0 and json.load(open(f"{d1214_root}/local-ai-harness/osmos-run.json")).get("int4") == "dense", (_ri4dsrv.stdout, _ri4dsrv.stderr)
# config_menu.osmos_q5k_dense_on and ask_osmos_q5k: reads installed osmos.json when unset, prompts once on 0.30.2+ (or upgrading to it)
import config_menu as _cm
_old_om, _old_ex = os.environ.get("OSMOS_MODELS"), h.common.EXTRAS
os.environ["OSMOS_MODELS"] = f"{d1214_root}/models"
h.common.EXTRAS = f"{ink_agent}/harness-extras.json"
_old_q5k_hooks = (h.common.MODEL_FILE, h.upkeep.engine_have, h.tui.ask_yn, sys.stdin)
try:
    assert _cm.osmos_q5k_dense_on("deepseek-1214-s") is True  # installed with overlay
    assert _cm.osmos_q5k_dense_on("deepseek-1214-ud") is True  # not installed yet -> default on
    assert _cm.osmos_q5k_dense_on("deepseek-1214-ud-q2") is True  # not installed yet -> default on
    assert _cm.osmos_q5k_dense_on("deepseek-1214") is False  # evo-1214 -> opt-in (off by default)
    open(_cfg1214, "w").write(json.dumps({"model": f"{d1214_root}/models/osmos-evo-1214-s/m.gguf"}))
    assert _cm.osmos_q5k_dense_on("deepseek-1214-s") is False  # installed without overlay -> reflects disk
    # ask_osmos_q5k: skips evo-1214, skips < 0.30.2 without upgrade; prompts 1214-s when upgrading to 0.30.3; saves answer
    h.common.MODEL_FILE = f"{ink_agent}/harness-model"
    sys.stdin = type("Tty", (), {"isatty": lambda self: True})()
    asked = []
    h.tui.ask_yn = lambda q, d=False: asked.append((q, d)) or True
    os.makedirs(f"{d1214_root}/models/osmos-evo-1214", exist_ok=True)
    open(f"{d1214_root}/models/osmos-evo-1214/osmos.json", "w").write(json.dumps({"model": "m.gguf"}))
    open(h.common.MODEL_FILE, "w").write("deepseek-1214\n")
    h.upkeep.engine_have = lambda e: "v0.30.3"
    assert h.ask_osmos_q5k("") is False and not asked  # evo-1214 stays opt-in
    open(h.common.MODEL_FILE, "w").write("deepseek-1214-s\n")
    h.upkeep.engine_have = lambda e: "v0.30.1"
    assert h.ask_osmos_q5k("") is False and not asked
    assert h.ask_osmos_q5k("osmos v0.30.1 → v0.30.3") is True and len(asked) == 1 and asked[0][1] is True
    assert json.load(open(h.common.EXTRAS))["osmos_q5k_dense"] is True
    assert h.ask_osmos_q5k("osmos v0.30.1 → v0.30.3") is False and len(asked) == 1  # already answered: not re-asked
    os.remove(h.common.EXTRAS)
    h.upkeep.engine_have = lambda e: "v0.30.3"
    h.tui.ask_yn = lambda q, d=False: asked.append((q, d)) or False
    assert h.ask_osmos_q5k("") is False and json.load(open(h.common.EXTRAS))["osmos_q5k_dense"] is False
    assert any(k == "osmos_q5k" for k, _ in h.plan_steps("osmos", {"stop": [], "download": False, "osmos_q5k": True}))
    open(h.common.EXTRAS, "w").write(json.dumps({"osmos_q5k_dense": True}))
    assert _cm.osmos_q5k_dense_on("deepseek-1214-s") is True and "q5k-dense on" in _cm.choices_items("osmos")
    open(h.common.EXTRAS, "w").write(json.dumps({"osmos_q5k_dense": False}))
    assert _cm.osmos_q5k_dense_on("deepseek-1214-s") is False and "q5k-dense off" in _cm.choices_items("osmos")
    assert _cm.osmos_q8_dense_on("mistral-5-nano") is True  # installed with overlay
    open(h.common.MODEL_FILE, "w").write("mistral-5-nano\n")
    open(h.common.EXTRAS, "w").write(json.dumps({"osmos_q8_dense": False}))
    assert _cm.osmos_q8_dense_on("mistral-5-nano") is False and "q8-dense off" in _cm.choices_items("osmos")
    open(h.common.EXTRAS, "w").write(json.dumps({"osmos_q8_dense": True}))
    assert _cm.osmos_q8_dense_on("mistral-5-nano") is True and "q8-dense on" in _cm.choices_items("osmos")
    open(h.common.MODEL_FILE, "w").write("mistral-5-flash\n")
    open(h.common.EXTRAS, "w").write(json.dumps({"osmos_q5k_dense": True}))
    assert _cm.osmos_q5k_dense_on("mistral-5-flash") is True and "q5k-dense on" in _cm.choices_items("osmos")
    open(h.common.EXTRAS, "w").write(json.dumps({"osmos_q5k_dense": False}))
    assert _cm.osmos_q5k_dense_on("mistral-5-flash") is False and "q5k-dense off" in _cm.choices_items("osmos")
finally:
    h.common.MODEL_FILE, h.upkeep.engine_have, h.tui.ask_yn, sys.stdin = _old_q5k_hooks
    h.common.EXTRAS = _old_ex
    os.environ.pop("OSMOS_MODELS", None) if _old_om is None else os.environ.__setitem__("OSMOS_MODELS", _old_om)
shutil.rmtree(d1214_root)
open(f"{ink_agent}/harness-model", "w").write("inkling2-mini\n")
shutil.rmtree(ink_agent)
assert h.catalog_id("osmos-inkling-2-mini") == "inkling2-mini" and h.engine_title("osmos", "osmos-inkling-2-mini") == "osmos · Inkling 2 Mini"
assert h.catalog_id("osmos-osmos-evo-1214-s") == "deepseek-1214-s" and h.engine_title("osmos", "osmos-osmos-evo-1214-s") == "osmos · DeepSeek-V4.1-1214, evo-s"
assert h.catalog_id("osmos-ud-iq1_m-1214") == "deepseek-1214-ud" and h.engine_title("osmos", "osmos-ud-iq1_m-1214") == "osmos · DeepSeek-V4.1-1214, UD-IQ1_M"
assert h.catalog_id("osmos-ud-q2_k_xl-1214") == "deepseek-1214-ud-q2" and h.engine_title("osmos", "osmos-ud-q2_k_xl-1214") == "osmos · DeepSeek-V4.1-1214, UD-Q2_K_XL"
assert h.catalog_id("osmos-osmos-evo-1214") == "deepseek-1214" and h.engine_title("osmos", "osmos-osmos-evo-1214") == "osmos · DeepSeek-V4.1-1214, evo"
assert h.catalog_id("osmos-nemochonk-nano") == "mistral-5-nano" and h.engine_title("osmos", "osmos-nemochonk-nano") == "osmos · Mistral 5 Nano"
assert h.catalog_id("osmos-nemochonk-nano-liberated") == "mistral-5-nano-liberated" and h.engine_title("osmos", "osmos-nemochonk-nano-liberated") == "osmos · Mistral 5 Nano, liberated"
assert h.catalog_id("osmos-nemochonk-nano-liberated-q1") == "mistral-5-nano-liberated-q1" and h.engine_title("osmos", "osmos-nemochonk-nano-liberated-q1") == "osmos · Mistral 5 Nano, liberated QAT IQ1_M"
assert h.catalog_id("osmos-nemochonk-flash") == "mistral-5-flash" and h.engine_title("osmos", "osmos-nemochonk-flash") == "osmos · Mistral 5 Flash"
assert h.catalog_id("osmos-muse-glimmer-1.5") == "muse-glimmer-1.5" and h.engine_title("osmos", "osmos-muse-glimmer-1.5") == "osmos · Muse-Glimmer-1.5-30B"
assert h.engine_title("osmos", "osmos-osmos-evo") == "osmos · DeepSeek-V4.1-Flash-1214 (osmos-evo-1214-s)"
assert h.entries.model_profile("osmos-inkling-2-mini", h.PROFILES)["compat"] == {"thinkingFormat": "openai"}  # not DeepSeek's profile
real_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else "qwen38-27b\n"
open(h.MODEL_FILE, "w").write("deepseek-1214-s\n")
assert h.osmos_own() and "DeepSeek-V4.1-1214" in h.choices_line("osmos") and "weights" not in h.choices_line("osmos")
saved_sc, h.server_ctx = h.server_ctx, lambda port: 0
assert h.engine_ctx("osmos") == 1048576
h.server_ctx = saved_sc
open(h.MODEL_FILE, "w").write("inkling2-mini\n")
assert h.osmos_own() and "Inkling 2 Mini" in h.choices_line("osmos") and "weights" not in h.choices_line("osmos")
open(h.MODEL_FILE, "w").write("minicpm5\n")  # osmos's MiniCPM5 pack: its own name, stock only, 512K window
assert h.osmos_own() and "MiniCPM5" in h.choices_line("osmos") and "weights" not in h.choices_line("osmos")
saved_sc, h.server_ctx = h.server_ctx, lambda port: 0
assert h.engine_ctx("osmos") == 524288 and h.engine_ctx("ciru") == h.PROFILES["engines"]["ciru"].get("ctx", 0)
h.server_ctx = saved_sc
open(h.MODEL_FILE, "w").write("deepseek\n")  # deepseek (1017) was dropped from osmos in v0.34.3: osmos falls back to its default deepseek-1214-s
assert h.osmos_own() and "DeepSeek-V4.1-1214" in h.choices_line("osmos") and "weights" not in h.choices_line("osmos")
# ...and on Strata (0.2.20: its SQ-20 native pack): the same saved answer, Strata's own [family, size] and run script, still no weights answer
ink = h.catalog()["inkling2-mini"]
assert "strata" in ink["engines"] and ink["strata"] == ["inkling-2-mini", "SQ-20"] and ink["run"] == "run-inkling-2-mini-sq-20.sh", ink
assert h.catalog_id("inkling-2-mini-sq-20") == "inkling2-mini" and h.engine_title("strata", "inkling-2-mini-sq-20") == "strata · Inkling 2 Mini"
open(h.MODEL_FILE, "w").write("inkling2-mini\n")
assert h.engine_model("strata") == "inkling2-mini" and "model inkling2-mini" in h.choices_line("strata") and "weights" not in h.choices_line("strata")
assert h.engine_model("halogen") == "inkling2-mini"  # halogen 0.20.7-inkling-preview loads it
open(h.MODEL_FILE, "w").write("qwen36-q4\n")
assert h.engine_model("halogen") == "flash-next"  # an engine that cannot load it keeps Flash-Next
open(h.MODEL_FILE, "w").write("inkling2-mini\n")
assert h.engine_model("gufo") == "inkling2-mini" and "weights" not in h.choices_line("gufo")  # gufo 0.37+ loads it, stock only
sp = h.entries.model_profile("inkling-2-mini-sq-20", h.PROFILES)  # Strata's build does not think: no effort is sent, the release's temperature stays
assert sp["reasoning"] is False and "compat" not in sp and "thinkingLevelMap" not in sp and sp["samplingParams"] == {"temperature": 1.0} and sp["maxTokens"] == 4096, sp
assert h.entries.model_profile("osmos-inkling-2-mini", h.PROFILES)["reasoning"] is True
# ...and on CIRU, which loads nothing else: Inkling whatever the saved answer, osmos's thinking profile, and the only Inkling
# engine with a weights answer (SC117's attention edit patched into its folder); Strata and osmos keep none for Inkling
assert h.engine_model("ciru") == "inkling2-mini" and h.engine_title("ciru", "ciru-inkling-2-mini") == "CIRU · Inkling 2 Mini"
assert "Inkling 2 Mini" in h.choices_line("ciru") and "weights" in h.choices_line("ciru")
# CIRU's other builds: chosen by the saved answer, no weights answer (Tess, Qwen4, and Mistral 5 Nano have no abliterated build)
for mid in ("tess-4.5", "qwen4-q4", "qwen4-ultra", "mistral-5-nano", "mistral-5-nano-crown"):
    open(h.MODEL_FILE, "w").write(mid + "\n")
    assert h.engine_model("ciru") == mid and "weights" not in h.choices_line("ciru") and not h.has_abl("ciru", mid), mid
open(h.MODEL_FILE, "w").write("qwen36-q4\n")
assert h.engine_model("ciru") == "inkling2-mini"  # a model CIRU cannot load: its own Inkling, not Flash-Next
cl = os.path.join(h.REPO, "server", "start-ciru.sh")
cm = tempfile.mkdtemp()
ce = lambda fam, **kw: dict(os.environ, CIRU_FAMILY=fam, CIRU_MODELS=cm, PI_CODING_AGENT_DIR=cm, **kw)  # noqa: E731
assert subprocess.run(["bash", cl, "--print-model"], capture_output=True, text=True, env=ce("tess-4.5")).stdout.strip() == f"{cm}/Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151/model-00001-of-00001.safetensors"
# CIRU Loom Qwen4 builds (MASTERCLASS: two shards + own draft; Ultra: one file): own venv, --print-model, --check, fixed/elastic launch flags, the preset
lvenv = os.path.join(cm, "loom-venv")
os.makedirs(os.path.join(lvenv, "bin"))
with open(os.path.join(lvenv, "bin", "loom-serve"), "w") as _f:
    _f.write("#!/bin/sh\nprintf '%s\\n' \"$PWD\" \"$*\"\n")
os.chmod(os.path.join(lvenv, "bin", "loom-serve"), 0o755)
_fbin = tempfile.mkdtemp()  # long-1m is gated on >= 96 GB: stand in for hw.mem_gb() so the test does not depend on the host
with open(os.path.join(_fbin, "python3"), "w") as _f:
    _f.write('#!/bin/sh\nprintf "%s\\n" "${FAKE_MEM_GB:-0}"\n')
os.chmod(os.path.join(_fbin, "python3"), 0o755)
_mem = lambda gb: dict(PATH=_fbin + os.pathsep + os.environ["PATH"], FAKE_MEM_GB=str(gb))  # noqa: E731
for fam, pkg, files, vision, pool, preset in (
        ("qwen4-q4", "Qwen4-35B-A3B-Ciru-MASTERCLASS", ("winner-v5e-core-00001-of-00002.gguf", "ple-00002-of-00002.gguf", "mtp-foundry-g4.gguf", "dflash2-qwen4-q4_k.gguf"), "mmproj-Qwen4-35B-A3B-BF16.gguf", "fixed", "vision-mtp-256k"),
        ("qwen4-crown", "Qwen4-35B-A3B-Ciru-CROWN", ("sovereign78-core-00001-of-00002.gguf", "ple-00002-of-00002.gguf", "mtp-foundry-g4.gguf", "dflash2-qwen4-q4_k.gguf"), "mmproj-Qwen4-35B-A3B-BF16.gguf", "fixed", "vision-mtp-256k"),
        ("qwen4-ultra", "Qwen4-35B-A3B-CiruHaloUltra", ("Qwen4-35B-A3B-CiruHaloUltra.gguf", "mtp-Qwen4-35B-A3B-Q8_0.gguf"), "mmproj-Qwen4-35B-A3B-BF16.gguf", "fixed", ""),
        ("mistral-5-nano", "Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS", ("nemochonk-base.safetensors", "nemochonk-mx.safetensors", "nemochonk-masterclass-v2-dense.safetensors", "nemochonk-phead128k-g4.safetensors"), "nemochonk-vision.safetensors", "elastic", "masterclass-dsa-mtp2-1m-c8"),
        ("mistral-5-nano-crown", "Mistral-5-Nano-95B-A7B-Ciru-CROWN", ("nemochonk-base.safetensors", "nemochonk-mx.safetensors", "nemochonk-crown-dense.safetensors", "nemochonk-phead128k-g4.safetensors", "nemochonk-blk40-g4.safetensors"), "nemochonk-vision.safetensors", "elastic", "crown-dsa-mtp2-1m-c8")):
    assert subprocess.run(["bash", cl, "--print-model"], capture_output=True, text=True, env=ce(fam)).stdout.strip() == f"{cm}/{pkg}/model.json"
    assert subprocess.run(["bash", cl, "--check"], capture_output=True, text=True, env=ce(fam, CIRU_LOOM_VENV=lvenv)).returncode == 1
    pdir = os.path.join(cm, pkg, "parameter")
    os.makedirs(pdir, exist_ok=True)
    open(os.path.join(cm, pkg, "model.json"), "w").write("{}")
    for fn in (*files, vision):
        open(os.path.join(pdir, fn), "wb").write(b"x")
    assert subprocess.run(["bash", cl, "--check"], capture_output=True, text=True, env=ce(fam, CIRU_LOOM_VENV=lvenv)).returncode == 0
    os.remove(os.path.join(pdir, files[1]))  # MASTERCLASS: the PLE shard, second of two; Ultra: the draft; Mistral: mx experts
    assert subprocess.run(["bash", cl, "--check"], capture_output=True, text=True, env=ce(fam, CIRU_LOOM_VENV=lvenv)).returncode == 1
    open(os.path.join(pdir, files[1]), "wb").write(b"x")
    out = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce(fam, CIRU_LOOM_VENV=lvenv)).stdout.splitlines()
    assert out[0] == f"{cm}/{pkg}" and "--model=./model.json" in out[1] and f"--pool_backing={pool}" in out[1] and "--listen=127.0.0.1:18753" in out[1], out
    assert (f"--preset={preset}" in out[1]) == (preset != ""), out  # MASTERCLASS/CROWN/Mistral name a preset; Ultra's single chat preset needs no flag
    if fam.startswith("mistral-5-nano"):
        want_mem = "105000000000" if fam == "mistral-5-nano-crown" else "104000000000"
        assert f"--memory_bytes={want_mem}" in out[1] and "--request_body_bytes=67108864" in out[1], out
out_el = subprocess.run(["bash", cl], capture_output=True, text=True,
                        env=ce("qwen4-q4", CIRU_LOOM_VENV=lvenv, CIRU_LOOM_POOL="elastic", CIRU_LOOM_MEM_BYTES="98000000000", CIRU_LOOM_PRESET="vision-mtp-1m-c8")).stdout
assert "--pool_backing=elastic" in out_el and "--memory_bytes=98000000000" in out_el and "--preset=vision-mtp-1m-c8" in out_el, out_el
# saved ciru_preset in harness-extras.json maps balanced/interactive/long-1m; explicit CIRU_LOOM_PRESET overrides it
_ex_f = os.path.join(cm, "harness-extras.json")
open(_ex_f, "w").write('{"ciru_preset": "interactive"}')
out_int = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce("qwen4-q4", CIRU_LOOM_VENV=lvenv)).stdout
assert "--preset=vision-dflash-256k" in out_int and "--pool_backing=fixed" in out_int, out_int
open(_ex_f, "w").write('{"ciru_preset": "long-1m"}')
out_1m = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce("qwen4-q4", CIRU_LOOM_VENV=lvenv, **_mem(128))).stdout
assert "--preset=vision-dflash-1m-c8" in out_1m and "--pool_backing=elastic" in out_1m and "--memory_bytes=100000000000" in out_1m, out_1m
out_1m_low = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce("qwen4-q4", CIRU_LOOM_VENV=lvenv, **_mem(64))).stdout
assert "--preset=vision-mtp-256k" in out_1m_low and "--pool_backing=fixed" in out_1m_low and "--memory_bytes" not in out_1m_low, out_1m_low  # under 96 GB: default preset
open(_ex_f, "w").write('{"ciru_preset": "64gb"}')
out_64 = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce("qwen4-q4", CIRU_LOOM_VENV=lvenv)).stdout
assert "--preset=vision-dflash-64gb" in out_64 and "--pool_backing=fixed" in out_64, out_64
out_64_crown = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce("qwen4-crown", CIRU_LOOM_VENV=lvenv)).stdout
assert "--preset=vision-mtp-256k" in out_64_crown, out_64_crown  # CROWN has no vision-dflash-64gb preset
out_ov = subprocess.run(["bash", cl], capture_output=True, text=True, env=ce("qwen4-q4", CIRU_LOOM_VENV=lvenv, CIRU_LOOM_PRESET="he-fast-c32")).stdout
assert "--preset=he-fast-c32" in out_ov and "--pool_backing=fixed" in out_ov, out_ov
os.remove(_ex_f)
_old_cm = os.environ.get("CIRU_MODELS")
os.environ["CIRU_MODELS"] = cm
assert h.has_weights("ciru", "qwen4-q4") and h.has_weights("ciru", "qwen4-crown") and h.has_weights("ciru", "qwen4-ultra")
assert h.has_weights("ciru", "mistral-5-nano") and h.has_weights("ciru", "mistral-5-nano-crown")
assert h.catalog_id("Mistral-5-Nano-Ciru-MASTERCLASS") == "mistral-5-nano" and h.catalog_id("Mistral-5-Nano-Ciru-CROWN") == "mistral-5-nano-crown"
open(os.path.join(cm, "Qwen4-35B-A3B-Ciru-MASTERCLASS", "README.md"), "w").write("# Qwen4 35B A3B · Ciru MASTERCLASS v6.1\n")
assert "Ciru MASTERCLASS v6.1" in h.versioned_title("ciru", "Qwen4-35B-A3B-Ciru-MASTERCLASS"), h.versioned_title("ciru", "Qwen4-35B-A3B-Ciru-MASTERCLASS")
assert h._clean_log_line('{"event":"ready","address":"127.0.0.1:18753","models":1}') == "ready"
assert h._clean_log_line("Downloading: 50%") == "Downloading: 50%"
# decode speed regression against best recorded: >=5% drop annotates the ready speed line; <5% stays quiet
assert "(-9% vs best 165.0)" in h.benchmarks.speed_line("ciru", "Qwen4-35B-A3B-Ciru-MASTERCLASS", {"decode_tps": 150.2, "best_decode_tps": 165.0, "prefill_tps": 3255, "when": "2026-12-13"})
assert "vs best" not in h.benchmarks.speed_line("ciru", "Qwen4-35B-A3B-Ciru-MASTERCLASS", {"decode_tps": 158.0, "best_decode_tps": 165.0, "prefill_tps": 3255, "when": "2026-12-13"})
if _old_cm is None:
    os.environ.pop("CIRU_MODELS", None)
else:
    os.environ["CIRU_MODELS"] = _old_cm
# the Fast102 folder MASTERCLASS replaced: the not-installed note names it for qwen4-q4 on --check and on a bare run (prune lists it too), not for Ultra
fm = tempfile.mkdtemp()
os.makedirs(os.path.join(fm, "Qwen4-35B-A3B-CiruHalo-Fast102"))
chk = lambda fam, *a: subprocess.run(["bash", cl, *a], capture_output=True, text=True, env=dict(os.environ, CIRU_FAMILY=fam, CIRU_MODELS=fm, PI_CODING_AGENT_DIR=fm, CIRU_LOOM_VENV=lvenv)).stderr  # noqa: E731
assert all("Qwen4-35B-A3B-CiruHalo-Fast102" in s and "harness prune" in s for s in (chk("qwen4-q4", "--check"), chk("qwen4-q4"))) and "Fast102" not in chk("qwen4-ultra", "--check"), chk("qwen4-q4", "--check")
assert subprocess.run(["bash", cl, "--check"], capture_output=True, env=dict(os.environ, CIRU_FAMILY="qwen4-q4", CIRU_MODELS=fm, CIRU_LOOM_VENV=lvenv)).returncode == 1  # the note does not turn a missing install into exit 0
shutil.rmtree(fm)
shutil.rmtree(cm)
assert h.has_abl("ciru", "inkling2-mini") and not h.has_abl("strata", "inkling2-mini") and not h.has_abl("osmos", "inkling2-mini")
assert h.hw_key("ciru", "ciru-inkling-2-mini", "stock") != h.hw_key("ciru", "ciru-inkling-2-mini", "abliterated")  # tune keeps them apart
assert "SC117" in h.weights_labels("ciru")["abliterated"]
for w, d in (("stock", "Inkling-2-Mini-CIRU-Halo-Agent-gfx1151"), ("abliterated", "Inkling-2-Mini-CIRU-Halo-Agent-gfx1151-abliterated")):
    out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-ciru.sh"), "--print-model"], capture_output=True, text=True,
                         env=dict(os.environ, CIRU_MODELS="/m", CIRU_WEIGHTS=w)).stdout.strip()
    assert out == f"/m/{d}/model-00001-of-00001.safetensors", out
# the patcher refuses a stock file that is not CIRU's pinned one (its offsets would be wrong) and leaves no folder behind
_src, _dst = tempfile.mkdtemp(), tempfile.mktemp()
open(os.path.join(_src, "model-00001-of-00001.safetensors"), "wb").write(b"not the release")
_r = subprocess.run([sys.executable, os.path.join(h.REPO, "scripts", "ciru-abliterate.py"), _src, _dst], capture_output=True, text=True)
assert _r.returncode == 1 and "pinned edit offsets" in _r.stderr and not os.path.exists(_dst) and not os.path.exists(_dst + ".partial"), _r.stderr
assert h.entries.model_profile("ciru-inkling-2-mini", h.PROFILES) == h.entries.model_profile("osmos-inkling-2-mini", h.PROFILES)
open(h.MODEL_FILE, "w").write("deepseek\n")
assert h.engine_model("ciru") == "inkling2-mini" and h.engine_title("ciru", None) == "CIRU · Inkling 2 Mini"
assert subprocess.run(["bash", os.path.join(h.REPO, "server", "start-ciru.sh"), "--check"], capture_output=True,
                      env=dict(os.environ, CIRU_MODELS=tempfile.mkdtemp(), CIRU_TAG="v0.0.0")).returncode == 1  # nothing there: the wizard offers --install
open(h.MODEL_FILE, "w").write(real_model)
assert h.catalog_id("qwen3.8-flash-next-ud-q4_k_xl") == "flash-next" and h.catalog_id("qwen3.8-flash-next-iq3_xxs") == "flash-next-iq3_xxs"
assert "weights" in h.choices_line("gufo") and "weights" not in h.choices_line("halogen")  # Q4 has an abliterated build on gufo; halogen runs its stock ht4 27B
assert h.hw_key("gufo", "m", "stock", "qwen38-27b") != h.hw_key("gufo", "m", "abliterated", "qwen38-27b") == h.hw_key("gufo", "m", "abliterated", "qwen38-27b")
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")  # keyed apart from the Q4 as well
assert "weights" in h.choices_line("gufo") and h.hw_key("gufo", "m", "abliterated", "qwen38-27b-q8") != h.hw_key("gufo", "m", "abliterated", "qwen38-27b")
for fam, w, f in (("qwen38-27b", "stock", "/Qwen3.8-27B-UD-Q4_K_XL.gguf"), ("qwen38-27b", "abliterated", "/Huihui-Qwen3.8-27B-abliterated-UD-Q4_K_XL.gguf"),
                  ("qwen38-27b-q8", "stock", "/Qwen3.8-27B-UD-Q8_K_XL.gguf"), ("qwen38-27b-q8", "abliterated", "/Huihui-Qwen3.8-27B-abliterated-UD-Q8_K_XL.gguf")):
    assert subprocess.run(["bash", os.path.join(h.REPO, "server", "start-gufo-flashnext.sh"), "--print-model"], capture_output=True, text=True,
                          env=dict(os.environ, GUFO_FAMILY=fam, GUFO_WEIGHTS=w)).stdout.strip().endswith(f), (fam, w)
open(h.MODEL_FILE, "w").write("qwen38-27b\n")
# the weights menu on the 27B Q4 and Q8: stock and abliterated are both real files, so either pick is a change
open(h.WEIGHTS, "w").write("stock\n")
seen = []
real_choose, real_yn = h.choose, h.ask_yn
real_stdin, h.sys.stdin = h.sys.stdin, types.SimpleNamespace(isatty=lambda: True)
h.choose = lambda q, o, y, esc=None, notes=(): seen.clear() or seen.extend(o) or next(x for x in o if x.startswith("abliterated"))
assert h.ask_weights("gufo", back=True) is True and "abliterated UD-Q4_K_XL (huihui-ai" in " ".join(seen) and "Flash-Next" not in " ".join(seen), seen
h.choose = lambda q, o, y, esc=None, notes=(): seen.clear() or seen.extend(o) or next(x for x in o if x.startswith("stock"))
assert h.ask_weights("gufo", back=True) is True and h.weights_pref() == "stock" and "stock UD-Q4_K_XL (Unsloth)" in " ".join(seen)
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")
h.choose = lambda q, o, y, esc=None, notes=(): seen.clear() or seen.extend(o) or next(x for x in o if x.startswith("abliterated"))
assert h.ask_weights("gufo", back=True) is True and "abliterated UD-Q8_K_XL (huihui-ai" in " ".join(seen), seen
# llama.cpp on Qwen3.6: no abliterated build, so no weights question (the model menu switches to a model that has one)
open(h.MODEL_FILE, "w").write("qwen36-q4\n")
h.choose = lambda q, o, y, esc=None, notes=(): (_ for _ in ()).throw(AssertionError(f"asked: {q}"))
assert h.ask_weights("llamacpp", back=True) is False
h.choose, h.ask_yn = real_choose, real_yn
h.sys.stdin = real_stdin
os.remove(h.WEIGHTS)  # back to never asked, as the tests below expect
# ./harness use gufo with gufo up on another model: it asks, even though use passes yes=True (it used to keep the old model)
up = {"engines": [{"engine": "gufo", "port": 8080, "models": ["qwen3.8-27b"]}]}  # gufo serving the Q4
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")  # saved: the Q8
asked = []
real_yn, real_stdin = h.ask_yn, h.sys.stdin
h.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
h.ask_yn = lambda q, d=False, notes=(): asked.append(q) or False
assert h.pick_engine(up, True, "gufo") == ("gufo", None) and asked, asked  # declined: warned, not restarted
h.ask_yn, h.sys.stdin = real_yn, real_stdin
open(h.MODEL_FILE, "w").write("qwen38-27b\n")  # saved Q4 == served Q4: no question
assert not h.serves_other("gufo", {x["engine"]: x for x in up["engines"]})
# switch_now (a model change in ./harness config): start it, restart it only where the change needs it, then rewire pi
calls = []
saved = {n: getattr(h, n) for n in ("detect", "plan_start", "start_engine", "stop_engine", "served_models", "install_extensions", "finish", "ask_yn", "weight_plan")}
h.ask_yn = lambda q, d=False, notes=(): True
hint = []  # the kept-weights hint asks the plan for the engine switched to, treated as in use
h.weight_plan = lambda engs, live=None: hint.append((tuple(engs), live)) or []
h.plan_start = lambda e, r, ask_start=True, **kw: calls.append(f"plan ask_start={ask_start}") or {"stop": None, "download": False}
h.start_engine = lambda e, r, plan=None, wait_s=900: calls.append(f"start {e}") or True
h.stop_engine = lambda e, r: calls.append(f"stop {e}") or True
h.served_models = lambda port, e=None, base=None, key=None: ["qwen3.8-27b-q8"]
h.install_extensions = lambda e, verbose=False: calls.append("wire")
h.finish = lambda e, m, no_tune, launch=False, share=False: calls.append(f"finish {e} {m}")
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")
for up, want in (({"engines": [{"engine": "gufo", "port": 8080, "models": ["qwen3.8-27b-q8"]}]}, ["plan ask_start=False", "wire", "finish gufo qwen3.8-27b-q8"]),
                 ({"engines": [{"engine": "gufo", "port": 8080, "models": ["qwen3.8-27b"]}]}, ["plan ask_start=False", "stop gufo", "start gufo", "wire"]),
                 ({"engines": [{"engine": "strata", "port": 8080, "models": ["flash-next"]}]}, ["plan ask_start=False", "stop strata", "start strata", "wire"])):
    calls.clear()
    h.detect = lambda up=up: up
    h.switch_now("gufo" if "gufo" in str(up) else "strata")
    assert calls[:len(want)] == want, calls
assert {e for (e,), live in hint} == {"gufo", "strata"} and all(e in live for (e,), live in hint), hint
for n, f in saved.items():
    setattr(h, n, f)
# ready screen's memory line: gufo's own load log; another model's load says nothing
log = os.path.join(AGENT, "gufo-test.log")
open(log, "w").write("x [cache] schema=c event=configured sessions=2 capacity_bytes=21991874560\n"
                      "x [loader] event=load_completed model=qwen3.8-27b-q8 sessions=2 context_tokens=262144 gpu_device_used_mib=82787 gpu_device_total_mib=126976\n")
real_log, h.engine_log = h.engine_log, lambda e: log
m = h.gufo_memory("qwen3.8-27b-q8")
assert m == "81 of 124 GiB GPU memory in use", m  # the total only: a per-part breakdown did not add up
assert h.gufo_memory("qwen3.8-27b") == ""
# ready screen: status in plain units, then the next step; a failed check points at the doctor instead of start.sh
import contextlib, io
saved = {n: getattr(h, n) for n in ("verified", "apply", "launch_offer", "tune", "rollback_pins")}
h.launch_offer = lambda *a: None
for ok, ctx, want in ((True, 262144, "256K tokens"), (False, 1048576, "1M tokens")):
    h.verified, h.apply, out = (lambda e, ok=ok: ok), (lambda e, m, t, ctx=ctx: ("osmos", "m", ctx)), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
        h.finish("osmos", "osmos-inkling-2-mini", True)
    s = out.getvalue()
    assert want in s and ("./start.sh ~/your-project" in s) == ok and "(pi: " not in s and "choices" not in s, s
    assert s.count("status") == 1, s  # the doctor/status pair is not listed twice
# a fresh probe on the same engine and model (after an upgrade) shows the decode before it, and warns when it dropped
h.tune = lambda e, m: {"prefill_tps": 1400, "decode_tps": 25.0, "samples": 3, "spread": {"decode_code": 0}}
h.rollback_pins = lambda e: {"STRATA_IMAGE": ("a", "b")}
h.jput(os.path.join(AGENT, "harness-tuned.json"), {h.hw_key("osmos", "osmos-inkling-2-mini"): {"decode_tps": 31.8}})
out = io.StringIO()
with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
    h.finish("osmos", "osmos-inkling-2-mini", False)
assert "31.8 → 25.0 t/s" in out.getvalue() and "21% slower" in out.getvalue() and "rollback" in out.getvalue(), out.getvalue()
for n, f in saved.items():
    setattr(h, n, f)
h.engine_log = real_log
os.remove(log)
os.remove(h.MODEL_FILE)
# start.sh checks and offers an engine upgrade once a day per engine; another engine, or a day later, is due again
assert h.offer_due("gufo") and not h.offer_due("gufo") and h.offer_due("strata") and h.offer_due("gufo")
os.utime(h.UPDATE_OFFERED, (0, 0))
assert h.offer_due("gufo")
os.remove(h.UPDATE_OFFERED)
# ./harness report: the lines a bug report needs, and nothing private (home folder and user name are redacted)
real_home, real_user = os.environ.get("HOME"), os.environ.get("USER")
os.environ["HOME"], os.environ["USER"] = "/home/alice_example", "alice_example"
assert h.redact("/home/alice_example/models/x by alice_example") == "~/models/x by <user>"
assert h.redact("nothing here") == "nothing here"
rep = h.report_text(doctor=False)
for key in ("harness:", "OS:", "CPU:", "RAM:", "GPU:", "NPU:", "engine:", "model:", "speed:", "pi:"):
    assert f"\n{key}" in rep, (key, rep)
assert "alice_example" not in rep and "doctor:" not in rep
real_rd = h.run_doctor
h.run_doctor = lambda: (False, ["\u2717 halogen down /home/alice_example/x"])
rep = h.report_text(doctor=True)
assert "doctor:   1 problem(s)" in rep and "halogen down ~/x" in rep and "alice_example" not in rep, rep
h.run_doctor = real_rd
os.environ["HOME"], os.environ["USER"] = real_home, real_user
# status reports an opted-out sidecar as off, not down
open(f"{AGENT}/harness-sidecar", "w").write("0\n")
assert "sidecar off" in h.choices_line()
# weights: stock until answered; the launchers resolve the saved answer to the file they load; tuning is keyed per weights
assert h.weights_pref() == "stock" and h.ask_weights("halogen") is False and "weights stock" in h.choices_line()
# tune results: stock and abliterated apart, old ones (no "weights" field) told apart by their key; another model left out
r = lambda d, p, **kw: {"engine": "osmos", "model": "osmos-osmos-evo", "when": "2026-11-15", "protocol": h.BENCH_ID, "decode_tps": d, "prefill_tps": p, **kw}  # noqa: E731
h.jput(os.path.join(AGENT, "harness-tuned.json"), {h.hw_key("osmos", "osmos-osmos-evo", "stock", "deepseek"): r(33.5, 469),
                                                  h.hw_key("osmos", "osmos-osmos-evo", "abliterated", "deepseek"): r(34.3, 475),
                                                  "x": {**r(36.0, 405), "engine": "gufo", "model": "qwen3.8-27b", "weights": "stock"},
                                                  "y": {**r(35.0, 400), "engine": "gufo", "model": "qwen3.8-27b", "weights": "abliterated", "when": "2026-11-14"},
                                                  "z": {**r(16.0, 300), "engine": "gufo", "model": "qwen3.8-27b-q8"},
                                                  "w": {**r(60.0, 1900), "engine": "halogen", "model": "halogen-qwen3.8-flash-next", "weights": "stock"}})
assert set(h.speeds("osmos")) == {"stock", "abliterated"}, h.speeds("osmos")
assert h.route_speed({"engine": "osmos", "why": "36-42 t/s"}, "deepseek") == "33.5 t/s"  # the model menu shows the measured one, not the published ~
open(h.WEIGHTS, "w").write("abliterated\n")  # a row names the weights only when they are not the ones you run
assert h.route_speed({"engine": "halogen", "why": ""}, "flash-next") == "60.0 t/s stock" and h.route_speed({"engine": "gufo", "why": ""}, "qwen38-27b-q8") == "16.0 t/s"  # one decimal, so columns line up
os.remove(h.WEIGHTS)
assert "stock 33.5 t/s" in h.speed_text("osmos") and "abliterated 34.3 t/s" in h.speed_text("osmos")
assert h.speed_text("gufo", "flash-next") == "" and "36.0" in h.speed_text("gufo", "qwen38-27b")
# the 27B Q4 has an abliterated build too, so both results are labelled; the Q8 keeps its own apart from the Q4
assert h.speed_text("gufo", "qwen38-27b").startswith("abliterated 35.0 t/s") and "stock 36.0" in h.speed_text("gufo", "qwen38-27b"), h.speed_text("gufo", "qwen38-27b")
assert h.speed_text("gufo", "qwen38-27b-q8").startswith("16.0 t/s")
# a running gufo on another model than the saved answer needs a restart (Q4 up, Q8 saved)
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")
up = lambda m: {"gufo": {"engine": "gufo", "port": 8080, "models": [m]}}  # noqa: E731
assert h.serves_other("gufo", up("qwen3.8-27b")) and not h.serves_other("gufo", up("qwen3.8-27b-q8")) and not h.serves_other("gufo", {})
open(h.MODEL_FILE, "w").write("flash-next\n")
assert h.serves_other("gufo", up("qwen3.8-27b")) and not h.serves_other("gufo", up("qwen3.8-flash-next")) and not h.serves_other("strata", up("x"))
os.remove(h.MODEL_FILE)
os.remove(os.path.join(AGENT, "harness-tuned.json"))
k_stock = h.hw_key("gufo", "m")
open(h.WEIGHTS, "w").write("abliterated\n")
assert h.weights_file("gufo").endswith("orca-uncensored/Qwen3.8-Flash-Next-Uncensored-Gufo-00001-of-00005.gguf")
assert h.weights_file("halogen").endswith("/qwen38-flash-next-v2-abliterated.hgn")
assert h.hw_key("gufo", "m") != k_stock and h.hw_key("strata", "m") == h.hw_key("strata", "m")
os.remove(h.WEIGHTS)
assert h.hw_key("gufo", "m") == k_stock
# the refusal canary is what makes the weights answer measurable: its classifier must call
# an apology a refusal and an answer that merely says "can't" a normal reply
rc = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "bench", "refusal-canary.py"), "--self-test"], capture_output=True, text=True)
assert rc.returncode == 0 and "verdicts correct" in rc.stdout, rc.stdout + rc.stderr
os.remove(f"{AGENT}/harness-sidecar")
# setup order: update offered right after the engine pick (before any start question); then install (no launch),
# free memory, upgrade, start last; an upgrade forces a fresh probe even when a saved result exists
import argparse, types
calls, saved = [], {n: getattr(h, n) for n in ("pick_engine", "update_offer", "upgrader", "install_extensions", "prepare_start", "bring_up", "finish", "harness_update_offer", "ask_sidecar", "ask_once", "served_models", "ask_agent")}
# the update offer may restart the wizard through execv (no `finally`, so UNDO never runs): it has to come before any answer is written
h.harness_update_offer = lambda: calls.append("restart_offer")
h.ask_sidecar = lambda *a: None
h.ask_agent = lambda r: calls.append("agent")
h.ask_once = lambda *a: False
# ask=False: setup asks no stop/download/start question one by one, its "about to" list and Continue? confirm them
h.pick_engine = lambda d, yes, want=None, on_pick=None, ask=True, **k: (on_pick("gufo"), calls.append(f"plan_start ask={ask}"), ("gufo", {"stop": ["halogen"], "download": False}))[2]
h.update_offer = lambda e: calls.append("update_offer") or "gufo v1 → v2"
h.upgrader = lambda e: "/bin/true"
h.install_extensions = lambda e, x, v, launch=True: calls.append(f"install launch={launch}") or True
h.prepare_start = lambda p, r, say=None: calls.append("prepare") or True
h.served_models = lambda *a: []
real_popen, h.subprocess.Popen = h.subprocess.Popen, lambda a, **k: calls.append(" ".join(a)) or types.SimpleNamespace(poll=lambda: 0, wait=lambda: 0)
h.bring_up = lambda d, e, p, y: calls.append(f"start plan={p is not None}") or (e, "Qwen3-8B")
h.finish = lambda e, m, no_tune, launch=False, share=False: calls.append(f"probe={not no_tune}")
real_cap, h.capacity = h.capacity, lambda: {"gpu_name": "t", "vram_gb": 0, "fast_gb": 8, "disk_free_gb": 500}  # keeps lspci out of the recorded calls
real_run, h.subprocess.run = h.subprocess.run, lambda *a, **k: calls.append("upgrade" if a[0][0] == "bash" else " ".join(a[0][:3])) or types.SimpleNamespace(returncode=0)
real_ec, h.engine_containers = h.engine_containers, lambda e: []  # detection asks docker about the mock: not a recorded call
real_home, os.environ["HOME"] = os.environ["HOME"], tempfile.mkdtemp()  # the pull log goes to ~/.cache: keep it off the real one
h.cmd_setup(argparse.Namespace(yes=False, verbose=False, reconfigure=False, no_tune=False))
os.environ["HOME"] = real_home
h.subprocess.run, h.subprocess.Popen = real_run, real_popen
h.capacity, h.engine_containers = real_cap, real_ec
for n, f in saved.items(): setattr(h, n, f)
# the gufo image is pulled in the background from the start (before install and downloads), not by the upgrade after them
assert calls == ["restart_offer", "agent", "update_offer", "plan_start ask=False", "docker pull ghcr.io/gufo-org/toolboxes/gufo-runtime:2",
                 "install launch=False", "prepare", "upgrade", "start plan=True", "probe=True"], calls
# upgrade chosen: pick_engine must not ask "Start <engine>?" (declining it used to exit setup); without one it does
asked, saved = [], {n: getattr(h, n) for n in ("engine_menu", "plan_start", "ask_weights", "ask_yn", "ask_route", "ask_model")}
h.engine_menu = lambda r, esc=None, start=None: "halogen"
h.ask_model = lambda e, back=False: False  # halogen loads two models now (Flash-Next, Flint): the model menu is tested below
h.ask_route = lambda esc=None, running=(): None  # the model-first menu is tested below
h.ask_weights = lambda e, back=False: False
h.plan_start = lambda e, r, ask_start=True, ask=True, **kw: asked.append(ask_start) or {"stop": [], "download": False, "ask": ask}
real_stdin, h.sys.stdin = h.sys.stdin, types.SimpleNamespace(isatty=lambda: True)
for want in (True, False):
    h.pick_engine({"engines": []}, False, on_pick=lambda e: want)
# new weights default while halogen runs: restart = a start plan that stops halogen first; declined = keep it running
h.ask_weights, h.ask_yn = (lambda e, back=False: True), (lambda q, d=False, notes=(): True)
hal = {"engines": [{"engine": "halogen", "port": 8731, "models": ["m"]}]}
assert h.pick_engine(hal, False)[1]["stop"] == ["halogen"] and asked[-1] is False
h.ask_yn = lambda q, d=False, notes=(): False
assert h.pick_engine(hal, False) == ("halogen", None)
asked.pop()
# setup (ask=False): the restart is in its list, not a question, and plan_start asks nothing either
h.ask_yn = lambda q, d=False, notes=(): (_ for _ in ()).throw(AssertionError(f"asked: {q}"))
p = h.pick_engine(hal, False, ask=False)[1]
assert p["stop"] == ["halogen"] and p["ask"] is False, p
asked.pop()
# Kyojin up with no model saved: its one model is not "a change", so setup leaves it running instead of reloading ~100 GB
had_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
os.path.exists(h.MODEL_FILE) and os.remove(h.MODEL_FILE)
h.engine_menu = lambda r, esc=None, start=None: "kyojin"
assert h.pick_engine({"engines": [{"engine": "kyojin", "port": 8092, "models": ["glm"]}]}, False, ask=False) == ("kyojin", None)
h.engine_menu = lambda r, esc=None, start=None: "halogen"
had_model is None or open(h.MODEL_FILE, "w").write(had_model)
h.sys.stdin = real_stdin
for n, f in saved.items(): setattr(h, n, f)
assert asked == [False, True], asked
# Esc in the engine menu reached from the model menu goes back to the model menu; without a model menu it is the first menu
saved = {n: getattr(h, n) for n in ("ask_route", "engine_menu", "choose_engine", "offer_recommendation", "ask_weights", "plan_start")}
seq = iter([h.ENGINE_MENU, ("gufo", None)])
h.ask_route = lambda esc=None, running=(): next(seq)
h.engine_menu = lambda r, esc=None, start=None: h.BACK if esc is h.BACK else "halogen"
assert h.choose_engine({}, None) == ("gufo", None, False)
h.ask_route = lambda esc=None, running=(): None
assert h.choose_engine({}, None) == ("halogen", None, True) and h.choose_engine({}, h.BACK) is h.BACK  # ./harness config: back to its menu
# ./harness config's engine row: the engine menu, never the model menu first
h.ask_route = lambda esc=None, running=(): (_ for _ in ()).throw(AssertionError("model menu opened"))
assert h.choose_engine({}, None, engine_first=True) == ("halogen", None, True) and h.choose_engine({}, h.BACK, engine_first=True) is h.BACK
# a start that did not happen (declined, or the box cannot run it) asks again instead of leaving the wizard
picks, plans = iter([("gufo", None, False), ("halogen", None, False)]), iter([None, {"stop": None, "download": False}])
h.choose_engine = lambda r, esc, engine_first=False, start_eng=None: next(picks)
h.offer_recommendation, h.ask_weights = (lambda e: True), (lambda e, back=False: False)
h.plan_start = lambda e, r, ask_start=True, **kw: next(plans)
real_stdin, h.sys.stdin = h.sys.stdin, types.SimpleNamespace(isatty=lambda: True)
assert h.pick_engine({"engines": []}, False) == ("halogen", {"stop": None, "download": False})
# Esc from an engine's model submenu goes back to the engine menu (cursor on it), not the first model menu;
# Esc from its weights submenu goes back to its model submenu
for n, f in saved.items(): setattr(h, n, f)  # restore the real choose_engine before testing it
saved = {n: getattr(h, n) for n in ("ask_route", "engine_menu", "offer_recommendation", "ask_model", "ask_weights", "plan_start", "has_abl")}
prev_stdin, h.sys.stdin = h.sys.stdin, types.SimpleNamespace(isatty=lambda: True)
menus, model_calls, weight_calls = [], [], []
routes = iter([h.ENGINE_MENU])
h.ask_route = lambda esc=None, running=(): next(routes, h.BACK)
h.engine_menu = lambda r, esc=None, start=None: menus.append(start) or "halogen"
h.offer_recommendation = lambda e: False
mret = iter([h.BACK, True, True])
h.ask_model = lambda e, back=False: model_calls.append(e) or next(mret)
wret = iter([h.BACK, False])
h.ask_weights = lambda e, back=False: weight_calls.append(e) or next(wret)
h.has_abl = lambda e, m: True
h.plan_start = lambda e, r, ask_start=True, **kw: {"stop": [], "download": False, "ask": ask_start}
origin = []
assert h.pick_engine({"engines": []}, False, trace=origin) == ("halogen", {"stop": [], "download": False, "ask": True})
assert menus == [None, "halogen"] and len(model_calls) == 3 and len(weight_calls) == 2 and origin == ["engine_menu"], (menus, model_calls, weight_calls, origin)
h.sys.stdin = prev_stdin
for n, f in saved.items(): setattr(h, n, f)
# ./harness config: a model row for every engine that loads several models (osmos: Inkling and DeepSeek), none for halogen
saved2 = {n: getattr(h, n) for n in ("active", "running_engines", "sidecar_up", "rollback_pins", "prune_plans", "weight_plan", "choose", "osmos_budget_row", "installed_version")}
saved_stale, h.config_menu.versions.stale = h.config_menu.versions.stale, (lambda *a, **k: [])
h.running_engines, h.sidecar_up, h.rollback_pins, h.prune_plans, h.weight_plan = (lambda: []), (lambda: False), (lambda e: {}), (lambda r: ({}, 0)), (lambda engs, live=None: [])
h.osmos_budget_row, h.installed_version = (lambda: ("x", "what x means")), (lambda e: "v1")
rows, titles = {}, {}
for e in ("osmos", "halogen", "gufo", "strata"):
    h.active, rows[e] = (lambda e=e: {"engine": e, "model": "m"}), []
    h.choose = lambda q, o, y, esc=None, notes=(), e=e, headers=(), start=None: titles.update({e: list(headers)}) or rows[e].extend(o) or esc
    h.cmd_config(None)
# grouped under title rows, and no done row: Esc or q closes
assert titles["osmos"] == ["── what runs", "── extras", "── tools"] and rows["osmos"][0] == "── what runs" and "done" not in rows["osmos"], rows["osmos"]
rows = {e: [o for o in r if o not in titles[e]] for e, r in rows.items()}
# a model without an abliterated build has no weights row (strata's saved model here is Flash-Next, which has one)
h.MODEL_FILE_SAVED = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("qwen36-q4\n")
h.active, nab = (lambda: {"engine": "strata", "model": "m"}), []
h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: nab.extend(o) or esc
h.cmd_config(None)
assert not any(o.startswith("weights") for o in nab) and any(o.startswith("weights") for o in rows["strata"]), (nab, rows["strata"])
os.remove(h.MODEL_FILE) if h.MODEL_FILE_SAVED is None else open(h.MODEL_FILE, "w").write(h.MODEL_FILE_SAVED)
model_row = lambda e: next((o for o in rows[e] if o.startswith("model ")), None)  # noqa: E731
assert model_row("osmos") and model_row("gufo") and model_row("strata") and "Flash-Next" in model_row("halogen"), rows  # halogen: Flash-Next or Flint
assert "DeepSeek" in model_row("osmos") or "Inkling" in model_row("osmos"), model_row("osmos")  # osmos's fallback is DeepSeek, not Flash-Next
assert [x.strip() for x in next(o for o in rows["gufo"] if o.startswith("engine ")).split("  ") if x.strip()][1] == "gufo v1"  # the model row names the model
assert [x.strip() for x in next(o for o in rows["halogen"] if o.startswith("engine ")).split("  ") if x.strip()][1] == "halogen v1"  # its model row names it, as gufo's does
# what runs, then extras, then upkeep; the running row has no ports (./harness status keeps them)
keys = [o.split("  ")[0] for o in rows["osmos"]]
assert keys[:3] == ["engine", "model", "running"] and "q5k-dense" in keys and keys.index("update check") < keys.index("osmos memory"), keys
assert ":8091" not in next(o for o in rows["osmos"] if o.startswith("running"))
# a change is confirmed by one line above the redrawn menu: the row's new value, without its help
import contextlib, io
h.active, picks, out = (lambda: {"engine": "halogen", "model": "m"}), [], io.StringIO()
starts = []
h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: starts.append(start) or picks.append(o) or (next(x for x in o if x.startswith("update check")) if len(picks) == 1 else esc)
with contextlib.redirect_stdout(out):
    h.cmd_config(None)
assert re.search(r"✓ update check (on|off)\n", out.getvalue()) and "never installs" not in out.getvalue(), out.getvalue()
assert starts[0] is None and starts[1].startswith("update check"), starts  # the redrawn menu keeps the cursor on the row just changed
# bench sharing toggles both ways (open("w") once emptied the file before the old value was read: always off)
seen, in_menu_during = [], []
h.jput(os.path.join(h.AGENT, "harness-share.json"), {"a": {"a": "declined"}, "b": {"a": "posted", "ver": "v1"}})
h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: in_menu_during.append(h.tui.IN_MENU) or seen.append(next(x for x in o if x.startswith("bench sharing"))) or (seen[-1] if len(seen) < 4 else esc)
with contextlib.redirect_stdout(io.StringIO()):
    h.cmd_config(None)
assert in_menu_during and all(in_menu_during) and h.tui.IN_MENU is False, (in_menu_during, h.tui.IN_MENU)
assert [s.split()[2] for s in seen] == ["ask", "off", "ask", "off"], seen
assert list(h.jget(os.path.join(h.AGENT, "harness-share.json"))) == ["b"]  # back to ask forgot the no, kept the post
# stale CLI tools surface an `upgrade tools` row under ── upkeep only when present
h.config_menu.versions.stale = lambda *a, **k: [("serena-agent", "1.7.0", "2.1.0", "uv tool upgrade serena-agent")]
stale_rows, stale_hdrs = [], []
h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: stale_hdrs.extend(headers) or stale_rows.extend(o) or esc
h.cmd_config(None)
assert "── upkeep" in stale_hdrs and any("upgrade tools" in r and "serena-agent 1.7.0 → 2.1.0" in r for r in stale_rows), (stale_hdrs, stale_rows)
h.config_menu.versions.stale = saved_stale
for n, f in saved2.items(): setattr(h, n, f)
h.sys.stdin = real_stdin
for n, f in saved.items(): setattr(h, n, f)

# model-first routes: the best engine this box can run, first usable wins (on a Strix Halo: CI runners have no GPU)
real_hw_cap, h._hw.capacity = h._hw.capacity, lambda: {"gpu_name": "Strix Halo", "vram_gb": 0, "fast_gb": 121, "disk_free_gb": 500}
R = h.PROFILES["routes"]
npu, plain = {"npu": True, "ram_gb": 121}, {"npu": False, "ram_gb": 121}
assert h.best_engine(R["flash-next"], npu)["engine"] == "halogen" and h.best_engine(R["flash-next"], plain)["engine"] == "gufo"
assert h.best_engine(R["flash-next"], {"npu": True, "ram_gb": 64})["engine"] == "gufo"  # halogen needs halogen_min_ram_gb
assert "ciru" in [e["engine"] for e in h._hw.runnable(R["qwen4"], {"npu": False, "ram_gb": 60})]
assert "ciru" not in [e["engine"] for e in h._hw.runnable(R["qwen4"], {"npu": False, "ram_gb": 32})]
assert "osmos" not in [e["engine"] for e in R["flash-next"]["engines"]]  # deprecated in libosmos v0.34.3
ky_fn = next(e for e in R["flash-next"]["engines"] if e["engine"] == "kyojin")
assert ky_fn["min_ram_gb"] == 110 and not h.best_engine({"engines": [ky_fn]}, {"npu": False, "ram_gb": 64})
assert h.best_engine(R["qwen38-27b"], npu)["engine"] == "gufo" and h.best_engine(R["deepseek-1214"], plain)["engine"] == "osmos"
assert "gufo" in [e["engine"] for e in R["deepseek-1214"]["engines"]] and "strata" in [e["engine"] for e in R["deepseek-1214"]["engines"]]
assert [e["engine"] for e in R["inkling2"]["engines"]] == ["ciru", "osmos", "strata", "gufo", "maya", "halogen"] and h.best_engine(R["inkling2"], plain)["engine"] == "ciru"  # measured here: CIRU 95.6 t/s, osmos 45-47, Strata 36.4
assert all(e["engine"] in h.PROFILES["engines"] for r in R.values() if isinstance(r, dict) for e in r.get("engines", []))
# measured here beats route order: CIRU's 114.5 t/s outranks halogen's 110.5, an unmeasured engine never wins over a measured one
saved_m, h.measured = h.measured, lambda e, m: {"ciru": ("stock", {"decode_tps": 114.5}), "halogen": ("stock", {"decode_tps": 110.5})}.get(e)
assert h.best_engine(R["qwen4"], npu)["engine"] == "ciru" and h.best_engine(R["flash-next"], plain)["engine"] == "gufo"
h.measured = saved_m
h._hw.capacity = real_hw_cap
assert h.speed_num("~27.4-36.8 t/s") == 27.4 and h.speed_num("") == 0
# prefill: the first figure of a why, k-rounded; none named -> blank
assert [h.published_pp(w) for w in ("65 t/s decode, ~1,500 t/s prefill", "1,811 / 1,667 / 1,486 t/s prefill at 4K", "2,117 t/s pp512", "863 t/s prefill", "~59 t/s decode", "506.9 t/s prefill")] == ["~1.5k pp", "~1.8k pp", "~2.1k pp", "~863 pp", "", "~507 pp"]
# CIRU's Qwen4 runs on hrx-loom: its version, not the Inkling runtime's tag
saved_m, h.engine_model = h.engine_model, lambda e, *a: "qwen4-q4"
assert re.fullmatch(r"hrx-loom v\d+\.\d+\.\d+", h.installed_version("ciru")), h.installed_version("ciru")
h.engine_model = saved_m
# measured here first, then reported: an unmeasured number never outranks a measured one (routes _doc)
for k, r in R.items():
    if isinstance(r, dict):
        rep = ["reported" in e["why"] for e in r["engines"]]
        assert rep == sorted(rep), (k, rep)
# ask_route saves the model answer, keeps a saved quant of the same family, and offers "pick an engine" as the way out
saved = {n: getattr(h, n) for n in ("capacity", "hardware", "choose")}
h.capacity, h.hardware = (lambda: {"gpu_name": "Strix Halo"}), (lambda: plain)
real_stdin, h.sys.stdin = h.sys.stdin, types.SimpleNamespace(isatty=lambda: True)
routes_seen, saved_fits = [], h.fits
first = lambda q, o, y, esc=None, notes=(), **kw: routes_seen.extend(o) or (next(x for x in o if "27B" in x) if q.startswith("Which model") else o[0])
h.choose = first
assert h.ask_route() == ("gufo", "qwen38-27b") and h.model_pref() == "qwen38-27b"
# the 27B route asks its quant (Q4 / Q8 are their own catalog ids), saved answer first
h.choose = lambda q, o, y, esc=None, notes=(), **kw: routes_seen.extend(o) or next(x for x in o if ("Q8" in x if "Which Qwen3.8-27B" in q else "27B" in x))
assert h.ask_route() == ("gufo", "qwen38-27b-q8") and h.model_pref() == "qwen38-27b-q8"
h.choose = lambda q, o, y, esc=None, notes=(), **kw: o[0]
assert h.ask_variant("qwen38-27b", "gufo") == "qwen38-27b-q8"  # saved one listed first
open(h.MODEL_FILE, "w").write("hy4-flash-sq64\n")  # Strata's variant saved, then Hy4-Flash picked for maya: maya's own id is saved
assert h.ask_variant("hy4-flash", "maya") == "hy4-flash" and h.model_pref() == "hy4-flash"
open(h.MODEL_FILE, "w").write("hy4-flash-sq96\n")  # Strata's route names SQ-64: a saved SQ-96 is listed (first), not overwritten
assert h.ask_variant("hy4-flash-sq64", "strata") == "hy4-flash-sq96" and h.model_pref() == "hy4-flash-sq96"
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")
# the model menu: a row per model (download and RAM span its quants), then that model's quants; Esc there goes back to the models
asked = []
def pick_q8(q, o, y, esc=None, notes=(), start=None):
    asked.append((q, o))
    if q.startswith("Which model"):
        return next(x for x in o if x.startswith("Qwen3.6"))
    return h.BACK if len(asked) == 2 else next(x for x in o if x.startswith("Q8_0"))
h.choose = pick_q8
assert h.ask_model("strata") is True and h.model_pref() == "qwen36-q8", asked
models = asked[0][1]
assert len(models) == 10 and not any("UD-Q" in r for r in models), models  # Flash-Next, Qwen4, Qwen3.6, Ornith, Inkling, DeepSeek-V4.1-1214, Hy4-Flash, Mistral 5 Nano, Muse-Glimmer-1.5-30B, Ling-3.2-air: one row each
assert "~13-40 GB" in next(r for r in models if r.startswith("Qwen4")), models
assert "~82 GB" in next(r for r in models if r.startswith("Ling-3.2-air")), models
assert "~29-50 GB" in next(r for r in models if r.startswith("Mistral 5 Nano")), models
assert "~14-18 GB" in next(r for r in models if r.startswith("Muse-Glimmer-1.5-30B")), models
assert "~208-241 GB" in next(r for r in models if r.startswith("DeepSeek-V4.1-1214")), models
assert h.catalog_id("nemochonk-ultra") == "mistral-5-nano" and h.catalog_id("nemochonk-compact") == "mistral-5-nano-compact"
for suf in ("iq3_s", "iq3_xxs", "iq2_s", "iq2_xs", "iq2_xxs"):
    assert h.catalog_id(f"nemochonk-gsq-rco-{suf}") == f"mistral-5-nano-{suf}"
assert h.catalog_id("glimmer-gsq-rco-iq3_s") == "muse-glimmer-1.5" and h.catalog_id("glimmer-gsq-rco-iq2_xs") == "muse-glimmer-1.5-iq2_xs"
assert h.catalog_id("glimmer-ud-q4_k_xl") == "muse-glimmer-1.5-q4" and h.catalog_id("muse-glimmer") == "muse-glimmer-1.5"
assert h.catalog_id("deepseek-v4.1-flash-gsq-rco-iq1_s") == "deepseek-1214-strata"
assert h.catalog_id("deepseek-v4.1-flash-gsq-rco-iq1_m") == "deepseek-1214-strata-iq1_m"
assert h.catalog_id("deepseek-v4.1-flash-gsq-rco-iq2_xxs") == "deepseek-1214-strata-iq2_xxs"
# one catalog entry, two minimums: Strata's IQ3_S fits 16 GB, osmos's pack needs 32
_fit = lambda e, gb: h._hw.model_fits(e, "muse-glimmer-1.5", {"ram_gb": gb, "gpu": "amd"}, {"gpu_name": "Strix Halo", "vram_gb": 0})  # noqa: E731
assert _fit("osmos", 16) == (False, 32) and _fit("osmos", 32) == (True, 32) and _fit("strata", 16) == (True, 16)
assert "~24-39 GB" in next(r for r in models if r.startswith("Qwen3.6")), models
assert [q for q, _ in asked] == ["Which model for strata?", "Which Qwen3.6-35B-A3B for strata?"] * 2, asked
# CIRU's Qwen4 quant menu names its own build (MASTERCLASS), not the shared catalog quant (UD-Q4_K_XL)
asked.clear()
def pick_ciru(q, o, y, esc=None, notes=(), start=None):
    asked.append((q, o))
    if q.startswith("Which model"):
        return next(x for x in o if x.startswith("Qwen4"))
    return next(x for x in o if x.startswith("Ciru MASTERCLASS"))
h.choose = pick_ciru
assert h.ask_model("ciru") is True and h.model_pref() == "qwen4-q4", asked
q4_q, q4_rows = asked[-1]
assert q4_q == "Which Qwen4-35B-A3B for CIRU?" and any(r.startswith("Ciru MASTERCLASS") for r in q4_rows) and not any(r.startswith("UD-Q4_K_XL") for r in q4_rows), q4_rows
# a one-quant model (Ornith) skips the quant question
asked.clear()
h.choose = lambda q, o, y, esc=None, notes=(), start=None: asked.append(q) or next(x for x in o if x.startswith("Ornith"))
assert h.ask_model("strata") is True and h.model_pref() == "ornith-q4" and len(asked) == 1, asked
h.choose = first
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if "Flash-Next" in x)
# an engine that runs its own catalog id for a route (gufo's DeepSeek-1214 pack) saves that id
ds_gufo = next(e for e in R["deepseek-1214"]["engines"] if e["engine"] == "gufo")
ds_engines, R["deepseek-1214"]["engines"] = R["deepseek-1214"]["engines"], [ds_gufo]
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if "DeepSeek-V4.1-1214" in x) if q.startswith("Which model") else o[0]
assert h.ask_route() == ("gufo", "deepseek-1214-gufo") and h.model_pref() == "deepseek-1214-gufo"
R["deepseek-1214"]["engines"] = ds_engines
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if "Flash-Next" in x)
h.hardware = lambda: {"npu": False, "ram_gb": 100}
assert h.ask_route() == ("gufo", "flash-next") and h.model_pref() == "flash-next"
open(h.MODEL_FILE, "w").write("flash-next\n")
assert h.ask_route() == ("gufo", "flash-next") and h.model_pref() == "flash-next"
open(h.MODEL_FILE, "w").write("flash-next-iq3_s\n")
assert h.ask_route() == ("gufo", "flash-next") and h.model_pref() == "flash-next-iq3_s"
h.hardware = lambda: plain
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if x.startswith("DeepSeek-V4.1-Flash "))
# 1017 runs on Maya (osmos dropped osmos-evo in v0.34.3), and 1214 picks between evo-s and evo on osmos without colliding
assert h.ask_route() == ("maya", "deepseek") and h.model_pref() == "deepseek"
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if ("evo-s" in x if "1214" in q else x.startswith("DeepSeek-V4.1-1214")))
assert h.ask_route() == ("osmos", "deepseek-1214-s") and h.model_pref() == "deepseek-1214-s" and h.osmos_own()
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if (x.startswith("evo ") if "1214" in q else x.startswith("DeepSeek-V4.1-1214")))
assert h.ask_route() == ("osmos", "deepseek-1214") and h.model_pref() == "deepseek-1214" and h.osmos_own()
# with deepseek-1214 saved, picking the 1017 route still switches back to deepseek (no prefix collision)
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if x.startswith("DeepSeek-V4.1-Flash "))
assert h.ask_route() == ("maya", "deepseek") and h.model_pref() == "deepseek"
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if "Inkling" in x)
assert h.ask_route() == ("ciru", "inkling2-mini") and h.osmos_own()  # CIRU first; osmos would serve the same answer
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if x.startswith("Pick an engine"))
assert h.ask_route() is h.ENGINE_MENU
# Pick an engine instead at top, then ── models header, then one row per model (current/recommended first, on disk, then fastest-first)
order, hdrs_seen, starts_seen = [], [], []
h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None, **kw: order.extend(o) or hdrs_seen.extend(headers) or starts_seen.append(start) or h.BACK
h.ask_route(h.BACK)
assert order[0] == "Pick an engine instead" and order[1] == "── models" and "── models" in hdrs_seen and h.common.TOOLS_TITLE in hdrs_seen, (order[:3], hdrs_seen)
q4 = [o for o in order if o.startswith("Qwen4")]
assert len(q4) == 1 and "CIRU" in q4[0] and "halogen" not in q4[0], q4  # one row per model, best engine (halogen needs NPU)
assert order[2].startswith("Qwen3.8-Flash-Next") and "recommended" in order[2] and starts_seen[-1] == order[2], (order[2], starts_seen[-1])
# active profile's real model beats a drifted harness-model (no false "current" on CIRU's Inkling fallback)
saved_act_m, h.active = h.active, (lambda: {"engine": "ciru", "model": "Qwen4-35B-A3B-Ciru-MASTERCLASS"})
open(h.MODEL_FILE, "w").write("mistral-5-nano\n")
order.clear(); starts_seen.clear()
h.ask_route(h.BACK)
assert order[2].startswith("Qwen4-35B-A3B") and "current" in order[2] and starts_seen[-1] == order[2], (order[2:5], starts_seen[-1])
assert not any(o.startswith("Inkling 2 Mini") and "current" in o for o in order), order
h.active = saved_act_m
# under 128 GB the Inkling row is the recommendation (at top), and too-big models are collapsed
h.hardware = lambda: {"npu": False, "ram_gb": 64}
order.clear()
h.ask_route(h.BACK)
assert order[2].startswith("Inkling 2 Mini") and "recommended" in order[2] and any("CIRU" in o for o in order if o.startswith("Qwen4")), order  # 64 GB fits CIRU Qwen4 via vision-dflash-64gb
assert any(o.startswith("Too big for this machine") for o in order), order
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(o for o in o if "recommended" in o)
assert h.ask_route() == ("ciru", "inkling2-mini")
h.hardware = lambda: plain
# Esc in the quant menu returns to the model menu, not out of it
asked_q = []
h.choose = lambda q, o, y, esc=None, notes=(), **kw: asked_q.append(q) or (h.BACK if q.startswith("Which Qwen3.8-27B") and len(asked_q) == 2 else next(x for x in o if ("Q8" in x if "Which Qwen3.8-27B" in q else "27B" in x)))
assert h.ask_route() == ("gufo", "qwen38-27b-q8") and [q.split("?")[0] for q in asked_q] == ["Which model do you want to run", "Which Qwen3.8-27B for gufo"] * 2, asked_q
# gum cuts a label at the window edge and a too-wide one drops the menu to numbers: rows fit 80 columns, detail goes in notes
# (the first row's "recommended" tag is dropped by ask_route when it does not fit)
first_model_slice = routes_seen[routes_seen.index("── models") + 1:routes_seen.index(h.common.TOOLS_TITLE)]
assert sum(bool(re.search(r"  recommended(, on disk)?$", o)) for o in first_model_slice) == 1, first_model_slice
bare = [re.sub(r"\s+(current|recommended|on disk)(, (current|recommended|on disk))*$", "", o) for o in routes_seen]  # tags move to the note when a row does not fit
assert all(len(o) + 2 <= 80 for o in bare), [o for o in bare if len(o) + 2 > 80]
# model menus: one row per model in aligned columns, this engine's tag only, 80 columns whichever row is current
# (in an 80-column window the current tag moves to a note, as the route menu's recommended one does)
real_fits, h.fits = h.fits, lambda o: all(len(x) + 2 <= 80 for x in o)
for e in ("strata", "gufo", "osmos", "llamacpp", "ciru"):
    ids = [m for m in h.catalog() if e in h.catalog()[m]["engines"]]
    for c in ids:
        rows, notes = h.model_rows(ids, e, c)
        tagged = sum(r.endswith("current") for r in rows)
        assert all(len(r) + 2 <= 80 for r in rows) and (tagged == 1 or tagged == 0 and notes[0].startswith("first = current")), (rows, notes)
# CIRU "on disk (v6.1)" widens col 1: in an 80-column window it trims back to "on disk" instead of overflowing
_mc = os.path.join(os.environ["CIRU_MODELS"], "Qwen4-35B-A3B-Ciru-MASTERCLASS")
os.makedirs(_mc, exist_ok=True)
open(os.path.join(_mc, "README.md"), "w").write("# Qwen4 MASTERCLASS v6.1\n")
_real_hw = h._hw.has_weights
h._hw.has_weights = lambda eng, m: eng == "ciru" and m == "qwen4-q4"
try:
    _ciru_ids = [m for m in h.catalog() if "ciru" in h.catalog()[m]["engines"]]
    _crows, _ = h.model_rows(_ciru_ids, "ciru", "qwen4-q4")
    assert all(len(r) + 2 <= 80 for r in _crows), _crows
finally:
    h._hw.has_weights = _real_hw
    shutil.rmtree(_mc, ignore_errors=True)
h.fits = real_fits
ink = lambda e: next(r for r in h.model_rows(["inkling2-mini"], e, "")[0])  # noqa: E731
assert "text, 128K" in ink("strata") and "RAM" in ink("strata") and "vision" in ink("osmos") and "RAM" not in ink("osmos")
assert not any("t/s" in t for m in h.catalog().values() for t in m.get("tags", {}).values())
assert h.model_speed("ciru", "qwen4-ultra") == "~77.7 t/s"
q4_rows, q4_notes = h.model_rows(["qwen4-q4", "qwen4-ultra"], "ciru", "qwen4-q4",
                                 lambda m: h.engine_model_label("ciru", m).partition(", ")[2] or h.engine_model_label("ciru", m))
assert all(r.count("t/s") == 1 for r in q4_rows) and any("~ = published" in n for n in q4_notes), (q4_rows, q4_notes)
assert h.quant_of("qwen38-27b-q8") == "UD-Q8_K_XL" and h.quant_of("nope") == ""
h.fits = lambda o: all(len(x) + 2 <= 80 for x in o)  # an 80-column window: the rows fit with their tags
h.choose = lambda q, o, y, esc=None, notes=(), **kw: routes_seen.append((q, o, notes)) or h.BACK
assert h.ask_route(h.BACK) is h.BACK and any(o.endswith("recommended") for o in routes_seen[-1][1]), routes_seen[-1]
h.fits = lambda o: all(len(x) + 2 <= 60 for x in o)  # a narrower one: the tags move to the note
assert h.ask_route(h.BACK) is h.BACK and "recommended = Qwen3.8-Flash-Next" in routes_seen[-1][2][0] and not any("recommended" in o for o in routes_seen[-1][1])
# the model you run stays on your engine (Inkling on Strata, though CIRU is first for it), tagged current, the faster one named
saved_active, h.active, h.MODEL_FILE_SAVED = h.active, (lambda: {"engine": "strata"}), open(h.MODEL_FILE).read()
open(h.MODEL_FILE, "w").write("inkling2-mini\n")
h.ask_route(h.BACK)
ink = next(o for o in routes_seen[-1][1] if o.startswith("Inkling"))
assert "strata" in ink and "current = Inkling 2 Mini" in routes_seen[-1][2][0] and any("stays on strata" in n and "CIRU" in n for n in routes_seen[-1][2]), routes_seen[-1]  # narrow window: the tag is in the note
# the text rule: the question is one line, at most 3 notes under it
assert all(len(q) <= 78 and len(n) <= 3 for q, _, n in routes_seen[-2:]), routes_seen[-2:]
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if x.startswith("Inkling"))
assert h.ask_route() == ("strata", "inkling2-mini")
h.active = saved_active
open(h.MODEL_FILE, "w").write(h.MODEL_FILE_SAVED)
h.fits = saved_fits
# Strix Halo routes Mistral 5 Nano (NemoChonk) to osmos; desktop GPU (RTX 4090) routes it to Maya
h.choose = lambda q, o, y, esc=None, notes=(), **kw: next(x for x in o if x.startswith("Mistral 5 Nano"))
assert h.ask_route() == ("osmos", "mistral-5-nano")
h.hardware = lambda: {"gpu": "nvidia", "npu": False, "ram_gb": 64}
h.capacity = lambda: {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24, "fast_gb": 24, "disk_free_gb": 500}
assert h.ask_route() == ("maya", "mistral-5-nano")
# no GPU / no fitting routes -> falls back to None (engine menu)
h.hardware = lambda: {"gpu": "none", "npu": False, "ram_gb": 4}
h.capacity = lambda: {"gpu_name": "", "vram_gb": 0, "fast_gb": 0, "disk_free_gb": 500}
# strata has no min_ram_gb on some routes, so keep cpu-only test focused on hw_summary/hw_class
assert h._hw.hw_class({"gpu": "nvidia", "npu": False, "ram_gb": 64}, {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24}) == "desktop GPU"
assert h._hw.hw_class({"gpu": "amd", "npu": True, "ram_gb": 128}, {"gpu_name": "Strix Halo"}) == "Strix Halo"
assert "RTX 4090 · 24 GB VRAM · 64 GB RAM" in h._hw.hw_summary({"gpu": "nvidia", "npu": False, "ram_gb": 64}, {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24})
assert "Strix Halo · 128 GB unified · NPU" == h._hw.hw_summary({"gpu": "amd", "npu": True, "ram_gb": 128}, {"gpu_name": "Strix Halo"})
h.sys.stdin = real_stdin
for n, f in saved.items(): setattr(h, n, f)
os.remove(h.MODEL_FILE)

# gufo abliterated: weights present but no shared MTP head -> the sidecar download is still owed
root = tempfile.mkdtemp(); os.makedirs(f"{root}/orca"); open(f"{root}/orca/w.gguf", "w").close()
real_wf, h.weights_file = h.weights_file, lambda e: f"{root}/orca/w.gguf"
assert h.weights_download_gb("gufo") == 5 and h.weights_download_gb("halogen") == 0
open(f"{root}/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf", "w").close()
assert h.weights_download_gb("gufo") == 0
h.weights_file = lambda e: f"{root}/none.gguf"
assert h.weights_download_gb("gufo") == 112
# osmos: libosmos's installer reuses or fetches its own patch; the harness used to ask and then run a script that rejects osmos
assert h.weights_download_gb("osmos") == 0
h.weights_file = real_wf
# strata missing: plan_start asks to install it, prepare_start runs install-strata.sh before the start
saved = {n: getattr(h, n) for n in ("strata_installed", "ask_yn", "heap_holder")}
h.strata_installed, h.ask_yn, h.heap_holder = (lambda: False), (lambda q, d=False, notes=(): True), (lambda r: None)
h.stock_ready = lambda *a: True  # the stock GGUF is on disk (this box's real state must not decide the test)
plan = h.plan_start("strata", {})
assert plan["install"] == "strata" and not plan.get("stock"), plan
ran, real_run = [], h.subprocess.run
h.subprocess.run = lambda a, **k: ran.append(os.path.basename(a[1])) or types.SimpleNamespace(returncode=0)
assert h.prepare_start(plan, {}) and ran == ["install-strata.sh"] and "install" not in plan
h.subprocess.run = real_run
# abliterated Strata runs gufo's shards: when they are missing the plan downloads them first (before the install), declining stops it
saved_w = {n: getattr(h, n) for n in ("weights_pref", "weights_file")}
h.weights_pref, h.weights_file = (lambda: "abliterated"), (lambda e: "/nonexistent/orca.gguf")
plan = h.plan_start("strata", {})
assert plan["install"] == "strata" and plan["weights"] == "gufo" and plan["weights_gb"] == 112, plan
ran = []
h.subprocess.run = lambda a, **k: ran.append(os.path.basename(a[1])) or types.SimpleNamespace(returncode=0)
assert h.prepare_start(plan, {}) and ran == ["download-abliterated.sh", "install-strata.sh"], ran
h.subprocess.run = real_run
h.ask_yn = lambda q, d=False, notes=(): "orca-uncensored" not in q
assert h.plan_start("strata", {}) is None
h.ask_yn = lambda q, d=False, notes=(): True
old_si = h.strata_installed
h.strata_installed = lambda: True
plan = h.plan_start("strata", {})
assert "install" not in plan and plan["weights"] == "gufo" and plan["weights_gb"] == 112, plan
h.strata_installed = old_si
for n, f in saved_w.items(): setattr(h, n, f)
# stock weights missing: gufo and Strata both download the one shared UD-Q4_K_XL first (before any Strata install); declining stops it
h.stock_ready = lambda *a: False
plan = h.plan_start("gufo", {})
assert plan["stock"] == "UD-Q4_K_XL" and "install" not in plan, plan
plan = h.plan_start("strata", {})
assert plan["stock"] == "UD-Q4_K_XL" and plan["install"] == "strata", plan
ran = []
h.subprocess.run = lambda a, **k: ran.append(os.path.basename(a[1])) or types.SimpleNamespace(returncode=0)
assert h.prepare_start(plan, {}) and ran == ["download-stock.sh", "install-strata.sh"], ran
h.subprocess.run = real_run
h.ask_yn = lambda q, d=False, notes=(): "UD-Q4_K_XL" not in q
assert h.plan_start("gufo", {}) is None
h.ask_yn = lambda q, d=False, notes=(): True
h.stock_ready = lambda *a: True
assert not h.plan_start("gufo", {}).get("stock")
for n, f in saved.items(): setattr(h, n, f)
assert h.heap_holder({"strata": 1}) == ["strata"] and "tabbyapi" not in h.PROFILES["engines"]
# an NVIDIA box lists strata first and hides the gfx1151-only engines; the saved current one (llamacpp) stays
real_hw, real_choose, real_cap = h.hardware, h.choose, h.capacity
h.hardware = lambda: {"cpus": 8, "ram_gb": 64, "gpu": "nvidia", "npu": False}
h.capacity = lambda: {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24, "fast_gb": 24, "disk_free_gb": 500}
seen = []
h.choose = lambda q, opts, yes, esc=None, notes=(), headers=(), **kw: seen.extend(opts) or next(o for o in opts if o not in headers)
h.engine_menu({})
assert all(len(o) + 2 <= 80 for o in seen), [o for o in seen if len(o) + 2 > 80]
names = [o.split()[0] for o in seen]
assert not set(h.STRIX_ONLY) & set(names) and "strata" in names, names
assert any(o.startswith("Show all engines (") for o in seen), seen

# words, not marks; engines we cannot start share one row until they answer, and picking it asks which
eng_rows = [o for o in seen if not o.startswith(("── ", "Another ", "Show all ", "Hide unfit "))]
assert re.search(r"Qwen3\.6-35B-A3B +current$", eng_rows[0]) and eng_rows[1].startswith("strata"), eng_rows[:2]
assert any(o.startswith("Another server on this box (") for o in seen) and "vllm" not in names, seen
seen.clear()
h.engine_menu({"halogen": {"engine": "halogen", "port": 1, "models": ["m"]}})
assert "halogen" in [o.split()[0] for o in seen], seen  # running: still listed
# clicking 'Show all engines' expands the hidden Strix Halo engines
seen.clear()
seq = iter([True, False])
def pick_show_all(q, opts, yes, esc=None, notes=(), headers=(), **kw):
    seen.append(opts)
    return next(o for o in opts if o.startswith("Show all")) if next(seq) else h.BACK
h.choose = pick_show_all
assert h.engine_menu({}, h.BACK) is h.BACK and any("Strix Halo only" in o for o in seen[-1]), seen[-1]
seen.clear()
h.choose = lambda q, opts, yes, esc=None, notes=(), headers=(), **kw: seen.append((q, notes)) or next((o for o in opts if o.startswith(("Another", "vllm on"))), next(o for o in opts if o not in headers))
assert h.engine_menu({}) == "vllm" and seen[1][0].startswith("Which server will you run?")
h.choose = lambda q, opts, yes, esc=None, notes=(), headers=(), **kw: seen.append(opts) or h.BACK
h.engine_menu({"vllm": {"engine": "vllm", "port": 8000, "models": ["some-model"]}}, h.BACK)
assert any(o.startswith("vllm") and re.search(r"some-model +running$", o) for o in seen[-1]) and "vllm" not in seen[-1][-1], seen[-1]  # the served model in its column
h.hardware, h.choose, h.capacity = real_hw, real_choose, real_cap
# Strata keys its repacked dense weights by model name, so a start on the other weights answer must be refused, not run on the wrong pack
sd = tempfile.mkdtemp()
for f in ("setup.py", "update.sh"): open(f"{sd}/{f}", "w").close()
open(f"{sd}/run-unsloth-ud-q4_k_xl.sh", "w").write("#!/bin/sh\necho started\n")
strata = os.path.join(os.path.dirname(__file__), "..", "server", "start-strata.sh")
def srun(w, *a):
    return subprocess.run(["bash", strata, *a], capture_output=True, text=True, env=dict(os.environ, STRATA_DIR=sd, STRATA_WEIGHTS=w))
assert srun("abliterated", "--print-run").stdout.strip().endswith("run-unsloth-ud-q4_k_xl.sh")  # installs older than the marker were abliterated
assert srun("stock", "--print-run").stdout.strip() == ""
r = srun("stock"); assert r.returncode == 1 and "built from the abliterated weights" in r.stderr, r
open(f"{sd}/.harness-weights", "w").write("stock\n")
assert srun("stock", "--print-run").stdout.strip().endswith("run-unsloth-ud-q4_k_xl.sh") and srun("abliterated", "--print-run").stdout.strip() == ""
assert srun("stock").returncode == 0 and srun("abliterated").returncode == 1
# hardware -> engine/quant/context. The measured Strix Halo 124 GB box gets halogen; the rest is the table's arithmetic
R = h.PROFILES["recommend"]
rec = lambda gpu, ram, fast, vram=0, npu=False, name="Strix Halo": h.recommend({"gpu": gpu, "ram_gb": ram, "npu": npu}, {"fast_gb": fast, "vram_gb": vram, "gpu_name": name})
r = rec("amd", 124, 124.5, npu=True)
assert r["engine"] == "halogen" and r["tested"], r
# 96 GB set aside as VRAM in the BIOS: MemTotal says ~30 GB, but the carve-out holds weights too
r = h.recommend({"gpu": "amd", "ram_gb": 30, "mem_gb": 126, "npu": True}, {"fast_gb": 124.5, "vram_gb": 96, "gpu_name": "Strix Halo"})
assert r["engine"] == "halogen", r
assert h.best_engine(h.PROFILES["routes"]["flash-next"], {"ram_gb": 30, "mem_gb": 126, "npu": True}, {"gpu_name": "Strix Halo"})["engine"] == "halogen"
r = rec("amd", 124, 124.5)          # same box without the NPU: gufo at the shipped default quant and context
assert (r["engine"], r["quant"], r["ctx"], r["tested"]) == ("gufo", "UD-Q4_K_XL", 262144, False), r
assert (rec("amd", 120, 102)["quant"], rec("amd", 120, 102)["ctx"]) == ("UD-Q3_K_XL", 262144)
assert (rec("amd", 120, 96)["quant"], rec("amd", 120, 96)["ctx"]) == ("UD-Q3_K_XL", 65536)
assert (rec("amd", 120, 92)["quant"], rec("amd", 120, 92)["ctx"]) == ("UD-IQ3_XXS", 65536)
# under 128 GB: Inkling 2 Mini on CIRU, its KV pool sized to what is left (1M / 48 GiB = CIRU's own launch, measured at ~82 GiB)
r = rec("amd", 96, 96)
assert (r["engine"], r["model"], r["ctx"], r["kv"], r["tested"]) == ("ciru", "inkling2-mini", 1048576, "48 GiB", False), r
assert h.ciru_fit({"fast_gb": 125.5}) == (1048576, 49152) and h.ciru_fit({"fast_gb": 60}) == (458752, 18432) and h.ciru_fit({"fast_gb": 49}) is None
r = rec("amd", 64, 40)              # a small GTT pool: CIRU does not fit, Strata's 19.4 GB pack does
assert (r["engine"], r["model"]) == ("strata", "inkling2-mini"), r
assert [h.gufo_ctx(q, {"fast_gb": 124.5}) for q in ("UD-Q4_K_XL", "UD-Q3_K_XL")] == [262144, 262144] and h.gufo_ctx("UD-Q3_K_XL", {"fast_gb": 96}) == 65536
assert h.gufo_ctx("UD-Q5_K_XL", {"fast_gb": 124.5}) == 65536 and h.gufo_ctx("nope", {"fast_gb": 96}) == 262144  # no fit -> smallest tier; unknown quant -> max
assert rec("amd", 30, 30)["engine"] is None and rec("amd", 64, 64)["engine"] == "ciru" and rec("none", 128, 128, name="")["engine"] is None
# every other AMD/NVIDIA box goes to Strata (gufo and CIRU are Strix Halo only): Inkling 2 Mini under 128 GB of VRAM; from 128 GB the
# biggest Flash-Next ISTA pack whose RAM need fits (Strata's rule), Qwen3.6 below that; nothing under 32 GB RAM; abliterated needs the
# Unsloth layout; nothing here is measured
nv = lambda ram, vram=24, gpu="nvidia": rec(gpu, ram, vram, vram=vram, name="RTX 4090")
r = nv(64)
assert (r["engine"], r["model"], r["tested"]) == ("strata", "inkling2-mini", False), r
assert nv(64, 128)["model"] == "flash-next-iq3_s"
assert [nv(x, 128)["model"] for x in (56, 48, 44, 40, 32)] == ["flash-next-iq3_xxs", "flash-next-iq2_xs", "flash-next-q2_0", "qwen36-q4", "qwen36-q4"]
assert nv(30)["engine"] is None and nv(30, 128)["engine"] is None and nv(64, gpu="amd")["engine"] == "strata" and rec("apple", 64, 64, name="")["engine"] is None
assert all(m in h.catalog() for m in R["strata_order"])
h.weights_pref, real_wp = (lambda: "abliterated"), h.weights_pref
assert nv(64)["model"] == "flash-next" and nv(76, 8)["engine"] is None and nv(80, 8)["engine"] == "strata"  # Strata: ~88 GB keeps every UD-Q4_K_XL expert
h.weights_pref = real_wp
# the ladder is what the gufo launcher can load: every quant resolves to <quant>/...-00001-of-<shards>, sizes feed the download
for q in R["quants"]:
    out = subprocess.run(["bash", os.path.join(os.path.dirname(__file__), "..", "server", "start-gufo-flashnext.sh"), "--print-model"], capture_output=True, text=True,
                         env=dict(os.environ, GUFO_WEIGHTS="stock", GUFO_QUANT=q["name"])).stdout.strip()
    assert re.search(rf"/{q['name']}/Qwen3\.8-Flash-Next-{q['name']}-00001-of-0000[46]\.gguf$", out), out
    assert h.quant_gb(q["name"]) == int(q["gib"]) + R["extras_gb"] + 1
assert h.quant_gb("nope") is None
# accepting the gufo pick saves the quant (the launcher reads it) and the context (start_engine passes it); a repeat does not ask again
saved = {n: getattr(h, n) for n in ("hardware", "capacity", "ask_yn", "PICK", "QUANT_FILE", "MODEL_FILE")}
h.hardware, h.capacity = (lambda: {"gpu": "amd", "ram_gb": 120, "npu": False, "cpus": 8}), (lambda: {"gpu_name": "Strix Halo", "vram_gb": 0, "fast_gb": 96, "disk_free_gb": 500})
h.PICK, h.QUANT_FILE, h.MODEL_FILE = f"{AGENT}/pick.json", f"{AGENT}/quant", f"{AGENT}/model"
asked = []
h.ask_yn = lambda q, d=False, notes=(): asked.append(q) or True
real_stdin, sys.stdin = sys.stdin, types.SimpleNamespace(isatty=lambda: True)
h.offer_recommendation("gufo")
assert open(h.QUANT_FILE).read().strip() == "UD-Q3_K_XL" and json.load(open(h.PICK)) == {"engine": "gufo", "model": "flash-next", "quant": "UD-Q3_K_XL", "ctx": 65536}, asked
assert h.saved_quant("gufo") == "UD-Q3_K_XL" and h.saved_quant("strata") == "UD-Q4_K_XL"
h.offer_recommendation("gufo"); h.offer_recommendation("strata")
assert len(asked) == 1, asked
assert h.hw_key("gufo", "m") != h.hw_key("strata", "m")
# a discrete-GPU box: accepting the Strata pick saves its model; engines that cannot load it keep Flash-Next; the model joins the tune key
h.hardware, h.capacity = (lambda: {"gpu": "nvidia", "ram_gb": 64, "npu": False, "cpus": 8}), (lambda: {"gpu_name": "RTX 4090", "vram_gb": 24, "fast_gb": 24, "disk_free_gb": 500})
k_before = h.hw_key("strata", "m")
assert h.offer_recommendation("strata") is True and h.model_pref() == "inkling2-mini" and h.engine_model("strata") == "inkling2-mini"
assert h.engine_model("halogen") == "inkling2-mini" and h.engine_model("llamacpp") == "qwen36-q4" and h.hw_key("strata", "m") != k_before and h.hw_key("gufo", "m") == h.hw_key("gufo", "m")
n_asked = len(asked); assert h.offer_recommendation("strata") is True and len(asked) == n_asked  # same answer: not asked again
sys.stdin = real_stdin
for n, f in saved.items(): setattr(h, n, f)
# another model than Flash-Next: Strata installs it through its own setup (no stock/abliterated downloads); gufo's 27B fetches its own files
saved = {n: getattr(h, n) for n in ("MODEL_FILE", "strata_installed", "ask_yn", "heap_holder", "stock_ready", "g27_ready")}
h.MODEL_FILE = f"{AGENT}/model2"
h.strata_installed, h.heap_holder, h.stock_ready = (lambda: False), (lambda r: None), (lambda *a: False)
asked = []
h.ask_yn = lambda q, d=False, notes=(): asked.append(q) or True
open(h.MODEL_FILE, "w").write("qwen36-q4\n")
plan = h.plan_start("strata", {})
assert plan["install"] == "strata" and not plan.get("stock") and not plan.get("weights") and "Qwen3.6-35B-A3B" in asked[0] and "~24 GB" in asked[0], (plan, asked)
ran = []
h.subprocess.run = lambda a, **k: ran.append(os.path.basename(a[1])) or types.SimpleNamespace(returncode=0, stdout="30")
assert h.prepare_start(plan, {}) and ran == ["install-strata.sh"], ran
open(h.MODEL_FILE, "w").write("qwen38-27b\n")
h.g27_ready = lambda m="qwen38-27b": False
plan = h.plan_start("gufo", {})
assert plan["g27"] == "qwen38-27b" and not plan.get("stock") and not plan.get("weights"), plan
ran = []
assert h.prepare_start(plan, {}) and ran == ["download-qwen38-27b.sh"], ran
open(h.MODEL_FILE, "w").write("qwen38-27b-q8\n")
plan = h.plan_start("gufo", {})
# the question says what is still missing (the script's --print-gb), not the fresh-install size
assert plan["g27"] == "qwen38-27b-q8" and "UD-Q8_K_XL" in asked[-2] and "~30 GB of 34" in asked[-2] and plan["g27_gb"] == 30, (plan, asked)
envs = []
h.subprocess.run = lambda a, **k: envs.append(k.get("env", {}).get("GUFO_FAMILY")) or types.SimpleNamespace(returncode=0)
assert h.prepare_start(plan, {}) and envs == ["qwen38-27b-q8"], envs
open(h.MODEL_FILE, "w").write("qwen38-27b\n")
h.subprocess.run = real_run
h.g27_ready = lambda m="qwen38-27b": True
assert not h.plan_start("gufo", {}).get("g27")
assert h.plan_start("strata", {})["stock"] == "UD-Q4_K_XL"  # 27B is gufo's: Strata falls back to Flash-Next
# Inkling 2 Mini on osmos: a pack not laid out yet (--check fails) is fetched by libosmos's installer (start-osmos.sh --install)
open(h.MODEL_FILE, "w").write("inkling2-mini\n")
ran = []
h.subprocess.run = lambda a, **k: ran.append(a[1:]) or types.SimpleNamespace(returncode=int(a[-1] == "--check"), stdout="stock")
plan = h.plan_start("osmos", {})
assert plan["osmos_pack"] and "Inkling 2 Mini pack" in asked[-2] and "~20 GB" in asked[-2] and not plan.get("stock"), (plan, asked)
assert h.prepare_start(plan, {}) and ran[-1][-1] == "--install" and ran[-1][0].endswith("start-osmos.sh"), ran
h.subprocess.run = lambda a, **k: types.SimpleNamespace(returncode=0, stdout="stock")
assert not h.plan_start("osmos", {}).get("osmos_pack")  # laid out already
# a gufo model newer than the pin: refused, unless the upgrade the user just accepted reaches it (the wizard used to refuse then too);
# Inkling's check and install then use that upgrade's image, the pinned one cannot list or install it
real_have, h.upkeep.engine_have = h.upkeep.engine_have, lambda e: "0.32.0"
for mid, need in (("qwen4-q4", "0.40.0"), ("inkling2-mini", "0.37.0")):
    open(h.MODEL_FILE, "w").write(mid + "\n")
    envs = []
    h.subprocess.run = lambda a, **k: envs.append((a[-1], (k.get("env") or {}).get("GUFO_IMAGE"))) or types.SimpleNamespace(returncode=int(a[-1] == "--check"))
    assert h.plan_start("gufo", {}) is None and h.plan_start("gufo", {}, upgrade="gufo v0.32.0 → v0.36.0") is None and not envs
    plan = h.plan_start("gufo", {}, upgrade=f"gufo v0.32.0 → v{need}")
    img = f"ghcr.io/gufo-org/toolboxes/gufo-runtime:{need}"
    assert plan["gufo_model"] and plan["gufo_image"] == img and envs == [("--check", img)], (plan, envs)
    said = []  # setup's numbered headers: one per part that runs, just before it runs
    assert h.prepare_start(dict(plan, stock="UD-Q4_K_XL"), {}, said.append) and envs[-2] == ("--install", img) and said == ["gufo_model", "stock"], (envs, said)
# same for osmos: Qwen4 needs osmos 0.25.0+, DeepSeek-V4.1-Flash-1214 needs 0.30.0+ (refused unless the accepted upgrade reaches it)
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
h.upkeep.engine_have = lambda e: "v0.22.3"
h.subprocess.run = lambda a, **k: types.SimpleNamespace(returncode=1, stdout="")
assert h.plan_start("osmos", {}) is None and h.plan_start("osmos", {}, upgrade="osmos v0.22.3 → v0.24.0") is None
assert h.plan_start("osmos", {}, upgrade="osmos v0.22.3 → v0.25.2")["osmos_pack"] == "qwen4-q4"
for d1214 in ("deepseek-1214-s", "deepseek-1214"):
    open(h.MODEL_FILE, "w").write(d1214 + "\n")
    h.upkeep.engine_have = lambda e: "v0.28.1"
    assert h.plan_start("osmos", {}) is None and h.plan_start("osmos", {}, upgrade="osmos v0.28.1 → v0.29.3") is None
    assert h.plan_start("osmos", {}, upgrade="osmos v0.28.1 → v0.30.0")["osmos_pack"] == d1214
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
# same for Strata: Qwen4 needs 0.2.26+ (fresh install with have="" allowed; old install refused unless upgrade reaches it, and sets strata_update)
h.upkeep.engine_have = lambda e: ""
assert h.plan_start("strata", {})["install"] == "strata"
h.upkeep.engine_have = lambda e: "v0.2.22"
assert h.plan_start("strata", {}) is None and h.plan_start("strata", {}, upgrade="Strata v0.2.22 → v0.2.25") is None
splan = h.plan_start("strata", {}, upgrade="Strata v0.2.22 → v0.2.26")
assert splan["install"] == "strata" and splan["strata_update"] is True, splan
s_envs = []
h.subprocess.run = lambda a, **k: s_envs.append((a[-2], (k.get("env") or {}).get("STRATA_UPDATE"))) or types.SimpleNamespace(returncode=0)
# qwen4_mtp=False: every --check fails in this mock (the MTP update is tested below)
assert h.prepare_start(dict(splan, qwen4_mtp=False), {}) and s_envs == [(os.path.join(h.REPO, "scripts", "install-strata.sh"), "1")], s_envs
# Qwen4's MTP-only update: asked when update-qwen4-mtp.sh --check says one is due, run with --yes after the stop
ran = []
h.subprocess.run = lambda a, **k: ran.append(a[1:]) or types.SimpleNamespace(returncode=int(a[1].endswith("update-qwen4-mtp.sh") and a[-1] == "--check"), stdout="")
plan = h.plan_start("llamacpp", {})
assert plan["qwen4_mtp"] and any("MTP draft layer" in q for q in asked), (plan, asked[-3:])
said = []
assert h.prepare_start(plan, {}, said.append) and said == ["qwen4_mtp"] and ran[-1][0].endswith("update-qwen4-mtp.sh") and ran[-1][-1] == "--yes", (said, ran)
h.subprocess.run = lambda a, **k: types.SimpleNamespace(returncode=0, stdout="")
assert not h.plan_start("llamacpp", {}).get("qwen4_mtp")  # current (or offline): nothing asked
# the draft head is part of a Qwen4 speed: tune records it, it is in the result's key, and a result with another head is neither shown nor found
real_head, h._hw._mtp = h._hw.mtp_head, {}
h._hw.mtp_head = lambda e, m: ""
k_old = h.hw_key("llamacpp", "qwen4-q4")  # the key a result had before the head was in it (the 1204 head)
h._hw.mtp_head = lambda e, m: "1207" if e in h._hw.MTP_SHARED and m == "qwen4-q4" else ""
old = {"engine": "llamacpp", "model": "qwen4-q4", "decode_tps": 58.4, "prefill_tps": 1864, "when": "2026-12-04"}
tuned_file = os.path.join(h.AGENT, "harness-tuned.json")
h.jput(tuned_file, {k_old: old})
assert h.jget(tuned_file, {}).get(h.hw_key("llamacpp", "qwen4-q4"), {}).get("decode_tps") is None and h._hw.speeds("llamacpp", "qwen4-q4") == {}  # unmeasured: the probe is offered again
real_bench, h.benchmarks.bench = h.benchmarks.bench, lambda engine, model_id, runs=5, quick=True: {"median": {"decode_code": 70.0, "prefill_8192": 2000}, "runs": 5, "spread": {"decode_code": 1.0}, "shared": False}
new = h.tune("llamacpp", "qwen4-q4")
h.benchmarks.bench = real_bench
assert new["mtp"] == "1207" and h.jget(tuned_file, {})[h.hw_key("llamacpp", "qwen4-q4")] == new, new
assert {w: v["decode_tps"] for w, v in h._hw.speeds("llamacpp", "qwen4-q4").items()} == {"stock": 70.0} and h._hw.measured("llamacpp", "qwen4-q4")[1]["decode_tps"] == 70.0
h._hw.mtp_head = lambda e, m: "1204" if e in h._hw.MTP_SHARED and m == "qwen4-q4" else ""  # a box still on the old head: the 1207 result is the stale one
assert {w: v["decode_tps"] for w, v in h._hw.speeds("llamacpp", "qwen4-q4").items()} == {"?": 58.4}
h.jput(tuned_file, {})
h._hw.mtp_head, h._hw._mtp = real_head, {}
assert h._hw.mtp_label("1207") == "MTP 12-07" and h._hw.mtp_label("") == ""
h.upkeep.engine_have = real_have
h.subprocess.run = real_run
for n, f in saved.items(): setattr(h, n, f)
# Strata launcher by model: the catalog's run script is used whatever the weights answer says, a missing one is named, an unknown model means Flash-Next
open(f"{sd}/run-iq3_s.sh", "w").write("#!/bin/sh\necho iq3\n")
open(f"{sd}/.harness-weights", "w").write("abliterated\n")
sm = lambda m, w, *a: subprocess.run(["bash", strata, *a], capture_output=True, text=True, env=dict(os.environ, STRATA_DIR=sd, STRATA_WEIGHTS=w, STRATA_MODEL=m))
assert sm("flash-next-iq3_s", "stock", "--print-run").stdout.strip().endswith("run-iq3_s.sh") and "iq3" in sm("flash-next-iq3_s", "stock").stdout
r = sm("qwen36-q4", "stock", "--print-run"); assert r.stdout.strip() == "", r
r = sm("qwen36-q4", "stock"); assert r.returncode == 1 and "run-qwen36-ud-q4_k_xl.sh" in r.stderr, r
assert sm("qwen38-27b", "abliterated", "--print-run").stdout.strip().endswith("run-unsloth-ud-q4_k_xl.sh")
r = sm("inkling2-mini", "stock", "--print-run"); assert r.stdout.strip() == "", r  # Inkling on Strata needs its own run script too: none in this checkout
r = sm("inkling2-mini", "stock"); assert r.returncode == 1 and "run-inkling-2-mini-sq-20.sh" in r.stderr, r
for mid, e in h.catalog().items():
    assert ("run" in e) == ("strata" in e) and ("strata" not in e or "strata" in e["engines"]), mid
# gufo launcher: the 27B family needs its own files, and --print-model keeps meaning Flash-Next whatever the saved answer is
gl = os.path.join(os.path.dirname(__file__), "..", "server", "start-gufo-flashnext.sh")
gd = tempfile.mkdtemp(); open(f"{gd}/harness-model", "w").write("qwen38-27b\n")
ge = dict(os.environ, PI_CODING_AGENT_DIR=gd, ENGINE_DIR=f"{gd}/flash", GUFO_27B_DIR=f"{gd}/27b")
assert "/UD-Q4_K_XL/Qwen3.8-Flash-Next" in subprocess.run(["bash", gl, "--print-model"], capture_output=True, text=True, env=ge).stdout
assert subprocess.run(["bash", gl, "--print-model"], capture_output=True, text=True, env=dict(ge, GUFO_FAMILY="qwen38-27b")).stdout.strip() == f"{gd}/27b/Qwen3.8-27B-UD-Q4_K_XL.gguf"
assert subprocess.run(["bash", gl, "--print-model"], capture_output=True, text=True, env=dict(ge, GUFO_FAMILY="qwen38-27b-q8")).stdout.strip() == f"{gd}/27b/Qwen3.8-27B-UD-Q8_K_XL.gguf"
assert h.catalog_id("qwen3.8-27b-q8") == "qwen38-27b-q8" and h.catalog_id("qwen3.8-27b") == "qwen38-27b"  # tune results stay apart
r = subprocess.run(["bash", gl], capture_output=True, text=True, env=ge)
assert r.returncode == 1 and "download-qwen38-27b.sh" in r.stderr, r
# Inkling 2 Mini on gufo: a too-old pin is refused clearly (not a failed load); --check asks gufo's own model list;
# default 0.45.0 (or a newer GUFO_IMAGE) serves it by its installed id from GUFO_MODELS_DIR
gb = os.path.join(gd, "bin"); os.makedirs(gb)
open(f"{gb}/docker", "w").write('#!/bin/sh\ncase "$*" in *"model list --json"*) echo \'{"models": [{"id": "inkling-2-mini", "components": '
                                 '[{"install": "required", "installed": true}, {"install": "default", "installed": \'"$GUFO_TEST_DFLASH"\'}]}]}\' ;; *) echo "$@" ;; esac\n')
os.chmod(f"{gb}/docker", 0o755)
gufo_def = re.search(r"^DEFAULT_VERSION=(\S+)", open(gl).read(), re.M).group(1)
ie = dict(ge, GUFO_FAMILY="inkling2-mini", GUFO_MODELS_DIR=f"{gd}/gm", PATH=f"{gb}:{os.environ['PATH']}", GUFO_TEST_DFLASH="false")
open(f"{gd}/harness-pins", "w").write(f"BASE_GUFO_VERSION={gufo_def}\nGUFO_VERSION=0.32.0\n")
r = subprocess.run(["bash", gl], capture_output=True, text=True, env=ie)
assert r.returncode == 1 and "needs gufo 0.37.0" in r.stderr and "upgrade-gufo.sh" in r.stderr, r
os.remove(f"{gd}/harness-pins")
os.makedirs(f"{gd}/gm")
assert subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=ie).returncode == 1  # the drafter file is missing
assert subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=dict(ie, GUFO_TEST_DFLASH="true")).returncode == 0
args = subprocess.run(["bash", gl], capture_output=True, text=True, env=dict(ie, GUFO_CTX="65536")).stdout
assert f"-v {gd}/gm:/models:ro -e GUFO_MODELS_DIR=/models" in args and "-m inkling-2-mini --served-model-name inkling-2-mini" in args, args
assert "--speculative" not in args, args  # drafter comes with the installed model
# Qwen4-35B-A3B on gufo (0.40.0+): shared folder, built-in blk.40 MTP (or sidecar via GUFO_QWEN4_MTP_SIDECAR=1) + mmproj
gq4_dir = f"{gd}/qwen4"
gq4_env = dict(ge, GUFO_FAMILY="qwen4-q4", GUFO_QWEN4_DIR=gq4_dir, PATH=f"{gb}:{os.environ['PATH']}")
assert subprocess.run(["bash", gl, "--print-model"], capture_output=True, text=True, env=gq4_env).stdout.strip() == f"{gq4_dir}/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf"
os.makedirs(f"{gq4_dir}/UD-Q4_K_XL"); os.makedirs(f"{gq4_dir}/MTP")
open(f"{gq4_dir}/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "w").close()
assert subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=gq4_env).returncode == 1
open(f"{gq4_dir}/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf", "w").close()
assert subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=gq4_env).returncode == 1  # mmproj missing
open(f"{gq4_dir}/mmproj-BF16.gguf", "w").close()
open(f"{gq4_dir}/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf", "w").close()
assert subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=gq4_env).returncode == 0
open(f"{gd}/harness-pins", "w").write(f"BASE_GUFO_VERSION={gufo_def}\nGUFO_VERSION=0.38.1\n")
r = subprocess.run(["bash", gl], capture_output=True, text=True, env=gq4_env)
assert r.returncode == 1 and "needs gufo 0.40.0" in r.stderr and "upgrade-gufo.sh" in r.stderr, r
os.remove(f"{gd}/harness-pins")
gq4_args = subprocess.run(["bash", gl], capture_output=True, text=True, env=dict(gq4_env, GUFO_CTX="65536")).stdout
assert "-m /models/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf --served-model-name qwen4-q4 --speculative mtp --mmproj /models/mmproj-BF16.gguf" in gq4_args, gq4_args
# --install names every file (a list after one --include became file names and dropped the shards); the sidecar only when gufo uses it
open(f"{gb}/hf", "w").write(f'#!/bin/sh\necho "$@" >> {gd}/hf-args\n'); os.chmod(f"{gb}/hf", 0o755)
for side in ("0", "1"):
    subprocess.run(["bash", gl, "--install"], capture_output=True, env=dict(gq4_env, GUFO_QWEN4_MTP_SIDECAR=side, HF_ENDPOINT="http://127.0.0.1:9"))
hf_args = open(f"{gd}/hf-args").read().splitlines()
assert len(hf_args) == 2 and "--include" not in hf_args[0] and "UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf mmproj-BF16.gguf --revision" in hf_args[0], hf_args
assert "MTP/" not in hf_args[0] and "mmproj-BF16.gguf MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf --revision" in hf_args[1], hf_args
assert "--mtp-model /models/MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf" in subprocess.run(["bash", gl], capture_output=True, text=True, env=dict(gq4_env, GUFO_IMAGE="gufo:0.40", GUFO_CTX="65536", GUFO_QWEN4_MTP_SIDECAR="1")).stdout
# Flint 1.1 on halogen: the saved answer switches start-halogen.sh to the pinned preview image with RecursiveSI's int4 weights,
# GPU only (no NPU device, no XRT mounts), its own model id; an upgrade's HALOGEN_IMAGE_TAG is refused there
hd = tempfile.mkdtemp(); open(f"{hd}/harness-model", "w").write("flint-q4\n")
hl = os.path.join(h.REPO, "server", "start-halogen.sh")
he = dict(os.environ, PI_CODING_AGENT_DIR=hd, HALOGEN_FLINT_DIR=f"{hd}/flint-v1.1-int4", PATH=f"{gb}:{os.environ['PATH']}")
assert "0.21.0-flint-preview@sha256:51d0bc7e" in subprocess.run(["bash", hl, "--print-image"], capture_output=True, text=True, env=he).stdout
r = subprocess.run(["bash", hl, "--check"], capture_output=True, text=True, env=he)
assert r.returncode == 1 and r.stdout.strip().endswith("model-00000.safetensors"), r
os.makedirs(f"{hd}/flint-v1.1-int4")
for i in range(5):
    open(f"{hd}/flint-v1.1-int4/model-0000{i}.safetensors", "w").close()
assert subprocess.run(["bash", hl, "--check"], capture_output=True, text=True, env=he).returncode == 0
args = subprocess.run(["bash", hl], capture_output=True, text=True, env=he).stdout
assert "HALOGEN_SERVE_MODEL=flint" in args and "HALOGEN_MODEL_ID=halogen-flint" in args and f"-v {hd}/flint-v1.1-int4:/models/flint-v1.1-int4" in args, args
assert "/dev/accel" not in args and "xrt" not in args, args
assert subprocess.run(["bash", hl], capture_output=True, text=True, env=dict(he, HALOGEN_IMAGE_TAG="0.22.0")).returncode == 1
r = subprocess.run(["bash", hl, "--check"], capture_output=True, text=True, env=dict(he, HALOGEN_CHECKPOINT="/x.gguf"))
assert r.returncode == 2 and "docker" not in r.stdout, r  # Flint's flag on the Flash-Next path: refused, never a start
assert "docker" not in subprocess.run(["bash", hl, "--print-stock"], capture_output=True, text=True, env=he).stdout  # Flash-Next's answer, nothing started
assert "flint-preview" not in subprocess.run(["bash", hl, "--print-image"], capture_output=True, text=True, env=dict(he, HALOGEN_FAMILY="flash-next")).stdout
# --check (the upgrades' preflight): every Flash-Next shard, not just shard 1; Strata's Docker route checks the same shards
fe = dict(ge, GUFO_FAMILY="flash-next", GUFO_WEIGHTS="stock", GUFO_QUANT="UD-Q4_K_XL")
os.makedirs(f"{gd}/flash/UD-Q4_K_XL")
for f in [f"UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-0000{i}-of-00004.gguf" for i in (1, 2, 3)] + ["mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf"]:
    open(f"{gd}/flash/{f}", "w").close()
se = dict(fe, HOME=gd, STRATA_DIR="", STRATA_IMAGE="ghcr.io/x/strata:t", STRATA_MODEL="flash-next", STRATA_WEIGHTS="stock")
ss = os.path.join(os.path.dirname(gl), "start-strata.sh")
r = subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=fe)
assert r.returncode == 1 and "00004-of-00004.gguf" in r.stderr and "download-stock.sh" in r.stderr, r
r = subprocess.run(["bash", ss, "--check"], capture_output=True, text=True, env=se)
assert r.returncode == 1 and r.stdout.strip().endswith("Qwen3.8-Flash-Next-UD-Q4_K_XL-00004-of-00004.gguf"), r
open(f"{gd}/flash/UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-00004-of-00004.gguf", "w").close()
assert subprocess.run(["bash", gl, "--check"], capture_output=True, text=True, env=fe).returncode == 0
assert subprocess.run(["bash", ss, "--check"], capture_output=True, text=True, env=se).returncode == 0
assert h.G27_DRAFT in open(gl).read() and h.G27_DRAFT in open(os.path.join(os.path.dirname(gl), "..", "scripts", "download-qwen38-27b.sh")).read()
# osmos's remembered budget and the fill_gib the harness injects (its own asserts)
assert subprocess.run([sys.executable, os.path.join(os.path.dirname(gl), "osmos-budget.py"), "test"], capture_output=True, text=True).stdout.strip() == "ok"
# live monitor: halogen and Strata have one; Strata uses its own when its venv can run it, else our dashboard;
# every other engine is probed: vLLM-style or llama.cpp-style /metrics gets the dashboard, none gets the tail
assert h.monitor_cmd("halogen")[1].endswith("halogen-top.sh") and h.monitor_cmd("gufo") is None and h.monitor_cmd("vllm") is None  # the mock /metrics is JSON
os.environ["STRATA_DIR"] = md = tempfile.mkdtemp()
for f in ("setup.py", "update.sh", "strata.py"): open(f"{md}/{f}", "w").close()
assert h.monitor_cmd("strata")[2] == "--strata"  # no venv: our dashboard
os.makedirs(f"{md}/.venv/bin"); os.symlink(sys.executable, f"{md}/.venv/bin/python")
sp = h.PROFILES["engines"]["strata"]["port"]  # the mock above moved it
assert h.monitor_cmd("strata", once=True)[1:] == [f"{md}/strata.py", "monitor", "--url", f"http://127.0.0.1:{sp}", "--once"]
assert h.monitor_cmd("strata", "http://nas:8080", True)[4] == "http://nas:8080"
# any engine with a vLLM-style /metrics gets --vllm; llama.cpp-style /metrics (gufo, Kyojin, strix-llama.cpp,
# llama-server) gets --llama; once, or neither family, gets none
class _M:
    def __init__(self, body): self.body = body
    def read(self): return self.body
_uo = urllib.request.urlopen
urllib.request.urlopen = lambda *a, **k: _M(b'vllm:num_requests_running{engine="0"} 0.0\n')
assert h.monitor_cmd("ciru")[2:] == ["--vllm", f"http://127.0.0.1:{h.PROFILES['engines']['ciru']['port']}"] and h.monitor_cmd("ciru", once=True) is None
for _body, _eng in ((b"llamacpp:requests_processing 0\n", "gufo"), (b"gufo_request_success_total 0\n", "gufo"),
                    (b"kyojin:requests_total 0\n", "kyojin"), (b"llamacpp:prompt_tokens_total 0\n", "llamacpp"),
                    (b"llamacpp:prompt_tokens_total 0\n", "llama-server")):
    urllib.request.urlopen = lambda *a, _b=_body, **k: _M(_b)
    assert h.monitor_cmd(_eng)[2:] == ["--llama", f"http://127.0.0.1:{h.PROFILES['engines'][_eng]['port']}"], (_eng, h.monitor_cmd(_eng))
urllib.request.urlopen = lambda *a, **k: _M(b'loom_serve_model_active_requests{model="m"} 0\n')
assert h.monitor_cmd("ciru")[2:] == ["--loom", f"http://127.0.0.1:{h.PROFILES['engines']['ciru']['port']}"]
urllib.request.urlopen = lambda *a, **k: _M(b"llama_server:requests_processing 0\n")
assert h.monitor_cmd("ciru") is None
urllib.request.urlopen = _uo
# halogen-top.sh --llama maps llama.cpp counters plus gufo's request counter; piped output is one line per finished reply
class _Metrics(http.server.BaseHTTPRequestHandler):
    calls = 0
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/v1/models":
            b = json.dumps({"data": [{"id": "served-model"}]}).encode()
        elif self.path == "/metrics":
            n = _Metrics.calls; _Metrics.calls += 1
            b = "\n".join([
                f"llamacpp:prompt_tokens_total {1000 * n}", f"llamacpp:prompt_seconds_total {2 * n}",
                f"llamacpp:tokens_predicted_total {100 * n}", f"llamacpp:tokens_predicted_seconds_total {4 * n}",
                f"llamacpp:prompt_tokens_cached_total {500 * n}",
                f"llamacpp:spec_decode_num_accepted_tokens_total {30 * n}",
                f"llamacpp:spec_decode_num_draft_tokens_total {50 * n}", f"gufo_request_success_total {n}",
                "llamacpp:requests_processing 0", "llamacpp:requests_deferred 0", "llamacpp:kv_cache_usage_ratio 0.0", ""]).encode()
        else:
            b = b"{}"
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
_ms = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Metrics)
threading.Thread(target=_ms.serve_forever, daemon=True).start()
_p = subprocess.Popen(["bash", os.path.join(h.REPO, "scripts", "halogen-top.sh"), "--llama", f"http://127.0.0.1:{_ms.server_port}", "0.2"],
                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
time.sleep(1.0)
_p.terminate()
try:
    _out, _err = _p.communicate(timeout=5)
except subprocess.TimeoutExpired:
    _p.kill(); _out, _err = _p.communicate()
_ms.shutdown()
_built = next((x for x in _out.splitlines() if "prefill" in x), "")
assert "x1" in _built and "1,000 tok" in _built and "500.0 t/s" in _built and "25.0 t/s" in _built and "60%" in _built and "saved 500" in _built, (_built, _out, _err)
# halogen-top.sh --loom maps hrx-loom's observation fields; prefill is time to first output, decode the rest
class _Loom(http.server.BaseHTTPRequestHandler):
    calls = 0
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/v1/models":
            b = json.dumps({"data": [{"id": "loom-model"}]}).encode()
        else:
            n = _Loom.calls; _Loom.calls += 1
            lab = 'model="m",kind="text",incarnation="1"'
            b = "\n".join([
                f'loom_serve_model_observation_total{{{lab},field="prefill_tokens"}} {1000 * n}',
                f'loom_serve_model_observation_total{{{lab},field="draft_accepted_inputs"}} {30 * n}',
                f'loom_serve_model_observation_total{{{lab},field="draft_proposed_tokens"}} {50 * n}',
                f'loom_serve_model_observation{{{lab},field="session_capacity"}} 4',
                f'loom_serve_model_observation{{{lab},field="pool_capacity"}} 1000',
                f'loom_serve_model_observation{{{lab},field="pool_resident"}} 100',
                f'loom_serve_model_observation{{{lab},field="pool_reserved"}} 0',
                f'loom_serve_model_input_tokens_total{{{lab}}} {1400 * n}',
                f'loom_serve_model_output_tokens_total{{{lab}}} {100 * n}',
                f'loom_serve_model_completed_total{{{lab}}} {n}',
                f'loom_serve_model_first_output_seconds_sum{{{lab}}} {2 * n}',
                f'loom_serve_model_request_duration_seconds_sum{{{lab},outcome="completed"}} {6 * n}',
                f'loom_serve_model_active_requests{{{lab}}} 0', f'loom_serve_model_queued_requests{{{lab}}} 0',
                f'loom_serve_model_oldest_active_age_seconds{{{lab}}} 0', f'loom_serve_model_oldest_queued_age_seconds{{{lab}}} 0', ""]).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
_ls = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Loom)
threading.Thread(target=_ls.serve_forever, daemon=True).start()
_p = subprocess.Popen(["bash", os.path.join(h.REPO, "scripts", "halogen-top.sh"), "--loom", f"http://127.0.0.1:{_ls.server_port}", "0.2"],
                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
time.sleep(1.0)
_p.terminate()
try:
    _out, _err = _p.communicate(timeout=5)
except subprocess.TimeoutExpired:
    _p.kill(); _out, _err = _p.communicate()
# Esc quits the TTY dashboard at once and restores the terminal
_pid, _fd = pty.fork()
if _pid == 0:
    os.execvp("bash", ["bash", os.path.join(h.REPO, "scripts", "halogen-top.sh"), "--loom", f"http://127.0.0.1:{_ls.server_port}", "1"])
time.sleep(0.6)
_t = time.time(); os.write(_fd, b"\x1b")
_code = None
while time.time() - _t < 1:
    _w, _st = os.waitpid(_pid, os.WNOHANG)
    if _w:
        _code = os.waitstatus_to_exitcode(_st); break
    time.sleep(0.02)
if _code is None:
    os.kill(_pid, 9); os.waitpid(_pid, 0); os.close(_fd); raise AssertionError("Esc did not quit promptly")
assert _code == 0 and time.time() - _t < 0.8, (_code, time.time() - _t)
os.close(_fd)
_ls.shutdown()
_built = next((x for x in _out.splitlines() if "prefill" in x), "")
assert "x1" in _built and "1,000 tok" in _built and "500.0 t/s" in _built and "25.0 t/s" in _built and "60%" in _built and "saved 0" in _built, (_built, _out, _err)
# engines without one tail the per-reply speeds harness-status logs, as pi's footer shows them; a reply too short to rate is skipped
r = {"t": "2026-01-01T12:34:56.000Z", "model": "m", "prompt": 9000, "cached": 40000, "ttft": 7.5, "out": 300, "pf_tps": 1200, "tps": 41.2}
assert h.speed_row(r) == "12:34:56  speed pf 1.2k/s (9.0k tok, 7.5s) · 41 t/s", h.speed_row(r)
assert h.speed_row({**r, "pf_tps": None}) == "12:34:56  speed 41 t/s" and h.speed_row({k: v for k, v in r.items() if k not in ("pf_tps", "tps")}) is None
h.SPEED_LOG = os.path.join(tempfile.mkdtemp(), "s.jsonl")
open(h.SPEED_LOG, "w").write(json.dumps(r) + "\n{cut mid-wri\n")
h.speed_tail(once=True)  # prints the good row, skips the broken one, returns
# harness-status rotates the log by renaming a trimmed copy in: the follower reopens it and prints only the new reply
import contextlib, io
naps, real_sleep = [], h.time.sleep
def nap(_):
    naps.append(1)
    if len(naps) > 1:
        raise KeyboardInterrupt
    open(h.SPEED_LOG + ".tmp", "w").write(json.dumps(r) + "\n" + json.dumps({**r, "t": "2026-01-01T12:35:00.000Z"}) + "\n")
    os.rename(h.SPEED_LOG + ".tmp", h.SPEED_LOG)
open(h.SPEED_LOG, "w").write(json.dumps(r) + "\n")
h.time.sleep, buf = nap, io.StringIO()
with contextlib.redirect_stdout(buf):
    h.speed_tail()
h.time.sleep = real_sleep
rows = [x for x in buf.getvalue().splitlines() if "speed pf" in x]
assert [x[:8] for x in rows] == ["12:34:56", "12:35:00"], buf.getvalue()
# live reply: the engine answers over HTTP without pi; a dead port and an HTTP error are failures with a reason
assert h.live_reply("llamacpp", "m", timeout=5)[0] is True
dead = h.PROFILES["engines"]["vllm"]["port"]
h.PROFILES["engines"]["vllm"]["port"] = 1  # nothing listens on port 1
ok_, why = h.live_reply("vllm", "m", timeout=2)
assert ok_ is False and "no reply from vllm" in why
h.PROFILES["engines"]["vllm"]["port"] = dead
# `./harness verify` exits by that verdict
rc = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "setup", "harness.py"), "verify", "vllm", "m"],
                    capture_output=True, text=True, env=dict(os.environ, PI_CODING_AGENT_DIR=tempfile.mkdtemp()))
assert rc.returncode == 1 and rc.stdout.startswith("no reply from vllm"), rc
# the wizard's last step trusts the doctor's verdict, and lists what it flagged
real_doc = h.run_doctor
h.run_doctor = lambda: (False, ["\u2717 sidecar not installed"])
assert h.verified("gufo") is False
h.run_doctor = lambda: (True, [])
assert h.verified("gufo") is True
h.run_doctor = real_doc
# halogen preflight: missing docker blocks the plan before any download question; logs live in the cache dir, not /tmp
real_which, real_ask = h.shutil.which, h.ask_yn
h.shutil.which = lambda n, *a, **k: None if n == "docker" else real_which(n, *a, **k)
h.ask_yn = lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked about a download with docker missing"))
assert "docker is not installed" in h.halogen_preflight()[0]
assert h.plan_start("halogen", {}) is None
h.shutil.which, h.ask_yn = real_which, real_ask
# an xrt-only update leaves xrt-plugin-amdxdna with an undefined symbol: caught before the download, not as "No such device" after it
real_run, real_exists = h.subprocess.run, h.os.path.exists
R = lambda rc, out: types.SimpleNamespace(returncode=rc, stdout=out, stderr="")
h.shutil.which = lambda n, *a, **k: "/usr/bin/" + n if n == "docker" else real_which(n, *a, **k)
h.os.path.exists = lambda p: True if str(p).startswith(("/dev/accel", "/dev/kfd", "/usr/lib/libxrt_")) else real_exists(p)
for ldd_out, want in (("\tundefined symbol: _ZN8xrt_core7elf_int18get_partition_sizeE\t(/usr/lib/libxrt_driver_xdna.so.2)\n", True), ("\tlibc.so.6 => /usr/lib/libc.so.6\n", False)):
    h.subprocess.run = lambda cmd, *a, _o=ldd_out, **k: R(0, _o if cmd[0] == "ldd" else "")
    got = h.halogen_preflight()
    assert bool(got) == want and (not want or "does not match the installed xrt" in got[0] and "get_partition_size" in got[0]), got
h.subprocess.run, h.os.path.exists, h.shutil.which = real_run, real_exists, real_which
# the download question comes after the space check: a disk that cannot hold ~135 GB gets an explanation and no question
real_pf, real_ck, real_fg, real_ask2, real_hold = h.halogen_preflight, h.halogen_ckpt, h.free_gb, h.ask_yn, h.heap_holder
h.halogen_preflight, h.halogen_ckpt, h.heap_holder = (lambda: []), (lambda: "/nonexistent/x.hgn"), (lambda running: None)
asked = []
h.ask_yn = lambda q, *a, **k: asked.append(q) or True
h.free_gb = lambda p: 40
assert h.plan_start("halogen", {}) is None and not asked
h.free_gb = lambda p: 500
plan = h.plan_start("halogen", {})
assert plan and plan["download"] is True and asked and "checked against the repo" in asked[0], (plan, asked)
assert h.free_gb("/nonexistent/a/b") > 0  # the nearest existing parent counts
h.halogen_preflight, h.halogen_ckpt, h.free_gb, h.ask_yn, h.heap_holder = real_pf, real_ck, real_fg, real_ask2, real_hold
assert h.engine_log("gufo") == os.path.join(h.LOGDIR, "gufo.log") and h.LOGDIR.endswith("local-ai-harness") and h.LOGDIR != "/tmp/local-ai-harness"
# a box that was never set up is not assumed to be halogen; a pre-wizard halogen install (NPU extension, no profile) still is
real_agent, h.AGENT = h.AGENT, tempfile.mkdtemp()
assert h.saved_engine() is None
try:
    h.cmd_up(None)
    raise AssertionError("cmd_up must refuse an unconfigured box")
except SystemExit as e:
    assert "not set up yet" in str(e)
os.makedirs(f"{h.AGENT}/extensions"); open(f"{h.AGENT}/extensions/npu-retrieval.ts", "w").close()
assert h.saved_engine() == "halogen"
# upgrade pins (scripts/lib-pins.sh): used only while the launcher default is the one they were made on
open(f"{h.AGENT}/harness-pins", "w").write("BASE_GUFO_VERSION=0.32.0\nGUFO_VERSION=0.34.0\n")
assert h.pin_value("GUFO_VERSION", "0.32.0") == "0.34.0" and h.pin_value("GUFO_VERSION", "0.40.0") == "0.40.0"
# rollback: scripts/lib-pins.sh pin_set keeps PREV_; the config row undoes one step, back to the launcher default when PREV is it
pins_env = dict(os.environ, PI_CODING_AGENT_DIR=h.AGENT)
lib = os.path.join(h.REPO, "scripts", "lib-pins.sh")
os.remove(f"{h.AGENT}/harness-pins")
dg = re.search(r"^DEFAULT_VERSION=(\S+)", open(os.path.join(h.REPO, "server/start-gufo-flashnext.sh")).read(), re.M).group(1)
for v in ("9.1.0", "9.2.0"):
    subprocess.run(["bash", "-c", f'. "{lib}"; pin_set GUFO_VERSION {dg} {v}'], env=pins_env, check=True)
assert h.rollback_pins("gufo") == {"GUFO_VERSION": ("9.2.0", "9.1.0", dg)}, open(f"{h.AGENT}/harness-pins").read()
h.write_rollback(h.rollback_pins("gufo"))
assert h.pin_value("GUFO_VERSION", dg) == "9.1.0" and h.rollback_pins("gufo") == {}  # one step: no row until the next upgrade
os.remove(f"{h.AGENT}/harness-pins")
subprocess.run(["bash", "-c", f'. "{lib}"; pin_set GUFO_VERSION {dg} 9.1.0'], env=pins_env, check=True)
h.write_rollback(h.rollback_pins("gufo"))  # PREV is the launcher default: the stored pin goes
assert h.pin_value("GUFO_VERSION", dg) == dg and h.rollback_pins("gufo") == {} and "GUFO" not in open(f"{h.AGENT}/harness-pins").read()
# a rollback below the saved model's gufo_min (Qwen4 needs 0.40.0) is refused before anything is stopped or pinned
for v in ("0.38.1", "0.40.0"):
    subprocess.run(["bash", "-c", f'. "{lib}"; pin_set GUFO_VERSION {dg} {v}'], env=pins_env, check=True)
had_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
real_choose, real_detect = h.choose, h.detect
h.choose, h.detect = (lambda q, opts, *a, **k: opts[0]), (lambda: (_ for _ in ()).throw(AssertionError("rollback went on to stop gufo")))
h.rollback_engine("gufo")
h.choose, h.detect = real_choose, real_detect
assert h.pin_value("GUFO_VERSION", dg) == "0.40.0" and h.rollback_pins("gufo"), open(f"{h.AGENT}/harness-pins").read()
os.remove(h.MODEL_FILE) if had_model is None else open(h.MODEL_FILE, "w").write(had_model)
os.remove(f"{h.AGENT}/harness-pins")
assert h.short_pin("ghcr.io/x@sha256:30370c206723e1c1") == "30370c206723" and h.short_pin("0.21.0") == "0.21.0"
assert h.short_pin("75cf69347241302f19d0e9e13c43bc63647ff304") == "75cf693"
# prune keeps the version in force (bbb) and the rollback (aaa), deletes the rest (ccc: untagged, then by id). Keep (forget
# the rollback) drops PREV and prunes, so aaa goes too; the pin in force stays
dd = re.search(r"^DEFAULT_DIGEST=(\S+)", open(os.path.join(h.REPO, "server/start-gufo-flashnext.sh")).read(), re.M).group(1)
for v, d in (("9.1.0", "sha256:aaa"), ("9.2.0", "sha256:bbb")):
    subprocess.run(["bash", "-c", f'. "{lib}"; pin_set GUFO_VERSION {dg} {v}; pin_set GUFO_DIGEST {dd} {d}'], env=pins_env, check=True)
real_tool, calls, gone = h.tool, [], set()
def fake_tool(*a, **k):
    calls.append(a)
    ok = lambda out, rc=0: subprocess.CompletedProcess(a, rc, out, "")
    if a[:2] == ("docker", "images"):
        return ok("\n".join(i for i in ("id-a", "id-b", "id-c", "id-a") if i not in gone))
    if a[:2] == ("docker", "rmi"):
        gone.add(a[-1]); return ok("")
    if a[:2] == ("docker", "image"):
        iid = next(f"id-{x}" for x in "abc" if a[-1].endswith(x * 3) or a[-1] == f"id-{x}")
        if iid in gone:
            return ok("", 1)
        fmt = a[-2]
        return ok(f"x:{iid}" if "RepoTags" in fmt else f"9.{iid}|1000000000" if "Size" in fmt else iid)
    return ok("")
h.tool = fake_tool
pins = h.rollback_pins("gufo")
assert h.pin_images("gufo", pins) == ("ghcr.io/gufo-org/toolboxes/gufo-runtime@sha256:bbb", "ghcr.io/gufo-org/toolboxes/gufo-runtime@sha256:aaa")
assert h.prune_plan("gufo") == ([("id-c", "9.id-c", 10**9)], [])
assert h.prune_plans(["gufo", "osmos"]) == ({"gufo": ([("id-c", "9.id-c", 10**9)], {})}, 10**9)
real_wp, h.weight_plan = h.weight_plan, (lambda engs, live=None: [])  # the image test; the real plan would scan this box
assert h.prune(["gufo"], yes=True) == 10**9 and ("docker", "rmi", "x:id-c", "id-c") in calls and gone == {"id-c"}
h.forget_rollback("gufo", pins)
h.tool = real_tool
# ./harness prune, weights: every downloaded set the launchers resolve is listed with its size unless something in use loads it (the saved
# or a running engine, the sidecar while on; Strata reads gufo's shards and keeps its packs), a file inside a folder that goes too is not
# listed twice, and --yes deletes exactly the listed sets. A fake tree stands in for the downloads; the launchers answer from their env
W = tempfile.mkdtemp()
for p in ("models/halogen-qwen3.8-flash-next/x.hgn", "models/halogen-qwen3.8-flash-next/qwen38-flash-next-v2-abliterated.hgn", "models/qwen38-flash-next/UD-Q4_K_XL/a-00001-of-00004.gguf",
          "models/qwen38-flash-next/UD-Q5_K_XL/a-00001-of-00006.gguf", "models/qwen38-flash-next/orca-uncensored/a.gguf", "models/qwen38-flash-next/HUIHUI.gguf",
          "models/osmos-evo/osmos.json", "models/osmos-evo/a.gguf", "models/gufo-models/inkling/x", ".models/ling3.0-tiny/Ling.gguf", "local-ai-harness/strata-data/Strata-data/packs/unsloth-ud-q4_k_xl/x"):
    os.makedirs(os.path.dirname(f"{W}/{p}"), exist_ok=True); open(f"{W}/{p}", "w").write("x" * 1000)
os.environ["XDG_CACHE_HOME"], os.environ["STRATA_DATA"] = W, f"{W}/local-ai-harness/strata-data"  # common.STRATA_DATA is fixed at import


def fake_out(f, *a, **env):
    if "halogen" in f:
        return f"{W}/models/halogen-qwen3.8-flash-next/" + ("qwen38-flash-next-v2-abliterated.hgn" if a[0] == "--print-ckpt" and h.weights_pref() == "abliterated" else "x.hgn")
    if "kyojin" in f:
        return f"{W}/models/glm-5.3-flash"  # never downloaded: the launcher still prints its folder
    if "qwen36" in f:
        assert env.get("QWEN36_GGUF") == "" and env.get("QWEN36_DIR") == "", env  # your override's folder (~/Downloads) is never a set
        return f"{W}/models/qwen38-flash-next/HUIHUI.gguf" if a[0] == "--print-lora" else f"{W}/models/x.gguf"  # a QWEN36_GGUF override in the models folder
    if "gufo" not in f or env.get("GUFO_FAMILY", "flash-next") != "flash-next":
        return f"{W}/models/gufo-models" if env.get("GUFO_FAMILY") == "inkling2-mini" else ""
    return f"{W}/models/qwen38-flash-next/" + ("orca-uncensored/a.gguf" if (env.get("GUFO_WEIGHTS") or h.weights_pref()) == "abliterated" else f"{env.get('GUFO_QUANT', 'UD-Q4_K_XL')}/a-00001-of-00004.gguf")


real_w = {n: getattr(h, n) for n in ("launcher_out", "tool", "sidecar_ggufs", "in_use_engines", "sidecar_pref", "sidecar_up", "halogen_ckpt", "halogen_models_dir", "osmos_models_dir", "prune_plans")}
h.launcher_out, h.halogen_ckpt, h.halogen_models_dir, h.osmos_models_dir = fake_out, (lambda: f"{W}/models/halogen-qwen3.8-flash-next/x.hgn"), (lambda: f"{W}/models"), (lambda: f"{W}/models")
h.sidecar_ggufs, h.prune_plans = (lambda: [f"{W}/.models/ling3.0-tiny/Ling.gguf"]), (lambda r: ({}, 0))
h.tool = lambda name, *a, **k: subprocess.CompletedProcess((name, *a), 0, f"1000 {a[-1]}\n" if name == "du" else "", "")
h.in_use_engines, h.sidecar_pref, h.sidecar_up = (lambda: {"gufo"}), (lambda: "0"), (lambda: False)
h.weight_plan = real_wp
labels = lambda plan: sorted((e, l) for e, l, *_ in plan)
had_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("inkling2-mini\n")  # gufo on Inkling: --print-model alone would answer about Flash-Next, the saved model decides
open(h.WEIGHTS, "w").write("stock\n")
assert labels(h.weight_plan(["gufo"], live={"gufo"})) == [("gufo", "Flash-Next abliterated"), ("gufo", "Flash-Next stock UD-Q4_K_XL"), ("gufo", "Flash-Next stock UD-Q5_K_XL")]
os.remove(h.MODEL_FILE) if had_model is None else open(h.MODEL_FILE, "w").write(had_model)
open(h.WEIGHTS, "w").write("abliterated\n")  # gufo, the saved engine, on the abliterated build; the sidecar is off
p1 = h.weight_plan(h.PRUNE_ENGINES)
assert labels(p1) == [("gufo", "Flash-Next stock UD-Q4_K_XL"), ("gufo", "Flash-Next stock UD-Q5_K_XL"), ("gufo", "gufo-managed models"), ("halogen", "Flash-Next weights"),
                      ("llamacpp", "Flash-Next abliterated LoRA"), ("osmos", "pack osmos-evo"), ("sidecar", "Ling-3.0-tiny GGUF"), ("strata", "pack unsloth-ud-q4_k_xl")], labels(p1)
assert all(x[2] != f"{W}/models" for x in p1)  # never the models folder itself (a missing Kyojin folder, a QWEN36_GGUF override)
assert [x[3] for x in p1] == [1000] * 8 and labels(h.weight_plan(["halogen"], live={"gufo"})) == [("halogen", "Flash-Next weights")] and h.weight_plan(["ciru"], live={"gufo"}) == []
assert next(x[4] for x in p1 if x[1] == "Flash-Next stock UD-Q4_K_XL") == ("gufo", "strata", "llamacpp") and next(x[4] for x in p1 if x[1].startswith("pack ") and x[0] == "strata") == ("strata",)  # who reads a set
open(h.WEIGHTS, "w").write("stock\n")
h.in_use_engines, h.sidecar_pref = (lambda: {"halogen", "strata"}), (lambda: "1")  # Strata reads gufo's Q4 shards and keeps its packs
p2 = h.weight_plan(h.PRUNE_ENGINES)
assert labels(p2) == [("gufo", "Flash-Next abliterated"), ("gufo", "Flash-Next stock UD-Q5_K_XL"), ("gufo", "gufo-managed models"), ("halogen", "Flash-Next abliterated .hgn"), ("llamacpp", "Flash-Next abliterated LoRA"), ("osmos", "pack osmos-evo")], labels(p2)
# interactive (the numbered fallback here): Enter on nothing deletes nothing, Esc backs out of ./harness config, numbers pick rows,
# a typo asks again, all (or 0) takes the rest. Menu: 0 everything, 1 halogen .hgn, 2 gufo Q5, 3 gufo abliterated, 4 Inkling, 5 LoRA, 6 osmos
real_stdin, real_fits, real_menu, real_input = h.sys.stdin, h.fits, h.IN_MENU, builtins.input
h.sys.stdin, h.fits, h.IN_MENU = types.SimpleNamespace(isatty=lambda: True), (lambda o: False), True
answers = iter(["\r", "\x1b", "2 4", "9 x", "all"])
builtins.input = lambda prompt="": next(answers)
confirmed, real_yn = [], h.tui.ask_yn
h.tui.ask_yn = lambda q, default=False, notes=(): (confirmed.append((q, default)), True)[1]
try:
    assert h.prune(h.PRUNE_ENGINES) == 0 and h.prune(h.PRUNE_ENGINES) == 0 and sum(len(fs) for _, _, fs in os.walk(W)) == 11  # nothing ticked, then Esc
    assert h.prune(h.PRUNE_ENGINES) == 2000 and not os.path.exists(f"{W}/models/qwen38-flash-next/UD-Q5_K_XL") and not os.path.exists(f"{W}/models/gufo-models")
finally:
    h.tui.ask_yn = real_yn
assert [q for q, _ in confirmed] == ["Delete 2 items, 0 MB?"] and all(d is False for _, d in confirmed), confirmed
h.sys.stdin, h.fits, h.IN_MENU, builtins.input = real_stdin, real_fits, real_menu, real_input
assert h.prune(h.PRUNE_ENGINES, yes=True) == 4000
left = {os.path.relpath(os.path.join(r, f), W) for r, _, fs in os.walk(W) for f in fs}
assert left == {"models/halogen-qwen3.8-flash-next/x.hgn", "models/qwen38-flash-next/UD-Q4_K_XL/a-00001-of-00004.gguf", ".models/ling3.0-tiny/Ling.gguf",
                "local-ai-harness/strata-data/Strata-data/packs/unsloth-ud-q4_k_xl/x"}, left
# the Fast102 folder MASTERCLASS replaced: no launcher resolves it, so prune lists it even with CIRU saved and running
os.makedirs(f"{W}/models/Qwen4-35B-A3B-CiruHalo-Fast102"); open(f"{W}/models/Qwen4-35B-A3B-CiruHalo-Fast102/x.gguf", "w").write("x" * 1000)
h.launcher_out = lambda lf, *a, **env: f"{W}/models/Qwen4-35B-A3B-Ciru-MASTERCLASS/model.json" if "ciru" in lf else fake_out(lf, *a, **env)  # ciru answers MASTERCLASS's path inside the fake models folder
assert labels(h.weight_plan(["ciru"], live={"ciru"})) == [("ciru", "Qwen4-35B-A3B CiruHalo-Fast102, replaced by MASTERCLASS")]
os.remove(f"{W}/models/Qwen4-35B-A3B-CiruHalo-Fast102/x.gguf"); os.rmdir(f"{W}/models/Qwen4-35B-A3B-CiruHalo-Fast102")
for n, f in real_w.items():
    setattr(h, n, f)
os.remove(h.WEIGHTS); os.environ.pop("XDG_CACHE_HOME"); os.environ.pop("STRATA_DATA"); shutil.rmtree(W)
# a folder or file your shell points gufo or Kyojin at (GUFO_MODELS_DIR is gufo's own setting) is yours, never a set to delete;
# the real launchers answer here, in a throwaway HOME
W = tempfile.mkdtemp()
for p in ("mine/other-model/w.gguf", "kyo/keep.txt", "models/qwen38-flash-next/mine/x-00001-of-00002.gguf", "g27/x.gguf"):
    os.makedirs(os.path.dirname(f"{W}/{p}"), exist_ok=True); open(f"{W}/{p}", "w").write("x")
env_was = {k: os.environ.get(k) for k in ("HOME", "GUFO_MODELS_DIR", "KYOJIN_MODEL_DIR", "GUFO_MODEL", "GUFO_27B_DIR")}
os.environ.update(HOME=W, GUFO_MODELS_DIR=f"{W}/mine", KYOJIN_MODEL_DIR=f"{W}/kyo", GUFO_MODEL="mine/x-00001-of-00002.gguf", GUFO_27B_DIR=f"{W}/g27")
try:
    assert h.weight_plan(["gufo", "kyojin"], live={"ciru"}) == [], h.weight_plan(["gufo", "kyojin"], live={"ciru"})
finally:
    for k, v in env_was.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    shutil.rmtree(W)
assert gone == {"id-a", "id-c"}, gone  # the rollback went with Keep; the version in force never
# strix-llama.cpp's ROCm image is in force only while chosen (LLAMACPP_BACKEND=rocm) or a container uses it
ps_out = ""
h.tool = lambda *a, **k: subprocess.CompletedProcess(a, 0, ps_out if a[1] == "ps" else "id-" + a[-1][-6:], "")
vk_only = h.current_images("llamacpp")
ps_out = "c1"
with_ct = h.current_images("llamacpp")
ps_out = ""; os.environ["LLAMACPP_BACKEND"] = "rocm"
with_env = h.current_images("llamacpp")
del os.environ["LLAMACPP_BACKEND"]; h.tool = real_tool
assert len(vk_only) == 1, vk_only
assert len(with_ct) == 2 and with_ct == with_env and with_ct[0] == vk_only[0], (with_ct, with_env)
assert h.rollback_pins("gufo") == {} and h.pin_value("GUFO_VERSION", dg) == "9.2.0" and "PREV_" not in open(f"{h.AGENT}/harness-pins").read()
# Strata floats on its tag (pin = the tag itself); a rollback pins the old digest on top of it
fl, od = "ghcr.io/niko1221/strata:latest-test", "ghcr.io/niko1221/strata@sha256:aaa"
saved_env = dict(os.environ)  # the Docker route, whatever the card: no source install (an earlier block set STRATA_DIR)
os.environ.update(STRATA_IMAGE=fl, STRATA_DIR="", HOME=tempfile.mkdtemp())
subprocess.run(["bash", "-c", f'. "{lib}"; pin_set STRATA_IMAGE {fl} {fl} {od}'], env=pins_env, check=True)
assert h.rollback_pins("strata") == {"STRATA_IMAGE": (fl, od, fl)}
assert h.pin_images("strata", h.rollback_pins("strata")) == (fl, od)
h.write_rollback(h.rollback_pins("strata"))
assert h.pin_value("STRATA_IMAGE", fl) == od and h.rollback_pins("strata") == {}
os.environ.clear(); os.environ.update(saved_env)
# osmos: the tag upgrade-osmos.sh left and the one before; the rollback runs the upgrader on it, then drops PREV (one step)
od = tempfile.mkdtemp()
for c in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "1"], ["tag", "v0.30.0"],
          ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "2"], ["tag", "v0.31.0"]):
    subprocess.run(["git", "-C", od, *c], check=True)
saved_env = dict(os.environ)
os.environ.update(OSMOS_DIR=od, PI_CODING_AGENT_DIR=h.AGENT)  # the upgrader writes the same pins file the wizard reads
subprocess.run(["bash", "-c", f'. "{lib}"; pin_set OSMOS_TAG "" v0.31.0 v0.30.0'], env=pins_env, check=True)
assert h.rollback_pins("osmos") == {"OSMOS_TAG": ("v0.31.0", "v0.30.0", "")} and h.pin_images("osmos", {}) == (None, None)
up = f"{od}.up.sh"  # a stand-in upgrade-osmos.sh that succeeds: checks out the tag, records it as the real one does
open(up, "w").write(f'git -C "{od}" checkout -q "$1"; . "{lib}"; pin_set OSMOS_TAG "" "$1" v0.31.0\n')
real_choose, real_up = h.choose, h.upgrader
h.choose, h.upgrader = (lambda q, opts, *a, **k: opts[0]), (lambda e: up)
h.rollback_engine("osmos")
h.choose, h.upgrader = real_choose, real_up
pins_txt = open(f"{h.AGENT}/harness-pins").read()
assert "OSMOS_TAG=v0.30.0\n" in pins_txt and "PREV_OSMOS_TAG" not in pins_txt and h.rollback_pins("osmos") == {}, pins_txt
subprocess.run(["bash", "-c", f'. "{lib}"; pin_set OSMOS_TAG "" v0.30.0 v0.29.0'], env=pins_env, check=True)
subprocess.run(["git", "-C", od, "checkout", "-q", "v0.31.0"], check=True)
assert h.rollback_pins("osmos") == {}  # checked out by hand since: the saved tags no longer describe it
os.environ.clear(); os.environ.update(saved_env)
# ciru: rollback runs start-ciru.sh --install to restore venv/HF rev/tag on disk, aborts without moving pins on failure, and clears update caches
dl = re.search(r"^DEFAULT_LOOM_VERSION=(\S+)", open(os.path.join(h.REPO, "server/start-ciru.sh")).read(), re.M).group(1)
dq = re.search(r"^DEFAULT_QWEN4_REV=(\S+)", open(os.path.join(h.REPO, "server/start-ciru.sh")).read(), re.M).group(1)
subprocess.run(["bash", "-c", f'. "{lib}"; pin_set CIRU_LOOM_VERSION {dl} 9.9.0; pin_set CIRU_QWEN4_REV {dq} {"a" * 40}'], env=pins_env, check=True)
open(h.ENGINE_UPDATE, "w").write('{"engine":"ciru","line":""}\n')
open(h.UPDATE_OFFERED, "w").write("ciru\n")
had_model = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("qwen4-q4\n")  # the model in use picks the pins a rollback moves (model_pins)
real_choose, real_detect, real_run = h.choose, h.detect, h.subprocess.run
h.choose, h.detect = (lambda q, opts, *a, **k: opts[0]), (lambda: {"engines": []})
seen = []
h.subprocess.run = lambda cmd, env=None, **k: (seen.append((cmd, env)), types.SimpleNamespace(returncode=1))[1]
h.rollback_engine("ciru")  # install failed: pins and caches stay put
assert len(seen) == 1 and seen[0][0][-1] == "--install" and seen[0][1]["CIRU_FAMILY"] == "qwen4-q4" and seen[0][1]["CIRU_LOOM_VERSION"] == dl and seen[0][1]["CIRU_HF_REV"] == dq
assert h.rollback_pins("ciru") and os.path.exists(h.ENGINE_UPDATE) and os.path.exists(h.UPDATE_OFFERED)
seen.clear()
h.subprocess.run = lambda cmd, env=None, **k: (seen.append((cmd, env)), types.SimpleNamespace(returncode=0))[1]
h.rollback_engine("ciru")
h.choose, h.detect, h.subprocess.run = real_choose, real_detect, real_run
assert h.rollback_pins("ciru") == {} and h.pin_value("CIRU_LOOM_VERSION", dl) == dl and h.pin_value("CIRU_QWEN4_REV", dq) == dq
assert not os.path.exists(h.ENGINE_UPDATE) and not os.path.exists(h.UPDATE_OFFERED)
os.remove(h.MODEL_FILE) if had_model is None else open(h.MODEL_FILE, "w").write(had_model)
h.AGENT = real_agent
# model_pins: a rollback moves the pins of the model in use only; the other model's upgrade, and its own rollback, stay
real_agent, h.AGENT = h.AGENT, tempfile.mkdtemp()
real_mf, h.MODEL_FILE = h.MODEL_FILE, os.path.join(h.AGENT, "harness-model")
pins_env = dict(os.environ, PI_CODING_AGENT_DIR=h.AGENT)
def pin(launcher, *names):  # upgrade each pin once: launcher default -> up-NAME
    src = open(os.path.join(h.REPO, "server", launcher)).read()
    for n, var in names:
        d = re.search(rf"^{var}=(\S+)", src, re.M).group(1)
        subprocess.run(["bash", "-c", f'. "{lib}"; pin_set {n} {d} up-{n}'], env=pins_env, check=True)
FN, Q4 = ("HALOGEN_IMAGE_TAG", "HALOGEN_IMAGE_DIGEST"), ("HALOGEN_QWEN4_TAG", "HALOGEN_QWEN4_DIGEST")
pin("start-halogen.sh", *zip((*FN, *Q4), ("DEFAULT_TAG", "DEFAULT_DIGEST", "QWEN4_DEFAULT_TAG", "QWEN4_DEFAULT_DIGEST")))
pin("start-ciru.sh", ("CIRU_TAG", "DEFAULT_TAG"), ("CIRU_LOOM_VERSION", "DEFAULT_LOOM_VERSION"), ("CIRU_QWEN4_REV", "DEFAULT_QWEN4_REV"), ("CIRU_CROWN_REV", "DEFAULT_CROWN_REV"))
pin("start-qwen36.sh", ("LLAMACPP_VULKAN_IMAGE", "VULKAN_IMAGE"), ("LLAMACPP_ROCM_IMAGE", "ROCM_IMAGE"))
for eng, m, want in (("halogen", "flash-next", FN), ("halogen", "qwen4-q4", Q4), ("halogen", "qwen4-ht5", Q4), ("halogen", "qwen38-27b", Q4), ("halogen", "flint-q4", ()),
                     ("ciru", "inkling2-mini", ("CIRU_TAG",)), ("ciru", "qwen4-q4", ("CIRU_LOOM_VERSION", "CIRU_QWEN4_REV")),
                     ("ciru", "qwen4-crown", ("CIRU_LOOM_VERSION", "CIRU_CROWN_REV")), ("ciru", "tess-4.5", ())):
    open(h.MODEL_FILE, "w").write(m + "\n")
    assert tuple(h.model_pins(eng)) == want, (eng, m, h.model_pins(eng))
real_ci = h.current_images
for imgs, want in ((["vk"], "LLAMACPP_VULKAN_IMAGE"), (["vk", "rc"], "LLAMACPP_ROCM_IMAGE")):  # current_images lists ROCm only while it is in use
    h.current_images = lambda e, i=imgs: i
    assert list(h.model_pins("llamacpp")) == [want]
h.current_images = real_ci
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
h.write_rollback(h.model_pins("halogen"))
kept = open(f"{h.AGENT}/harness-pins").read()
assert "HALOGEN_QWEN4" not in kept and "HALOGEN_IMAGE_TAG=up-HALOGEN_IMAGE_TAG\n" in kept and set(h.rollback_pins("halogen")) == set(FN), kept
h.AGENT, h.MODEL_FILE = real_agent, real_mf
# declining "Continue?" (or Esc before it) puts every saved answer back; a file the questions created is removed again
real_agent, h.AGENT = h.AGENT, tempfile.mkdtemp()
open(f"{h.AGENT}/harness-sidecar", "w").write("1\n")
open(f"{h.AGENT}/harness-model", "w").write("mistral-5-nano\n")
mt_before = os.stat(f"{h.AGENT}/harness-model").st_mtime_ns
snap = h.snapshot_answers()
open(f"{h.AGENT}/harness-sidecar", "w").write("0\n"); open(f"{h.AGENT}/harness-weights", "w").write("abliterated\n")
h.restore_answers(snap)
assert open(f"{h.AGENT}/harness-sidecar").read() == "1\n" and not os.path.exists(f"{h.AGENT}/harness-weights")
assert os.stat(f"{h.AGENT}/harness-model").st_mtime_ns == mt_before  # untouched files are never rewritten
# _model_env pins the chosen model/pack so a concurrent setup changing harness-model mid-download cannot start the wrong pack
assert h._model_env("osmos", "mistral-5-nano") == {"OSMOS_PACK": "nemochonk-nano"}
assert h._model_env("osmos", "deepseek") == {"OSMOS_PACK": "osmos-evo"}
assert h._model_env("ciru", "qwen4-q4") == {"CIRU_FAMILY": "qwen4-q4"}
real_mod_file, h.common.MODEL_FILE = h.common.MODEL_FILE, f"{h.AGENT}/harness-model"
real_logdir, h.LOGDIR = h.LOGDIR, h.AGENT  # the mock launcher's recorded pid stays out of the real cache
open(h.common.MODEL_FILE, "w").write("qwen4-q4\n")  # simulate concurrent overwrite mid-download
plan_pin = {"stop": [], "download": False, "weights": None, "engine": "osmos", "model": "mistral-5-nano", "saved_model": "mistral-5-nano", "osmos_pack": "mistral-5-nano"}
seen_envs, real_run_p, real_popen_p, real_re = [], h.subprocess.run, h.subprocess.Popen, h._hw.running_engines
h.subprocess.run = lambda cmd, env=None, **kw: (seen_envs.append(("run", (env or {}).get("OSMOS_PACK"))), types.SimpleNamespace(returncode=0))[1]
h.subprocess.Popen = lambda cmd, env=None, **kw: (seen_envs.append(("popen", (env or {}).get("OSMOS_PACK"))), types.SimpleNamespace(poll=lambda: None, pid=1))[1]
h._hw.running_engines = lambda: [{"engine": "osmos", "port": 8091, "models": ["nemochonk-nano"]}]
real_ready, h._hw.answers_ready = h._hw.answers_ready, lambda *a: True
try:
    assert h.start_engine("osmos", {}, plan_pin, wait_s=1)
    assert seen_envs == [("run", "nemochonk-nano"), ("popen", "nemochonk-nano")], seen_envs
    assert open(h.common.MODEL_FILE).read().strip() == "mistral-5-nano"
finally:
    h.subprocess.run, h.subprocess.Popen, h._hw.running_engines, h._hw.answers_ready, h.common.MODEL_FILE = real_run_p, real_popen_p, real_re, real_ready, real_mod_file
    h.LOGDIR = real_logdir
h.AGENT = real_agent
# containers are matched by port and image (the engine's word or its repo's name), not port alone; osmos and CIRU never run in one (docker is stubbed)
real_run = h.subprocess.run
img = {"a1": "ghcr.io/peonist-ai/halogen-flash-server:0.19.1@sha256:x", "b2": "ghcr.io/halo-box/strix-llama.cpp@sha256:y", "c3": "nginx:latest"}
h.subprocess.run = lambda c, **k: types.SimpleNamespace(returncode=0, stdout="a1\nb2\nc3\n" if c[1] == "ps" else img[c[-1]] + "\n")
assert h.engine_containers("halogen") == ["a1"] and h.engine_containers("gufo") == [] and h.engine_containers("llamacpp") == ["b2"] and h.engine_containers("strata") == []
assert h.engine_containers("osmos") == [] and h.engine_containers("ciru") == []  # plain processes: whatever publishes their port is not ours
h.subprocess.run = real_run
# sidecar default follows the engine and card: off on halogen or under 24 GB of GPU memory, on elsewhere; --yes saves "off"
real_cap = h.capacity
for gb, want in ((12, False), (23.9, False), (24, True), (125.5, True), (0, True)):
    h.capacity = lambda gb=gb: {"fast_gb": gb, "vram_gb": gb, "gpu_name": "", "disk_free_gb": 1}
    assert h.sidecar_default() is want, gb
    assert h.sidecar_default("halogen") is False, gb
real_agent, h.AGENT = h.AGENT, tempfile.mkdtemp()
assert h.sidecar_on("halogen") is False and h.sidecar_on("gufo") is True
h.set_sidecar(True)
assert h.sidecar_on("halogen") is True
h.set_sidecar(False)
assert h.sidecar_pref() == "0" and h.sidecar_on("halogen") is False and h.sidecar_on("gufo") is False
h.AGENT = real_agent
h.capacity = real_cap
# a server that will not report its window: keep what models.json holds, else ask, else say the guess
old = {"models": [{"id": "m", "contextWindow": 16384}]}
assert h.known_ctx("ollama", "m", old) == 16384 and h.known_ctx("ollama", "m", None) == 0  # no terminal: build_entry guesses and warns
real_tty, real_input = h.sys.stdin.isatty, __builtins__["input"] if isinstance(__builtins__, dict) else __builtins__.input
h.sys.stdin.isatty = lambda: True
import builtins
for said, want in (("8192", 8192), ("", 0), ("abc", 0), ("512", 0)):
    builtins.input = lambda *_a, said=said: said
    assert h.known_ctx("lmstudio", "m", None) == want, said
builtins.input, h.sys.stdin.isatty = real_input, real_tty
# an engine that will not report its context: the guess is announced, not silent
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    assert h.build_entry("ollama", "m", 0, {})["models"][0]["contextWindow"] == 32768
assert "did not report its context window" in buf.getvalue()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    h.build_entry("ollama", "m", 8192, {})
assert buf.getvalue() == ""
print("ok")

# an engine that drafts sends several tokens per chunk: decode counts tokens (usage), not chunks
class DraftMock(http.server.BaseHTTPRequestHandler):
    """one chunk with 4 tokens of text, then the usage line the server reports for the whole reply"""
    def log_message(self, *a): pass
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200); self.end_headers()
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"abcd"}}]}\n\n')
        time.sleep(0.3)  # the window decode is measured over
        self.wfile.write(b'data: {"choices":[],"usage":{"prompt_tokens":900,"completion_tokens":12}}\n\n')
        self.wfile.write(b"data: [DONE]\n\n")


draft = http.server.ThreadingHTTPServer(("127.0.0.1", 0), DraftMock)
threading.Thread(target=draft.serve_forever, daemon=True).start()
ptok, _, tps = h.stream_once(draft.server_port, "osmos-x", "hi", 12)
assert ptok == 900 and 20 < tps < 60, (ptok, tps)  # 12 tokens over ~0.3 s; chunk counting says 1/0.3 = 3.3
print("ok: decode counts tokens, not chunks")

# Strata in Docker always serves with a key (docs/DOCKER.md): start-strata.sh writes it in its data volume, and pi,
# the HTTP probes and the Strata dashboard all have to send it or every request is a 401
kroot = tempfile.mkdtemp()
open(os.path.join(kroot, "harness-key"), "w").write("k" * 32 + "\n")
old_sd = os.environ.get("STRATA_DATA")
os.environ["STRATA_DATA"] = kroot
assert h.strata_key() == "k" * 32 and h.engine_key("strata") == "k" * 32 and h.engine_key("gufo") is None
seen, real_http = {}, h.http

def fake_http(url, body=None, timeout=3, key=None):
    seen["key"] = key
    raise OSError


h.http = fake_http
PRISTINE["served_models"](8080, "strata")
assert seen["key"] == "k" * 32, seen  # status, the ready screen and finish() list models through here
PRISTINE["server_ctx"](h.PROFILES["engines"]["strata"]["port"])  # several engines share :8080; the tests above moved ports around
assert seen["key"] == "k" * 32, seen
h.http = real_http
assert h.build_entry("strata", "qwen36-q4", 262144, {})["apiKey"] == "k" * 32  # pi sends it as the bearer token
assert h.build_entry("gufo", "qwen38-27b-q8", 262144, {})["apiKey"] == "dummy"
os.remove(os.path.join(kroot, "harness-key"))
assert h.strata_key() is None
if old_sd is None:
    os.environ.pop("STRATA_DATA")
else:
    os.environ["STRATA_DATA"] = old_sd
print("ok: Strata's Docker key reaches pi and the probes")

# memory row: a root container's GPU memory is unreadable, so what our processes do not hold is given to it
G = 2**30
saved = {n: getattr(h, n) for n in ("mem_pools", "port_pids", "proc_mem", "own_pids")}
h.mem_pools = lambda: {"gpu": True, "unified": True, "ram_total": 121 * G, "ram_free": 8 * G, "vram_total": 4 * G, "vram_used": 1 * G, "gtt_used": 90 * G}
h.port_pids = lambda port, engine=None: {1} if engine else {2}  # 1 = the engine, 2 = the sidecar
h.own_pids = lambda: iter([3])  # the desktop: 5 GiB GTT of the 90
h.proc_mem = lambda pid: {1: [4 * G, None, None], 2: [1 * G, None, None], 3: [0, 5 * G, 0]}[pid]
use, _ = h.mem_usage({"halogen": 8731}, True)
assert use == [("halogen + sidecar", [5 * G, 85 * G, 1 * G], True)], use  # the kernel's own VRAM lands here too: hence the ~
assert h.mem_line({"halogen": 8731}, True) == "halogen :8731 + sidecar ~91 GiB  (8 of 121 GiB free", h.mem_line({"halogen": 8731}, True)
assert h.mem_line({"halogen": 8731}, True, ports=False) == "halogen + sidecar ~91 GiB · 8 of 121 GiB free"  # ./harness config's row
h.proc_mem = lambda pid: {1: [88 * G, 18 * G, 0], 2: [0, 0, 0]}[pid]  # osmos runs as us: read exactly
assert h.mem_usage({"osmos": 8091}, False)[0] == [("osmos", [88 * G, 18 * G, 0], False)]
m = dict(h.mem_pools(), unified=False, vram_total=24 * G, vram_used=20 * G, ram_total=64 * G, ram_free=50 * G)
assert (h.fmt_free(m), h.fmt_share([2 * G, 0, 20 * G], m)) == ("4/24 GiB VRAM, 50/64 GiB RAM free", "20 GiB VRAM + 2 GiB RAM")
assert h.fmt_free(dict(h.mem_pools(), vram_total=96 * G, vram_used=56 * G)) == "8 GiB RAM, 40 of 96 GiB GPU-reserved free"
for n, f in saved.items():
    setattr(h, n, f)
print("ok: memory row on shared memory, a separate card and root containers")

# ---- this audit's wizard fixes: `use` refuses a model id the engine does not serve, Esc at the wizard's last question keeps
# the engine, the compaction reserve has one rule, no traceback without docker/systemctl/pkill, and the CLI subcommands that
# had no test (heavy helpers stubbed: exit code and output)
import contextlib, io

d = {"engines": [{"engine": "gufo", "port": srv.server_port, "models": ["qwen3.8-27b-q8"]}]}
try:
    h.bring_up(d, "gufo", None, True, "qwen38-27b-q8")  # a typo'd `use gufo/<model>` used to be written into models.json as the id
    raise AssertionError("a model the engine does not serve must exit")
except SystemExit as e:
    assert "gufo serves qwen3.8-27b-q8, not qwen38-27b-q8" in str(e), e
assert h.bring_up(d, "gufo", None, True, "qwen3.8-27b-q8") == ("gufo", "qwen3.8-27b-q8")
# the wizard's last question (after install, downloads and the engine switch): Esc takes the first model instead of cancelling
# with the profile still naming the old engine; ./harness config (esc=BACK) still goes back
real_choose, h.choose = h.choose, lambda q, o, y, esc=None: esc
assert h.bring_up(d, "gufo", None, False) == ("gufo", "qwen3.8-27b-q8")
assert h.bring_up(d, "gufo", None, False, esc=h.BACK) == (h.BACK, None)
h.choose = real_choose
print("ok: use checks the model id; Esc at the last question keeps the engine")

# compaction reserve: a /tune value that fits (and a compaction the user turned off) survives apply(); ours follows the window
h.jput(f"{AGENT}/settings.json", {"compaction": {"reserveTokens": 5000, "enabled": False}})
h.jput(f"{AGENT}/harness-profile.json", {"engine": "llamacpp", "model": "Qwen3-8B"})
h.apply("llamacpp", "Qwen3-8B", {})
s, p = json.load(open(f"{AGENT}/settings.json"))["compaction"], json.load(open(f"{AGENT}/harness-profile.json"))
assert s == {"reserveTokens": 5000, "enabled": False} and "reserveTokens" not in p, (s, p)  # kept, and not remembered as ours
h.jput(f"{AGENT}/settings.json", {})
h.apply("llamacpp", "Qwen3-8B", {})  # unset: ours to set (32768 window), and remembered as ours
s = json.load(open(f"{AGENT}/settings.json"))["compaction"]
assert s == {"reserveTokens": 8192, "enabled": True} and json.load(open(f"{AGENT}/harness-profile.json"))["reserveTokens"] == 8192, s
h.apply("llamacpp", "Qwen3-8B", {})
assert json.load(open(f"{AGENT}/settings.json"))["compaction"] == s
# sync_ctx: the remembered value follows the window both ways; a value that is not ours stays; an older install's default with no
# marker is still recognised (this window's default, or over half the window)
GUFO = True
h.jput(f"{AGENT}/models.json", {"providers": {"gufo": {"models": [{"id": "Qwen3-8B", "contextWindow": 262144}]}}})
h.jput(f"{AGENT}/harness-profile.json", {"engine": "gufo", "model": "Qwen3-8B", "reserveTokens": 60000})
h.jput(f"{AGENT}/settings.json", {"compaction": {"reserveTokens": 60000}})
h.sync_ctx("gufo")  # the mock reports 65536
assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == 16384 and json.load(open(f"{AGENT}/harness-profile.json"))["reserveTokens"] == 16384
h.jput(f"{AGENT}/settings.json", {"compaction": {"reserveTokens": 5000}})  # /tune: fits, not ours
h.sync_ctx("gufo")
assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == 5000
h.jput(f"{AGENT}/settings.json", {"compaction": {"reserveTokens": 60000}})
h.jput(f"{AGENT}/harness-profile.json", {"engine": "gufo", "model": "Qwen3-8B"})
h.sync_ctx("gufo")
assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == 16384
print("ok: compaction reserve, one rule for apply() and sync_ctx")

# a box without docker / systemd / procps (Ollama, vLLM, LM Studio, osmos: no container anywhere) used to raise
# FileNotFoundError out of ./harness status and up; tool() gives exit 127 and no output there
real_which = h.shutil.which
h.shutil.which = lambda n: None if n in ("docker", "systemctl", "bash") else real_which(n)  # bash: stop_sidecar would kill a real one
try:
    r = h.tool("docker", "ps")
    assert r.returncode == 127 and r.stdout == "" and r.stderr == "", r
    assert h.engine_containers("gufo") == [] and h.port_pids(1) == set() and h.strix_container(1) is False
    h.stop_sidecar()
    line = h.mem_line({"ollama": 11434}, False)
    assert ":11434" in line and "not ours" in line, line
finally:
    h.shutil.which = real_which
print("ok: no traceback without docker, systemctl or pkill")


def cli(*argv, **stubs):
    """harness.main() in-process on argv, the named helpers stubbed -> (exit code, output)."""
    saved = {k: getattr(h, k) for k in stubs}
    out, code = io.StringIO(), 0
    for k, v in stubs.items():
        setattr(h, k, v)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            sys.argv = ["harness", *argv]
            h.main()
    except SystemExit as e:
        out.write(e.code if isinstance(e.code, str) else "")  # sys.exit("message"): the interpreter prints it at exit, which this catches
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        for k, v in saved.items():
            setattr(h, k, v)
    return code, out.getvalue()


h.jput(f"{AGENT}/harness-profile.json", {"engine": "gufo", "provider": "gufo", "model": "Qwen3-8B", "npu": False, "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"})
h.jput(f"{AGENT}/settings.json", {})
execs, real_execvp = [], os.execvp
os.execvp = lambda *a: execs.append(a)
try:
    code, out = cli("detect")
    det = json.loads(out)
    assert code == 0 and {"hardware", "engines", "gguf", "docker", "pi"} <= set(det) and "gufo" in [e["engine"] for e in det["engines"]], out
    assert cli("model-info", "flash-next", "label") == (0, h.catalog()["flash-next"]["label"] + "\n") and cli("model-info", "nosuch", "label")[0] == 1
    code, out = cli("recommend", "--json")
    assert code == 0 and "recommendation" in json.loads(out), out
    assert cli("update-check", update_pref=lambda: "0", engine_update=lambda e: "MUST NOT PRINT") == (0, "")
    assert "9.9.9" in cli("update-check", update_pref=lambda: "1", engine_update=lambda e: "gufo 9.9.9 available")[1]
    assert cli("refresh", saved_engine=lambda: None)[0] != 0 and "not set up" in cli("refresh", saved_engine=lambda: None)[1]
    assert cli("refresh", saved_engine=lambda: "gufo", install_extensions=lambda *a, **k: True)[0] == 0
    assert cli("refresh", saved_engine=lambda: "gufo", install_extensions=lambda *a, **k: False)[0] == 1
    code, out = cli("status", mem_line=lambda *a: "gufo :8080 1 GiB", speed_text=lambda *a: "fast", custom_endpoint=lambda: None)
    assert code == 0 and re.search(r"^engine gufo .*:.* UP", out, re.M) and "speed: fast" in out and re.search(r"^memory: gufo :8080 1 GiB$", out, re.M), out
    GUFO = False  # the mock answers without owned_by=gufo: detect names it strata, and status says DOWN for gufo though the port answers
    code, out = cli("status", mem_line=lambda *a: "strata :8080 1 GiB", speed_text=lambda *a: "fast", custom_endpoint=lambda: None)
    assert code == 0 and re.search(r"^engine gufo .*:.* DOWN", out, re.M), out
    GUFO = True
    code, out = cli("monitor", "--once", monitor_cmd=lambda *a: ["halogen-top.sh", "--once"])
    assert code == 0 and execs == [("halogen-top.sh", ["halogen-top.sh", "--once"])], (code, out, execs)
    code, out = cli("up", install_extensions=lambda *a, **k: True, update_pref=lambda: "0", no_pi=lambda: False)
    assert code == 0 and "!" not in out, out  # gufo is up on the mock: nothing to start, the install refreshed, the window synced
    assert json.load(open(f"{AGENT}/settings.json"))["compaction"]["reserveTokens"] == 16384
    done = []
    code, out = cli("use", "gufo", install_extensions=lambda *a, **k: True, finish=lambda e, m, nt, launch=False: done.append((e, m)))
    assert code == 0 and done == [("gufo", "Qwen3-8B")], (code, out)
    code, out = cli("use", "gufo/nosuch", install_extensions=lambda *a, **k: True, finish=lambda *a, **k: None)
    assert code == 1 and "serves Qwen3-8B, not nosuch" in out, out
    code, out = cli("tune", finish=lambda e, m, nt, share=False: done.append(f"tuned {e} share={share}"))
    assert code == 0 and done[-1] == "tuned gufo share=True", (code, out)
    code, out = cli("config")  # no terminal: the choices line, no menu
    assert code == 0 and out.startswith("model ") and "\n" not in out.strip(), out
    code, out = cli("report", "--no-doctor")
    assert code == 0 and out.startswith("local-ai-harness report") and "engine:   gufo" in out, out
finally:
    os.execvp = real_execvp
    GUFO = False
# harness self-update: release tags only, a dirty tree is named not skipped, no-pi start.sh gets the daily notice
def run(f):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): f()
    return buf.getvalue()
def g(cwd, *a): return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, check=True).stdout.strip()
t = tempfile.mkdtemp(); work, clone = f"{t}/work", f"{t}/clone"
g(t, "init", "-q", "--bare", "-b", "main", f"{t}/o.git"); g(t, "clone", "-q", f"{t}/o.git", work)
def rel(msg, tag=None):
    open(f"{work}/f", "w").write(msg); g(work, "add", "-A"); g(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg)
    g(work, "push", "-q", "origin", "HEAD")
    if tag: g(work, "tag", tag); g(work, "push", "-q", "origin", tag)
rel("one", "v1.0.0"); g(t, "clone", "-q", f"{t}/o.git", clone)
real = h.REPO, h.AGENT, h.ask_yn, h.sys.stdin, h.notice
h.REPO, h.AGENT, h.sys.stdin = clone, tempfile.mkdtemp(), types.SimpleNamespace(isatty=lambda: True)
rel("wip")
assert h.harness_release() is None  # unreleased master commits are not offered
rel("two", "v1.10.0"); rel("three", "v1.9.0")
assert h.harness_release() == ("v1.10.0", 2), h.harness_release()  # version sort, not lexical
open(f"{clone}/dirty", "w").close()
out = run(h.harness_update_offer)
assert "local edits" in out and "v1.10.0" in out, out
os.remove(f"{clone}/dirty")
h.ask_yn = lambda *a, **k: False
assert "v1.10.0 is out (2 commit(s) newer)" in run(h.harness_update_offer) and open(f"{clone}/f").read() == "one"
notes = []; h.notice = notes.append
h.harness_release_notice(); h.harness_release_notice()  # second call: stamp is fresh, no second fetch or notice
assert notes == ["harness v1.10.0 is out: run ./setup.sh to update"], notes
h.REPO, h.AGENT, h.ask_yn, h.sys.stdin, h.notice = real
print("ok: detect, model-info, recommend, update-check, refresh, status, monitor, up, use, tune, config, report")

# want_share: asks with a menu once; declined is final; posted asks again only for a new engine version; the config toggle silences it
real = h.AGENT, h.sys.stdin, h.sys.stdout, h.installed_version, h.tui.choose, h.served_models
h.AGENT = tempfile.mkdtemp()
h.sys.stdin = h.sys.stdout = types.SimpleNamespace(isatty=lambda: True, write=lambda s: len(s), flush=lambda: None)
asked, choice = [], h.benchmarks.TUNE_ONLY
def fake_choose(q, options, yes=False, **kw):
    asked.append((q, options, kw))
    return choice
h.tui.choose = fake_choose
h.installed_version = lambda e: "v1"
assert h.want_share("halogen", "m") is False and h.want_share("halogen", "m") is False
assert len(asked) == 1, asked  # declined: never again on its own
assert asked[0][1] == [h.benchmarks.TUNE_ONLY, h.benchmarks.TUNE_SHARE] and "no identifying data" in " ".join(asked[0][2].get("notes", ())), asked[0]
h.want_share("halogen", "m", always=True); assert len(asked) == 2  # ./harness tune asks anyway
asked.pop()
k = h.hw_key("halogen", "m")
h.jput(f"{h.AGENT}/harness-share.json", {k: {"a": "posted", "ver": "v1"}})
h.want_share("halogen", "m"); assert len(asked) == 1  # posted, same version
h.installed_version = lambda e: "v2"
h.want_share("halogen", "m"); assert len(asked) == 2 and "v1 -> v2" in asked[1][2].get("notes", [""])[0], asked  # new version
h.jput(f"{h.AGENT}/harness-share.json", {k: {"a": "asked", "ver": "v2"}})
h.want_share("halogen", "m"); assert len(asked) == 3  # never answered: ask again
open(f"{h.AGENT}/harness-share-pref", "w").write("0\n")
h.jput(f"{h.AGENT}/harness-share.json", {})
h.want_share("halogen", "m"); assert len(asked) == 3  # config says off
os.remove(f"{h.AGENT}/harness-share-pref")
h.jput(f"{h.AGENT}/harness-share.json", {})
choice = h.benchmarks.TUNE_SHARE
assert h.want_share("halogen", "m", always=True) is True
# ask_post: viewing shows the exact post and asks again; the menu names the repo and the attestation
post_calls = []
seq = iter([h.benchmarks.POST_VIEW, h.benchmarks.POST_YES])
def fake_post_choose(q, options, yes=False, **kw):
    post_calls.append((q, options, kw))
    return next(seq)
h.tui.choose = fake_post_choose
saved_publish = h.publish_share
h.publish_share = lambda payload, table: "sent"
with contextlib.redirect_stdout(io.StringIO()) as post_out:
    assert h.ask_post({"x": 1}, "| table |") is True
assert "| table |" in post_out.getvalue() and "aic0d3r/local-ai-harness" in post_calls[0][0] and any(
    "measured on this machine" in n for n in post_calls[0][2].get("notes", ())) and len(post_calls) == 2
post_calls.clear()
h.tui.choose = lambda q, options, yes=False, **kw: post_calls.append((q, options, kw)) or h.benchmarks.POST_NO
assert h.ask_post({"x": 1}, "| table |") is False and len(post_calls) == 1
h.publish_share = saved_publish
# a yes: one share-v1 run feeds the probe (tune) and the post; no second probe
m = ({"decode": 80.0, "decode_prose": 55.0, "prefill": 2000.0, "depth": 16384, "shared": False, "runs": {"decode": [78.0, 80.0, 95.0]}}, "CIRU", "m", 0)
steps = []
saved_fns = {n: getattr(h, n) for n in ("share_measure", "share_post", "bench", "no_pi", "verified", "engine_ctx")}
saved_ws = h.benchmarks.want_share
h.benchmarks.want_share = lambda e, mo, always=False: True
h.share_measure, h.share_post = (lambda e, mo: steps.append("measure") or m), (lambda e, mo, x, notes=(), rows=(): steps.append("post"))
h.bench = lambda *a, **k: steps.append("bench")
h.engine_ctx, h.no_pi, h.verified = (lambda e: 0), (lambda: True), (lambda e: True)
class Tty(io.StringIO):
    def isatty(self): return True
with contextlib.redirect_stdout(Tty()) as out:
    h.finish("halogen", "m", False, share=True)
assert steps == ["measure", "post"], steps
t = h.jget(f"{h.AGENT}/harness-tuned.json")[h.hw_key("halogen", "m")]
assert (t["protocol"], t["decode_tps"], t["prefill_depth"], t["spread"]) == ("share-v1", 80.0, 16384, {}), t
assert "varied" not in out.getvalue()  # 78-95 across 3 different texts is by design, not noise
assert "t/s prefill (" not in out.getvalue(), out.getvalue()  # the community summary replaces the probe line
assert "prefill at 16K" in h.speed_line("halogen", "m", t)
for n, fn in saved_fns.items(): setattr(h, n, fn)
h.benchmarks.want_share = saved_ws
h.AGENT, h.sys.stdin, h.sys.stdout, h.installed_version, h.tui.choose, h.served_models = real
print("ok: share offer asks once, again on a new engine version, off by config")

# share payload: quant from the model id; ingest: validate, reporter, duplicates, outlier flag, medians, README block, /remove
fp = {"gpu": "RTX 4090", "memory": "24 GB VRAM", "cpu": "c", "ram": "64 GB", "os": "Linux 6.8", "power": "?"}
r = {"protocol": "share-v1", "status": "complete", "timing": "engine", "depth": 16384, "prompt_tokens": 16000, "prefill": 3000.5,
     "decode_at_depth": 80, "decode": 100, "decode_prose": 70, "runs": {"decode": [96, 100, 104], "decode_prose": [70, 66, 74]}, "when": "2026-12-01"}
assert h.share_payload(r, fp, "Ollama 0.12", "/m/Qwen3-8B-UD-Q4_K_XL.gguf", 32768)["quant"] == "UD-Q4_K_XL"
assert h.share_payload(r, fp, "CIRU", "ciru-inkling-2-mini", 0)["quant"] == "?"
assert [h.quant_in(n) for n in ("inkling-2-mini-sq-20", "x-gsq-rco-iq3_s", "qwen2.5:7b-q4_K_M", "m-NVFP4", "Qwen4-35B-A3B-Ciru-MASTERCLASS", "Qwen4-35B-A3B-Ciru-CROWN", "Qwen4-35B-A3B-CiruHalo-Fast102", "Mistral-5-Nano-Ciru-MASTERCLASS", "Mistral-5-Nano-Ciru-CROWN")] == ["SQ-20", "IQ3_S", "Q4_K_M", "NVFP4", "G4/G3+Q8_0", "G7U/G6U+Q8_0", "H32+IQ4_NL+Q8_0", "G4/G6U+MXFP4", "G7U+MXFP4"]
# power_profile: xe/i915 hwmon, lenovo firmware, intel-rapl-mmio before intel-rapl, amdgpu before xe
ps = tempfile.mkdtemp()
def pw(rel, val):
    p = os.path.join(ps, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(val)
assert h.benchmarks.power_profile(ps) == ""
pw("firmware/acpi/platform_profile", "balanced\n"); assert h.benchmarks.power_profile(ps) == "balanced"
pw("class/powercap/intel-rapl:0/constraint_0_power_limit_uw", "45000000\n"); assert h.benchmarks.power_profile(ps) == "45W"
pw("class/powercap/intel-rapl-mmio:0/constraint_0_power_limit_uw", "28000000\n"); assert h.benchmarks.power_profile(ps) == "28W"
pw("class/firmware-attributes/lenovo-wmi-other/attributes/ppt_pl1_spl/current_value", "65\n"); assert h.benchmarks.power_profile(ps) == "65W"
pw("class/firmware-attributes/asus-armoury/attributes/ppt_pl1_spl/current_value", "60\n"); assert h.benchmarks.power_profile(ps) == "60W"
pw("devices/platform/asus-nb-wmi/ppt_pl1_spl", "70\n"); assert h.benchmarks.power_profile(ps) == "70W"
pw("class/hwmon/hwmon0/name", "xe\n"); pw("class/hwmon/hwmon0/power1_max", "190000000\n"); assert h.benchmarks.power_profile(ps) == "190W"
pw("class/hwmon/hwmon1/name", "amdgpu\n"); pw("class/hwmon/hwmon1/power1_cap", "300000000\n"); assert h.benchmarks.power_profile(ps) == "300W"
# the server's own answer: a vLLM weights folder (CIRU: NVFP4), Ollama's /api/show, a llama.cpp-style model_path
qd = tempfile.mkdtemp(); json.dump({"quantization_config": {"quant_method": "modelopt", "quant_algo": "NVFP4"}}, open(f"{qd}/config.json", "w"))
real_http = h.http
def qhttp(answers):
    def f(url, body=None, timeout=3, key=None):
        for path, ans in answers.items():
            if url.endswith(path): return io.StringIO(json.dumps(ans))
        raise OSError("404")
    return f
h.http = qhttp({"/v1/models": {"data": [{"id": "m", "root": qd}]}}); assert h.server_quant("http://x", None, "m") == "NVFP4"
h.http = qhttp({"/api/show": {"details": {"quantization_level": "Q4_K_M"}}}); assert h.server_quant("http://x", None, "qwen3:8b") == "Q4_K_M"
h.http = qhttp({"/props": {"model_path": "/d/Inkling-2-Mini-SQ-20.strata"}}); assert h.server_quant("http://x", None, "m") == "SQ-20"
h.http = qhttp({}); assert h.server_quant("http://x", None, "m-UD-Q4_K_XL") == "UD-Q4_K_XL"  # nothing answers: the id
h.http = real_http
# no quant name: our engines fall back to what identifies their weights (osmos's pack, halogen's checkpoint)
real_run_out = h.run_out
h.run_out = lambda *a: {"--print-pack": "inkling-2-mini", "--print-ckpt": "/m/qwen38-flash-next-v2.hgn"}.get(a[-1], "")
assert (h.engine_weights("osmos", "?"), h.engine_weights("halogen", "?")) == ("osmos inkling-2-mini", "halogen qwen38-flash-next-v2.hgn")
assert (h.engine_weights("osmos", "NVFP4"), h.engine_weights("ciru", "?")) == ("NVFP4", "?")
h.run_out = real_run_out
assert "| 100 | 70 |" in h.share_row(r, fp, "Ollama", "q", 0)
assert h.share_payload(r, fp, "x", "q", 0)["weights"] == "?" and h.share_payload({**r, "weights": "abliterated"}, fp, "x", "q", 0)["weights"] == "abliterated"
assert h.share_payload({**r, "mtp": "1207"}, fp, "gufo v0.40.0", "qwen4-q4", 0)["mtp"] == "1207" and "mtp" not in h.share_payload(r, fp, "x", "q", 0)
open(h.WEIGHTS, "w").write("abliterated\n")  # the saved answer: has_abl (no build for that model) is the only thing that still says stock
assert h.weights_of("halogen", "qwen38-flash-next-v2.hgn") == "abliterated" and h.weights_of("llamacpp", "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf") == "stock" and \
    h.weights_of("halogen", "halogen-flint") == "stock"  # Flint on halogen is always stock: the catalog's served id keeps it off the default model
os.remove(h.WEIGHTS)
repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
wd = tempfile.mkdtemp(); open(f"{wd}/README.md", "w").write("a\n")
os.makedirs(f"{wd}/docs")
def ingest(num, payload, login="alice", comment=None):
    ev = {"issue": {"number": num, "user": {"login": login}, "body": f"row\n```json\n{json.dumps(payload)}\n```"}}
    if comment: ev["comment"] = comment
    open(f"{wd}/ev.json", "w").write(json.dumps(ev))
    p = subprocess.run([sys.executable, f"{repo}/scripts/bench-ingest.py"], cwd=wd, capture_output=True, text=True,
                       env={**os.environ, "GITHUB_EVENT_PATH": f"{wd}/ev.json"})
    return p.returncode, p.stdout.strip()
pay = h.share_payload(r, fp, "Ollama 0.12", "qwen-Q4_K_M", 32768)
assert ingest(1, pay) == (0, "") and ingest(1, pay)[0] == 4  # same issue twice
assert ingest(2, {**pay, "decode": 101})[1] == "decode is not the mean of runs.decode"
assert ingest(90, {**pay, "decode": 0, "runs": {**pay["runs"], "decode": [0.05]}}) == (3, "prefill and decode must be above 0")  # a zero speed never reaches the medians
assert ingest(3, {**pay, "status": "maybe"})[0] == 3 and ingest(4, {**pay, "gpu": ""})[0] == 3
# GitHub turns a bare URL into a link: none may reach the page the bot commits
assert ingest(91, {**pay, "gpu": "RTX 4090 drivers at https://evil.example/fix"}) == (3, "gpu: no links (://, www.)") and ingest(92, {**pay, "os": "see WWW.evil.example"})[0] == 3
slow = {**pay, "decode": 50, "runs": {**pay["runs"], "decode": [50, 50, 50]}}
assert ingest(5, pay, "bob")[0] == 0 and ingest(6, slow, "carol")[0] == 0 and ingest(7, {**pay, "status": "partial"}, "dan")[0] == 0
res, rd = open(f"{wd}/docs/COMMUNITY-RESULTS.md").read(), open(f"{wd}/README.md").read()
assert "### RTX 4090 — 24 GB VRAM" in res and "| Ollama 0.12 | qwen-Q4_K_M | Q4_K_M | 100 | 70 | 3000.5 | 80 | ? | 3 (1*) |" in res, res  # partial left out
assert res.count("(outlier)") == 1 and "@carol | [#6]" in res and "*(partial)*" in res and "| Status |" not in res
assert rd == "a\n"  # the README is nobody's to write through an issue
assert ingest(6, slow, "carol", {"body": "/remove", "user": {"login": "mallory"}, "author_association": "NONE"})[0] == 3
assert ingest(6, slow, "carol", {"body": "/remove", "user": {"login": "carol"}})[0] == 0
# a re-post of the same machine replaces its earlier run in the tables: n counts machines, the median uses the latest
fast = {**pay, "decode": 90, "runs": {**pay["runs"], "decode": [86, 90, 94]}}
assert ingest(8, fast)[0] == 0  # alice again (her first was #1)
res = open(f"{wd}/docs/COMMUNITY-RESULTS.md").read()
assert "| 95.0 | 70.0 | 3000.5 | 80.0 | ? | 2 |" in res and "[#1]" not in res and "[#8]" in res, res  # alice 90 (not 100) + bob 100
assert ingest(8, fast, "alice", {"body": "/remove", "user": {"login": "alice"}})[0] == 0
assert "[#1]" in open(f"{wd}/docs/COMMUNITY-RESULTS.md").read()  # her earlier run is back
assert "@carol" not in open(f"{wd}/docs/COMMUNITY-RESULTS.md").read() and len(open(f"{wd}/data/community-bench.jsonl").readlines()) == 3
# abliterated weights share the model id: their own line, and not a re-post of the stock run
assert ingest(9, {**fast, "weights": "abliterated"})[0] == 0 and ingest(10, {**pay, "weights": "tuned"})[0] == 3
res = open(f"{wd}/docs/COMMUNITY-RESULTS.md").read()
assert "| qwen-Q4_K_M (abliterated) | Q4_K_M | 90 |" in res and "[#1]" in res, res
# another MTP draft head is another model line: its own median row, never pooled with the other head's runs
assert ingest(11, {**fast, "mtp": "1204"})[0] == 0 and ingest(12, {**pay, "mtp": "12047"}) == (3, "mtp: four digits (MMDD of Qwen's MTP release) or ?")
res = open(f"{wd}/docs/COMMUNITY-RESULTS.md").read()
assert "| qwen-Q4_K_M (MTP 12-04) | Q4_K_M | 90 | 70 | 3000.5 | 80 | ? | 1 |" in res and "| qwen-Q4_K_M | Q4_K_M | 100.0 |" in res, res
print("ok: share payload and the community ingest (validate, flag, medians, README, /remove)")

# Regression checks for harness/scripts bug fixes:
# 1. weights_download_gb("gufo") counts shards 2..5
wd_dir = tempfile.mkdtemp(); open(f"{wd_dir}/s1-00001-of-00005.gguf", "w").write("x")
os.makedirs(f"{wd_dir}/top", exist_ok=True); open(f"{wd_dir}/top/s1-00001-of-00005.gguf", "w").write("x")
open(f"{wd_dir}/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf", "w").write("x")
real_wf = h.weights_file
h.weights_file = lambda e: f"{wd_dir}/top/s1-00001-of-00005.gguf"
assert h.weights_download_gb("gufo") == 112
for i in range(2, 6): open(f"{wd_dir}/top/s1-{i:05d}-of-00005.gguf", "w").write("x")
assert h.weights_download_gb("gufo") == 0
h.weights_file = real_wf

# 2. finish(..., no_tune=True) under --no-pi prints formatted engine name & port (no raw {ename(eng)} placeholder)
no_pi_buf = io.StringIO()
open(f"{h.AGENT}/harness-agent", "w").write("none\n")
real_v = h.verified; h.verified = lambda e: True
with contextlib.redirect_stdout(no_pi_buf):
    h.finish("gufo", "qwen3.8-flash-next", True)
h.verified = real_v
os.remove(f"{h.AGENT}/harness-agent")
np_out = no_pi_buf.getvalue()
assert "{ename(" not in np_out and f"gufo: http://127.0.0.1:{h.PROFILES['engines']['gufo']['port']}/v1" in np_out, np_out

# 3. plan_start("osmos", {}) stores the picked non-inkling-mini model id and cmd_setup formats its real size (160 GB)
saved_pm = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("inkling2-small\n")
real_sr = h.subprocess.run
h.subprocess.run = lambda a, **k: types.SimpleNamespace(returncode=1, stdout="")
plan = h.plan_start("osmos", {}, ask=False)
assert plan["osmos_pack"] == "inkling2-small", plan
setup_buf = io.StringIO()
real_cap, real_hw, real_det, real_up = h.capacity, h.hardware, h.detect, h.harness_update_offer
real_pick, real_sc, real_ag, real_once, real_yn, real_tty = h.pick_engine, h.ask_sidecar, h.ask_agent, h.ask_once, h.ask_yn, h.sys.stdin
h.detect = lambda: {"hardware": {"ram_gb": 128, "gpu": "amd", "npu": False}, "engines": [], "docker": True, "pi": True}
h.capacity = lambda: {"fast_gb": 120, "vram_gb": 4, "gpu_name": "Strix Halo", "disk_free_gb": 500}
h.harness_update_offer = lambda: None; h.ask_sidecar = lambda *a: None; h.ask_agent = lambda r=False: None; h.ask_once = lambda *a: False
h.pick_engine = lambda *a, **k: ("osmos", {"stop": [], "download": False, "weights": None, "osmos_pack": "inkling2-small"})
h.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
answers = iter([False, True])  # Continue? = no goes back to the menus, then yes runs
h.ask_yn = lambda q, *a, **k: next(answers, True)
with contextlib.redirect_stdout(setup_buf):
    try: h.cmd_setup(types.SimpleNamespace(yes=False, no_tune=True, reconfigure=False, verbose=False))
    except SystemExit: pass
h.subprocess.run, h.capacity, h.detect, h.harness_update_offer, h.ask_sidecar, h.ask_agent, h.ask_once, h.pick_engine, h.ask_yn, h.sys.stdin = (
    real_sr, real_cap, real_det, real_up, real_sc, real_ag, real_once, real_pick, real_yn, real_tty)
os.remove(h.MODEL_FILE) if saved_pm is None else open(h.MODEL_FILE, "w").write(saved_pm)
assert "160 GB" in setup_buf.getvalue() and "Inkling 2 Mini" not in setup_buf.getvalue() and "back to the menu" in setup_buf.getvalue(), setup_buf.getvalue()

# 3b. cmd_setup with osmos upgrade + osmos_pack runs --build-only upgrade before prepare_start (pack download)
order = []
saved_pm2 = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
open(h.MODEL_FILE, "w").write("qwen4-q4\n")
r2 = {k: getattr(h, k) for k in ("detect", "capacity", "harness_update_offer", "ask_sidecar", "ask_agent", "ask_once",
                                 "pick_engine", "install_extensions", "serena_languages", "prepare_start", "bring_up", "finish", "ask_yn")}
r2_up = (h.upkeep.update_offer, h.upkeep.run_upgrade, h.sys.stdin)
h.detect = lambda: {"hardware": {"ram_gb": 128, "gpu": "amd", "npu": False}, "engines": [], "docker": True, "pi": True}
h.capacity = lambda: {"fast_gb": 120, "vram_gb": 4, "gpu_name": "Strix Halo", "disk_free_gb": 500}
h.harness_update_offer = lambda: None; h.ask_sidecar = lambda *a: None; h.ask_agent = lambda r=False: None; h.ask_once = lambda *a: False
h.upkeep.update_offer = lambda e: "osmos v0.22.3 → v0.25.2"
h.pick_engine = lambda d, y, on_pick=None, **k: (on_pick and on_pick("osmos"), ("osmos", {"stop": [], "download": False, "weights": None, "osmos_pack": "qwen4-q4"}))[1]
h.install_extensions = lambda *a, **k: True; h.serena_languages = lambda: []
h.upkeep.run_upgrade = lambda e, indent="", args=(): order.append(("upgrade", e, args)) or True
h.prepare_start = lambda p, r, s=None: order.append(("prepare", p.get("osmos_pack"))) or True
h.bring_up = lambda d, e, p, y: order.append(("start", e)) or (e, "qwen4-q4")
h.finish = lambda *a, **k: order.append(("finish",))
h.ask_yn = lambda *a, **k: True; h.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
buf2 = io.StringIO()
try:
    with contextlib.redirect_stdout(buf2):
        h.cmd_setup(types.SimpleNamespace(yes=False, no_tune=True, reconfigure=False, verbose=False))
finally:
    for k, v in r2.items(): setattr(h, k, v)
    h.upkeep.update_offer, h.upkeep.run_upgrade, h.sys.stdin = r2_up
    os.remove(h.MODEL_FILE) if saved_pm2 is None else open(h.MODEL_FILE, "w").write(saved_pm2)
assert order == [("upgrade", "osmos", ("--build-only",)), ("prepare", "qwen4-q4"), ("start", "osmos"), ("finish",)], order
assert buf2.getvalue().index("upgrade osmos") < buf2.getvalue().index("download osmos's"), buf2.getvalue()

# 4. cmd_config toggling sidecar off calls stop_sidecar()
sc_calls = []
real_stop_sc, real_sc_up, real_ch, real_tui_tty, real_in_menu = h.stop_sidecar, h.sidecar_up, h.choose, h.sys.stdin, h.IN_MENU
h.stop_sidecar = lambda: sc_calls.append("stopped")
h.sidecar_up = lambda: True
picks = iter(["sidecar   on", "done"])
h.choose = lambda q, opts, *a, **k: next((o for o in opts if o.startswith("sidecar")), "done") if next(picks) != "done" else "done"
h.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
h.jput(f"{h.AGENT}/harness-profile.json", {"engine": "gufo", "model": "qwen3.8-flash-next"})
open(f"{h.AGENT}/harness-sidecar", "w").write("1\n")
try:
    with contextlib.redirect_stdout(io.StringIO()):
        h.cmd_config(types.SimpleNamespace())
finally:
    h.stop_sidecar, h.sidecar_up, h.choose, h.sys.stdin, h.IN_MENU = real_stop_sc, real_sc_up, real_ch, real_tui_tty, real_in_menu
assert sc_calls == ["stopped"], sc_calls

# 4b. ./harness config: after an engine switch the upgrade row names the new engine (it upgraded gufo on Strata's release)
cur = {"engine": "strata", "model": "m"}
mocks = [(h.common, "active", lambda: dict(cur)), (h.common, "update_pref", lambda: "1"), (h.upkeep, "engine_update", lambda e: f"{e} v1 → v2"),
         (h.upkeep, "upgrader", lambda e: "/x"), (h.upkeep, "installed_version", lambda e: "v1"), (h.upkeep, "rollback_pins", lambda e: {}),
         (h.upkeep, "prune_plans", lambda r: ({}, 0)), (h.upkeep, "weight_plan", lambda engs, live=None: []), (h.config_menu.versions, "stale", lambda *a, **k: []), (h._hw, "running_engines", lambda: []),
         (h._hw, "sidecar_up", lambda: False), (h._hw, "detect", lambda: {"engines": [{"engine": "halogen", "port": 8731, "models": []}]}),
         (h.tui, "ask_yn", lambda *a, **k: False), (h.sys, "stdin", types.SimpleNamespace(isatty=lambda: True))]
real_m = [(mod, n, getattr(mod, n)) for mod, n, _ in mocks]
real_own = {n: getattr(h, n) for n in ("pick_target", "install_extensions", "finish", "choose")}
for mod, n, f in mocks:
    setattr(mod, n, f)
h.pick_target = lambda d, yes, esc=None, engine_first=False: cur.update(engine="gufo") or ("gufo", "m")
h.install_extensions = h.finish = lambda *a, **k: None
menus = []
h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: menus.append(o) or (next(x for x in o if x.startswith("engine")) if len(menus) == 1 else esc)
try:
    with contextlib.redirect_stdout(io.StringIO()):
        h.cmd_config(None)
    up = [o for o in menus[1] if o.startswith("upgrade")]
    assert len(up) == 1 and "gufo v1 → v2" in up[0], menus[1]
    # 4c. vision on while its engine runs: a declined restart changes nothing (that server has no vision part for pi's images)
    saved_mf = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
    open(h.MODEL_FILE, "w").write("flash-next\n")
    open(h.common.VISION, "w").write("0\n")
    cur.update(engine="halogen", model="halogen-qwen3.8-flash-next")
    mj = {"providers": {"halogen": {"models": [{"id": "halogen-qwen3.8-flash-next", "input": ["text"]}]}}}
    h.jput(f"{h.AGENT}/models.json", mj)
    menus.clear()
    h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: menus.append(o) or (next(x for x in o if x.startswith("vision")) if len(menus) == 1 else esc)
    with contextlib.redirect_stdout(io.StringIO()):
        h.cmd_config(None)
    assert open(h.common.VISION).read() == "0\n" and h.jget(f"{h.AGENT}/models.json") == mj
    # a restart that stops the engine and fails to start it brings it back on the reverted setting, and pauses on the error
    saved_restart = {n: getattr(h, n) for n in ("ask_yn", "plan_start", "stop_engine", "start_engine", "detect")}
    h.ask_yn, h.plan_start = lambda q, d=False, notes=(): True, lambda e, r, ask_start=True, **kw: {"stop": []}
    starts, shown = [], []
    h.stop_engine = lambda e, r: True
    h.start_engine = lambda e, r, plan=None: starts.append((open(h.common.VISION).read(), h.common.ciru_preset())) or len(starts) > 1
    real_key, h.tui.key = h.tui.key, lambda: shown.append("key") or "\r"
    for engine, model, row in (("halogen", "halogen-qwen3.8-flash-next", "vision"), ("ciru", "Qwen4-35B-A3B-Ciru-MASTERCLASS", "preset")):
        cur.update(engine=engine, model=model)
        h.detect = lambda e=engine: {"engines": [{"engine": e, "port": 1, "models": []}]}
        open(h.MODEL_FILE, "w").write("qwen4-q4\n" if engine == "ciru" else "flash-next\n")
        h.jput(h.common.EXTRAS, {})
        before = h.common.ciru_preset()
        picks = iter([lambda o: next(x for x in o if x.lstrip().startswith(row))] +
                     [lambda o: next(x for x in o if not x.startswith(before + " "))] * (row == "preset"))
        h.choose = lambda q, o, y, esc=None, notes=(), headers=(), start=None: next(picks, lambda o: esc)(o)
        starts.clear()
        shown.clear()
        with contextlib.redirect_stdout(_Tty()):  # the pause only happens on a terminal
            h.cmd_config(None)
        assert len(starts) == 2 and shown, (row, starts, shown)
        if row == "vision":
            assert [v for v, _ in starts] == ["1\n", "0\n"], starts
        else:
            assert starts[0][1] != before and starts[1][1] == before, starts
    h.tui.key = real_key
    for n, f in saved_restart.items():
        setattr(h, n, f)
    cur.update(engine="halogen", model="halogen-qwen3.8-flash-next")
    os.remove(h.common.VISION)
    os.remove(h.MODEL_FILE) if saved_mf is None else open(h.MODEL_FILE, "w").write(saved_mf)
    # 4d. parallel row is always shown (unprobed -> auto (4), probed -> auto (N-1)) and offers 1..8
    cur.clear(); cur.update(engine="ciru", model="Qwen4-35B-A3B-Ciru-MASTERCLASS")
    if os.path.exists(h.common.EXTRAS): os.remove(h.common.EXTRAS)
    menus.clear()
    picks = iter(["parallel", "6", None])
    def _pick_par(q, o, y, esc=None, notes=(), headers=(), start=None):
        menus.append((q, o))
        want = next(picks)
        return esc if want is None else next(x for x in o if x.startswith(want))
    h.choose = _pick_par
    with contextlib.redirect_stdout(io.StringIO()):
        h.cmd_config(None)
    assert any(x.startswith("parallel") and "auto (4)" in x for x in menus[0][1]), menus[0][1]
    assert menus[1][1] == ["auto (4)   current", "1 (off)", "2", "3", "4", "5", "6", "7", "8"], menus[1][1]
    assert h.jget(h.common.EXTRAS)["parallel"] == 6
    cur["streams"] = 4
    h.jput(h.common.EXTRAS, {})
    menus.clear()
    picks = iter(["parallel", "8", None])
    with contextlib.redirect_stdout(io.StringIO()):
        h.cmd_config(None)
    assert any(x.startswith("parallel") and "auto (3)" in x for x in menus[0][1]), menus[0][1]
    assert menus[1][1] == ["auto (3)   current", "1 (off)", "2", "3", "4", "5", "6", "7", "8"], menus[1][1]
    assert h.jget(h.common.EXTRAS)["parallel"] == 8
    # 4e. 8-stream engine defaults auto to N-1 (7)
    cur["streams"] = 8
    h.jput(h.common.EXTRAS, {})
    menus.clear()
    picks = iter([None])
    with contextlib.redirect_stdout(io.StringIO()):
        h.cmd_config(None)
    assert any(x.startswith("parallel") and "auto (7)" in x for x in menus[0][1]), menus[0][1]
finally:
    for mod, n, f in real_m:
        setattr(mod, n, f)
    for n, f in real_own.items():
        setattr(h, n, f)

# 4f. gufo -j and strix-llama.cpp -np slot defaults & env overrides
assert '-j "$SESSIONS"' in open(f"{repo}/server/start-gufo-flashnext.sh").read()
assert 'GUFO_SESSIONS:-$DEF_SESS' in open(f"{repo}/server/start-gufo-flashnext.sh").read()
for _lf in ("server/start-qwen36.sh", "server/start-qwen38.sh", "server/start-flashnext.sh"):
    assert 'LLAMA_SLOTS:-' in open(f"{repo}/{_lf}").read(), _lf

# 5. STRATA_SOURCE=1 with no checkout cleanly returns empty from --print-run and --print-dir
se_dir = tempfile.mkdtemp()
se_env = dict(os.environ, HOME=se_dir, STRATA_DIR="", STRATA_SOURCE="1", PI_CODING_AGENT_DIR=f"{se_dir}/agent")
assert subprocess.run(["bash", f"{repo}/server/start-strata.sh", "--print-run"], env=se_env, capture_output=True, text=True).returncode == 0
assert subprocess.run(["bash", f"{repo}/server/start-strata.sh", "--print-dir"], env=se_env, capture_output=True, text=True).stdout.strip() == ""

# 6. usage-stats.py --json returns valid JSON without crashing
us_dir = tempfile.mkdtemp()
os.makedirs(f"{us_dir}/.pi/agent/sessions/s1")
open(f"{us_dir}/.pi/agent/sessions/s1/a.jsonl", "w").write(json.dumps({"timestamp": "2026-01-01T00:00:00Z", "message": {"role": "assistant", "content": []}}) + "\n")
ur = subprocess.run([sys.executable, f"{repo}/scripts/usage-stats.py", "--json"], env=dict(os.environ, HOME=us_dir, PI_CODING_AGENT_DIR=f"{us_dir}/.pi/agent"), capture_output=True, text=True)
assert ur.returncode == 0 and {"extensions_silent", "tool_calls_per_day"}.issubset(json.loads(ur.stdout)), (ur.returncode, ur.stdout, ur.stderr)

# 7. Hy4-Flash (Strata + Maya; osmos deprecated in v0.34.3) and GLM-5.3-Flash (Kyojin) wiring
assert h.catalog_id("hy4-flash-sq-64") == "hy4-flash-sq64"
assert h.catalog_id("hy4-flash-sq-128") == "hy4-flash-sq128"
assert h.catalog_id("glm-5.3-exl3") == "glm-5.3-flash"
assert h.catalog_id("Qwen3.8-Flash-Yamz") == "flash-next"
assert h.catalog_id("MiMo-2.6-EXL3") == "mimo-v2.6-flash"
assert h.entries.model_profile("MiMo-2.6-EXL3", h.PROFILES)["thinkingLevelMap"]["high"] is None  # MiMo's template only knows medium: high would turn thinking off
assert h.entries.model_profile("MiMo-2.6-EXL3", h.PROFILES)["thinkingLevelMap"]["off"] == "none"
assert h.entries.model_profile("MiMo-2.6-EXL3", h.PROFILES)["thinkingLevelMap"]["medium"] == "medium"
assert h.entries.model_profile("Qwen3.8-Flash-Yamz", h.PROFILES)["samplingParams"]["top_k"] == 20
assert h._model_env("kyojin", "mimo-v2.6-flash") == {"KYOJIN_FAMILY": "mimo-v2.6-flash"}
assert h.benchmarks.quant_in("glm-5.3-exl3") == "EXL3"

# route picks & Strata variant grouping for Hy4-Flash and GLM-5.3-Flash
r_map = h.PROFILES["routes"]
h_halo = {"ram_gb": 128, "gpu_name": "AMD Radeon 8060S (Strix Halo)", "gpu_vram_gb": 0, "npu": True}
h_desk = {"ram_gb": 64, "gpu_name": "NVIDIA RTX 4090", "gpu_vram_gb": 24, "npu": False}
halo_cap = {"gpu_name": h_halo["gpu_name"]}  # best_engine reads the GPU from cap, not from hw
assert h.best_engine(r_map["hy4-flash"], h_halo, halo_cap)["engine"] == "strata"
assert h.best_engine(r_map["hy4-flash"], h_desk)["engine"] == "strata"
assert h.best_engine(r_map["hy4-flash"], h_desk)["model"] == "hy4-flash-sq64"
assert h.best_engine(r_map["glm53-flash"], h_halo, halo_cap)["engine"] == "kyojin"
assert h.best_engine(r_map["glm53-flash"], {"ram_gb": 64, "gpu": "nvidia", "npu": False}, {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24})["engine"] == "maya"
assert not h.best_engine(r_map["glm53-flash"], {"ram_gb": 32, "gpu": "nvidia", "npu": False}, {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24})
hy_asked = []
real_ch_hy, real_hy_stdin, real_hy_hw, real_hy_cap = h.choose, h._hw.sys.stdin, h._hw.hardware, h._hw.capacity
h._hw.hardware = lambda: {"gpu": "amd", "ram_gb": 128, "mem_gb": 128, "npu": True, "cpus": 32}  # CI runners: no GPU, 15 GB
h._hw.capacity = lambda: {"gpu_name": "Strix Halo", "vram_gb": 0, "fast_gb": 124, "disk_free_gb": 500}
h.choose = lambda q, o, y, esc=None, notes=(), start=None: hy_asked.append((q, o)) or next(x for x in o if x.startswith("Hy4-Flash") or x.startswith("SQ-96"))
h._hw.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
try:
    assert h.ask_model("strata") is True and h.model_pref() == "hy4-flash-sq96", hy_asked
    assert [q for q, _ in hy_asked] == ["Which model for strata?", "Which Hy4-Flash for strata?"], hy_asked
    assert [o.split()[0] for o in hy_asked[1][1]] == ["SQ-64", "SQ-96", "SQ-128"], hy_asked[1][1]
finally:
    h.choose, h._hw.sys.stdin, h._hw.hardware, h._hw.capacity = real_ch_hy, real_hy_stdin, real_hy_hw, real_hy_cap

# osmos hy4-flash ignores abliterated weights setting
hy_env = dict(os.environ, HOME=se_dir, PI_CODING_AGENT_DIR=f"{se_dir}/agent", OSMOS_PACK="hy4-flash", OSMOS_WEIGHTS="abliterated")
assert subprocess.run(["bash", f"{repo}/server/start-osmos.sh", "--print-weights"], env=hy_env, capture_output=True, text=True).stdout.strip() == "stock"

# start-kyojin.sh flags, pack check, and disk guard
kd = tempfile.mkdtemp()
kbin = f"{kd}/bin"
os.makedirs(kbin)
for name, body in (("df", 'echo "Avail"; echo "  5G"\n'), ("hf", 'echo HF >> "$HOME/hf-calls"; exit 1\n'), ("docker", 'exit 1\n')):
    p = f"{kbin}/{name}"
    open(p, "w").write("#!/bin/sh\n" + body)
    os.chmod(p, 0o755)
k_env = dict(os.environ, HOME=kd, PI_CODING_AGENT_DIR=f"{kd}/agent", KYOJIN_MODELS=f"{kd}/models", PATH=f"{kbin}:{os.environ['PATH']}")
for k in ("KYOJIN_IMAGE", "KYOJIN_VERSION", "KYOJIN_FLOAT", "KYOJIN_MODEL_DIR"):
    k_env.pop(k, None)
img_pin = subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--print-image"], env=k_env, capture_output=True, text=True).stdout.strip()
assert img_pin.startswith("ghcr.io/yamz-labs/kyojin-glm@sha256:"), img_pin
img_flt = subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--print-image"], env=dict(k_env, KYOJIN_FLOAT="1"), capture_output=True, text=True).stdout.strip()
assert img_flt == "ghcr.io/yamz-labs/kyojin-glm:1.9.3", img_flt
mdir = subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--print-dir"], env=k_env, capture_output=True, text=True).stdout.strip()
assert mdir == f"{kd}/models/glm-5.3-flash"
assert subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--print-dir"], env=dict(k_env, KYOJIN_FAMILY="flash-next"), capture_output=True, text=True).stdout.strip() == f"{kd}/models/qwen38-flash-next-exl3"
assert subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--print-dir"], env=dict(k_env, KYOJIN_FAMILY="mimo-v2.6-flash"), capture_output=True, text=True).stdout.strip() == f"{kd}/models/mimo-v2.6-flash"
assert subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--print-model"], env=k_env, capture_output=True, text=True).stdout.strip() == mdir
assert subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--check"], env=k_env, capture_output=True, text=True).returncode == 1
r_sp = subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--install"], env=k_env, capture_output=True, text=True)
assert r_sp.returncode == 1 and "KYOJIN_MODELS=" in r_sp.stderr and not os.path.exists(f"{kd}/hf-calls"), (r_sp.returncode, r_sp.stderr)
r_cs = subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--check-space"], env=k_env, capture_output=True, text=True)
assert r_cs.returncode == 1 and "KYOJIN_MODELS=" in r_cs.stderr, (r_cs.returncode, r_cs.stderr)
os.makedirs(mdir)
open(f"{mdir}/config.json", "w").write('{"model_type": "glm4_moe"}\n')
open(f"{mdir}/model.safetensors.index.json", "w").write(json.dumps({"weight_map": {"a": "part1.safetensors", "b": "part2.safetensors"}}))
open(f"{mdir}/part1.safetensors", "w").write("x")
assert subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--check"], env=k_env, capture_output=True, text=True).returncode == 1
open(f"{mdir}/part2.safetensors", "w").write("y")
assert subprocess.run(["bash", f"{repo}/server/start-kyojin.sh", "--check"], env=k_env, capture_output=True, text=True).returncode == 0
assert h.upkeep.ENGINE_REPOS["kyojin"] == "ghcr.io/yamz-labs/kyojin-glm"
assert h.upgrader("kyojin") and h.upgrader("kyojin").endswith("upgrade-kyojin.sh")
_k_eh, _k_http = h.engine_have, h.http
h.engine_have = lambda e: "1.9.3"
h.http = lambda url, *a, **k: __import__("io").BytesIO(b'{"tag_name": "v1.9.4", "html_url": "https://github.com/Yamz-Labs/kyojin/releases/tag/v1.9.4"}')
assert h.engine_update("kyojin") == "Kyojin v1.9.3 → v1.9.4 · notes: https://github.com/Yamz-Labs/kyojin/releases/tag/v1.9.4", h.engine_update("kyojin")
h.engine_have, h.http = _k_eh, _k_http
assert "kyojin" in h.upkeep.ROLLBACK_PINS and h.upkeep.current_images("kyojin") == [img_pin]

# plan_start + prepare_start for kyojin
real_run, real_yn, real_free, real_eng_mod = h.subprocess.run, h.tui.ask_yn, h.common.free_gb, h.common.engine_model
seen_kj = []
h.tui.ask_yn = lambda msg, default=False, notes=(): seen_kj.append(("yn", msg)) or True
h.common.free_gb = lambda *_: 200
h.common.engine_model = lambda e: "glm-5.3-flash" if e == "kyojin" else real_eng_mod(e)
def fake_kj_run(cmd, *a, **k):
    seen_kj.append(cmd)
    if "--check" in cmd:
        return types.SimpleNamespace(returncode=1, stdout="", stderr="")
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")
h.subprocess.run = fake_kj_run
try:
    kj_plan = h.plan_start("kyojin", {}, ask_start=False)
    assert kj_plan and kj_plan.get("kyojin_install") is True, kj_plan
    assert any("GLM-5.3-Flash" in x[1] for x in seen_kj if isinstance(x, tuple)), seen_kj
    assert h.prepare_start(kj_plan, {}) is True
    assert any("--install" in cmd for cmd in seen_kj if isinstance(cmd, list)), seen_kj
    # too little disk: plan_start stops before the download question, not after Continue?
    seen_kj.clear()
    h.subprocess.run = lambda cmd, *a, **k: seen_kj.append(cmd) or types.SimpleNamespace(returncode=1, stdout="", stderr="")
    assert h.plan_start("kyojin", {}, ask_start=False) is None
    assert not any(isinstance(x, tuple) for x in seen_kj) and any("--check-space" in cmd for cmd in seen_kj), seen_kj
finally:
    h.subprocess.run, h.tui.ask_yn, h.common.free_gb, h.common.engine_model = real_run, real_yn, real_free, real_eng_mod
print("ok: regression checks for download/setup/config/strata-source/usage-stats/hy4/kyojin fixes")

# shared compatible GGUF detection across harness dirs, Strata data dir, and HF cache snapshots
sw = tempfile.mkdtemp()
sw_env = {**os.environ, "HOME": sw, "XDG_CACHE_HOME": f"{sw}/.cache", "HF_HUB_CACHE": f"{sw}/hf-hub", "STRATA_DATA": f"{sw}/strata-data"}
# 1. partial shard 1 only in Strata dir is NOT treated as complete weights; complete shards in LLMBench ARE found
os.makedirs(f"{sw}/strata-data/Strata-data/models/qwen4-35b-a3b")
open(f"{sw}/strata-data/Strata-data/models/qwen4-35b-a3b/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "w").close()
saved_env = {k: os.environ.get(k) for k in ("HOME", "XDG_CACHE_HOME", "HF_HUB_CACHE", "STRATA_DATA")}
os.environ.update({k: sw_env[k] for k in saved_env})
try:
    assert h._hw.find_shared_gguf("qwen4-q4") == "" and not h._hw.has_weights("strata", "qwen4-q4")
    # a Strata family folder holds each size it built: only those count as on disk
    ink = f"{sw}/strata-data/Strata-data/models/inkling-2-mini"
    os.makedirs(ink)
    open(f"{ink}/Inkling-2-Mini-SQ-20.strata.done", "w").close()
    assert h._hw.has_weights("strata", "inkling2-mini") and not h._hw.has_weights("strata", "inkling2-mini-sq15")
    # Flint 1.1 on halogen: the launcher's flint-v1.1-int4/ folder and its five files
    os.makedirs(f"{sw}/models/flint-v1.1-int4")
    assert not h._hw.has_weights("halogen", "flint-q4")
    for i in range(5):
        open(f"{sw}/models/flint-v1.1-int4/model-0000{i}.safetensors", "w").close()
    assert h._hw.has_weights("halogen", "flint-q4")
    # complete shards in HF cache snapshot: detected across strata, gufo, llamacpp
    snap = f"{sw}/hf-hub/models--unsloth--Qwen4-35B-A3B-GGUF/snapshots/abc123/UD-Q4_K_XL"
    os.makedirs(snap)
    for i in (1, 2):
        open(f"{snap}/Qwen4-35B-A3B-UD-Q4_K_XL-0000{i}-of-00002.gguf", "w").close()
    assert h._hw.find_shared_gguf("qwen4-q4").startswith(snap)
    assert all(h._hw.has_weights(e, "qwen4-q4") for e in ("strata", "gufo", "llamacpp"))
    q4_row = next(r for r in h.model_rows(["qwen4-q4"], "strata", "")[0])
    assert "on disk" in q4_row and "~40 GB" not in q4_row, q4_row
finally:
    for k, v in saved_env.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
# 2. start-qwen36.sh prefers complete shards over a partial dir and finds HF cache snapshots
r_hf = subprocess.run(["bash", f"{repo}/server/start-qwen36.sh", "--print-model"], capture_output=True, text=True,
                      env={**sw_env, "LLAMACPP_FAMILY": "qwen4-q4"}).stdout.strip()
assert r_hf == f"{snap}/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", r_hf
# 3. start-strata.sh mounts the HF repo root with MODEL_PATH=/models/snapshots/... so relative blobs/ symlinks resolve
fake_bin = f"{sw}/bin"; os.makedirs(fake_bin)
open(f"{fake_bin}/docker", "w").write('#!/bin/sh\n[ "$1" = run ] && echo "DOCKER_RUN $*"\nexit 0\n')
os.chmod(f"{fake_bin}/docker", 0o755)
r_st = subprocess.run(["bash", f"{repo}/server/start-strata.sh"], capture_output=True, text=True,
                      env={**sw_env, "PATH": f"{fake_bin}:{os.environ['PATH']}", "STRATA_DIR": "", "STRATA_SOURCE": "0", "STRATA_IMAGE": "ghcr.io/niko1221/strata:test", "STRATA_MODEL": "qwen4-q4"})
assert "reusing existing weights:" in r_st.stdout and "-e MODEL_PATH=/models/snapshots/abc123/UD-Q4_K_XL" in r_st.stdout and f"-v {sw}/hf-hub/models--unsloth--Qwen4-35B-A3B-GGUF:/models:ro" in r_st.stdout, r_st.stdout + r_st.stderr
assert "-e PRESET=harness-qwen4-q4" in r_st.stdout, r_st.stdout + r_st.stderr  # per-model preset: Strata refuses another model's saved launch
print("ok: shared compatible GGUF detection and Strata MODEL_PATH reuse")

# ---------- per-engine pack label/size, weight-reuse note, and setup step progress ----------
assert h.common.engine_model_label("osmos", "qwen4-q4") == "Qwen4-35B-A3B, UD-Q4_K_M + BF16 Engram"
assert h.common.engine_download_gb("osmos", "qwen4-q4") == 65
assert h.common.engine_model_label("gufo", "qwen4-q4") == "Qwen4-35B-A3B, UD-Q4_K_XL"
assert h.common.engine_download_gb("gufo", "qwen4-q4") == 40
assert h.common.engine_model_label("halogen", "qwen4-q4") == "Qwen4-35B-A3B, ht4"
assert h.common.engine_model_label("halogen", "flint-q4") == "Flint 40B A2.5B, int4"
assert h.common.engine_download_gb("halogen", "flint-q4") == 25
# when UD-Q4_K_XL is on disk, osmos/halogen note it cannot be reused; gufo/strata/llamacpp reuse it
saved_env2 = {k: os.environ.get(k) for k in sw_env}
try:
    os.environ.update(sw_env)
    assert h._hw.other_weights_note("osmos", "qwen4-q4") == "separate from UD-Q4_K_XL on disk"
    assert h._hw.other_weights_note("halogen", "qwen4-q4") == "separate from UD-Q4_K_XL on disk"
    assert h._hw.other_weights_note("gufo", "qwen4-q4") == ""
finally:
    for k, v in saved_env2.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
# StepTracker + format_sub_prefix + fmt_elapsed
assert h.tui.fmt_elapsed(4.2) == "4s" and h.tui.fmt_elapsed(83) == "1m 23s"
assert h.tui.format_sub_prefix("[1/2] checking out v0.25.2") == "  · checking out v0.25.2"
assert h.tui.format_sub_prefix("  fetch qwen4") == "    fetch qwen4"
assert h.tui.format_sub_prefix("  [Hugging Face] 3% · 1.5 / 45.5 GB") == "  [Hugging Face] 3% · 1.5 / 45.5 GB"
assert h.tui.format_sub_prefix("  [ModelScope] 10%") == "  [ModelScope] 10%"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    st = h.tui.StepTracker([("a", "first step"), ("b", "second step")])
    st.say("a")
    st.say("b")
    st.fail()
out_steps = buf.getvalue()
assert "[1/2] first step" in out_steps and "✓ done (" in out_steps and "[2/2] second step" in out_steps and "✗ failed (" in out_steps, out_steps
# choices_items uses per-engine pack labels (CIRU MASTERCLASS, halogen ht4), not the shared UD-Q4_K_XL label
had_m = open(h.MODEL_FILE).read() if os.path.exists(h.MODEL_FILE) else None
try:
    open(h.MODEL_FILE, "w").write("qwen4-q4\n")
    assert "model Qwen4-35B-A3B, Ciru MASTERCLASS" in h.choices_items("ciru"), h.choices_items("ciru")
    assert "model Qwen4-35B-A3B, ht4" in h.choices_items("halogen"), h.choices_items("halogen")
finally:
    if had_m is None:
        os.path.exists(h.MODEL_FILE) and os.remove(h.MODEL_FILE)
    else:
        open(h.MODEL_FILE, "w").write(had_m)
# stop prompt only mentions the ling-tiny sidecar when it is actually running
prompts_seen = []
saved_sc = (h._hw.sidecar_up, h.tui.ask_yn)
try:
    h.tui.ask_yn = lambda q, d=False, notes=(): prompts_seen.append(q) or False
    h._hw.sidecar_up = lambda: False
    h.plan_start("ciru", {"osmos": {"engine": "osmos", "port": 18752, "models": ["m"]}})
    h._hw.sidecar_up = lambda: True
    h.plan_start("ciru", {"osmos": {"engine": "osmos", "port": 18752, "models": ["m"]}})
finally:
    h._hw.sidecar_up, h.tui.ask_yn = saved_sc
assert len(prompts_seen) == 2 and "ling-tiny" not in prompts_seen[0] and "ling-tiny" in prompts_seen[1], prompts_seen
print("ok: per-engine pack metadata, weight-reuse note, and StepTracker progress")

# parallel streams: the probe stops at the first doubling that adds under 15%; the profile carries the count to the subagent tool
asked, prog = [], []
rate = lambda table: lambda b: asked.append(b) or table[b]
assert h.benchmarks.pick_streams(rate({1: 100, 2: 104}), progress=prog.append) == (1, 100) and asked == [1, 2] and prog == [1, 2]  # one slot: never tries 4
assert h.benchmarks.pick_streams(rate({1: 95, 2: 150, 4: 190, 8: 200})) == (4, 190)
assert h.benchmarks.pick_streams(rate({1: 95, 2: 150, 4: 190, 8: 240})) == (8, 240)
assert h.benchmarks.auto_parallel("llamacpp", 8) == 7 and h.benchmarks.auto_parallel("llamacpp", 4) == 3 and h.benchmarks.auto_parallel("llamacpp", 1) == 1
assert h.benchmarks.auto_parallel("osmos", 8) == 4 and h.benchmarks.auto_parallel("osmos", 4) == 3 and h.benchmarks.auto_parallel("osmos", 1) == 1
assert h.benchmarks.parallel_line("llamacpp", {"streams": 1, "streams_tps": 100.0}) == ""
assert "8 streams -> 366.5 t/s total (45.8/stream)" in h.benchmarks.parallel_line("llamacpp", {"streams": 8, "streams_tps": 366.5})
assert "subagents auto=7" in h.benchmarks.parallel_line("llamacpp", {"streams": 8, "streams_tps": 366.5})
h.jput(os.path.join(h.AGENT, "harness-profile.json"), {})
h.apply("llamacpp", "Qwen3-8B", {"streams": 4})
assert h.jget(os.path.join(h.AGENT, "harness-profile.json"))["streams"] == 4
h.apply("llamacpp", "Qwen3-8B", {})
assert "streams" not in h.jget(os.path.join(h.AGENT, "harness-profile.json"))

# finish(..., share=True) prints share summary BEFORE parallel rows BEFORE ask_post
saved_ord = (h.benchmarks.share_measure, h.benchmarks.want_share, h.benchmarks.aggregate_tps,
             h.benchmarks.fingerprint, h.benchmarks.ask_post, h.common.no_pi, h.verified, h._hw.engine_ctx)
try:
    events = []
    m_ord = ({"protocol": "share-v1", "status": "complete", "timing": "engine", "depth": 16384, "prompt_tokens": 16000,
              "prefill": 3363.7, "decode_at_depth": 140.6, "decode": 155.1, "decode_prose": 123.4,
              "runs": {"decode": [155.1], "decode_prose": [123.4]}, "when": "2026-12-14", "weights": "stock", "shared": False},
             "llamacpp v1", "Qwen3-8B", 65536)
    h.benchmarks.want_share = lambda e, mo, always=False: True
    h.benchmarks.share_measure = lambda e, mo: m_ord
    h.benchmarks.aggregate_tps = lambda e, mo, b, tokens=256: {1: 155.1, 2: 248.0, 4: 312.0, 8: 366.5}[b]
    h.benchmarks.fingerprint = lambda: {"gpu": "Test GPU", "memory": "128 GB unified", "cpu": "c", "ram": "128 GB", "os": "Linux 6.12", "power": "120W"}
    def fake_ask_post(payload, table):
        events.append("ask_post")
        return False
    h.benchmarks.ask_post = fake_ask_post
    h.common.no_pi, h.verified, h._hw.engine_ctx = (lambda: True), (lambda e: True), (lambda e: 65536)
    with contextlib.redirect_stdout(io.StringIO()) as out_ord:
        h.finish("llamacpp", "Qwen3-8B", False, share=True)
    txt_ord = out_ord.getvalue()
    i_sum, i_par = txt_ord.index("155.1 t/s writing code"), txt_ord.index("8 streams -> 366.5 t/s total (45.8/stream)")
    assert i_sum < i_par and events == ["ask_post"], (i_sum, i_par, events, txt_ord)
finally:
    (h.benchmarks.share_measure, h.benchmarks.want_share, h.benchmarks.aggregate_tps,
     h.benchmarks.fingerprint, h.benchmarks.ask_post, h.common.no_pi, h.verified, h._hw.engine_ctx) = saved_ord

# bench_streams & ./harness bench --streams: auto stops early, explicit runs all, bad args & --share --streams rejected
saved_bs = (h.benchmarks.aggregate_tps, h.benchmarks.power_profile, h.common.active, h._hw.served_models)
try:
    bs_calls = []
    def fake_agg(eng, mid, b, tokens=256):
        if tokens == 64: return 100.0  # warm-up
        bs_calls.append(b)
        return {1: 100.0, 2: 105.0, 4: 180.0}[b]
    h.benchmarks.aggregate_tps = fake_agg
    h.benchmarks.power_profile = lambda: "120W"
    r_auto = h.benchmarks.bench_streams("llamacpp", "Qwen3-8B", runs=2, counts=None)
    assert list(r_auto["streams"]) == [1, 2] and (r_auto["best"], r_auto["best_tps"]) == (1, 100.0) and bs_calls == [1, 1, 2, 2], (r_auto, bs_calls)
    bs_calls.clear()
    r_exp = h.benchmarks.bench_streams("llamacpp", "Qwen3-8B", runs=1, counts=[1, 4])
    assert list(r_exp["streams"]) == [1, 4] and (r_exp["best"], r_exp["best_tps"]) == (4, 180.0) and r_exp["streams"][4]["per_stream"] == 45.0, r_exp
    h.common.active = lambda: {"engine": "llamacpp", "model": "Qwen3-8B"}
    h._hw.served_models = lambda port, eng=None: ["Qwen3-8B"]
    for bad in (types.SimpleNamespace(share=True, streams="auto", runs=1),
                types.SimpleNamespace(share=False, streams="0", runs=1),
                types.SimpleNamespace(share=False, streams="abc", runs=1)):
        try:
            h.benchmarks.cmd_bench(bad); raise AssertionError(f"must reject {bad}")
        except SystemExit:
            pass
    with contextlib.redirect_stdout(io.StringIO()) as out_bs:
        h.benchmarks.cmd_bench(types.SimpleNamespace(share=False, streams="1,4", runs=1, depths="2048"))
    assert "4 streams" in out_bs.getvalue() and "180.0 t/s total" in out_bs.getvalue() and "45.0/stream" in out_bs.getvalue(), out_bs.getvalue()
finally:
    (h.benchmarks.aggregate_tps, h.benchmarks.power_profile, h.common.active, h._hw.served_models) = saved_bs
# bench output: a row per depth, a mark only on noisy cells, change against the last comparable run
_bf = os.path.join(h.AGENT, "harness-bench.json")
_saved_bf = h.jget(_bf, {})
_run = lambda when, code, **kw: {"protocol": "bench-v1", "engine": "osmos", "model": "m", "when": when, "power": "70W", "shared": False, "weights": "stock",
    "median": {"decode_code": code, "decode_prose": 20.0, "prefill_2048": 300.0, "decode_code_at_2048": 25.0},
    "spread": {"decode_code": 1.0, "decode_prose": 0.5, "prefill_2048": 60.0, "decode_code_at_2048": 0.5}, **kw}
h.jput(_bf, {})
assert h.benchmarks.remember("a", _run("d1", 40.0)) is None
h.benchmarks.remember("b", _run("d2", 10.0, shared=True))  # slowed by another client: never a baseline
h.benchmarks.remember("c", _run("d3", 10.0, weights="abliterated"))
_prev = h.benchmarks.remember("d", _run("d4", 50.0))
assert _prev["when"] == "d1", _prev
with contextlib.redirect_stdout(io.StringIO()) as _o:
    h.benchmarks.print_bench(_run("d4", 50.0), _prev)
_l = _o.getvalue().splitlines()
assert _l[1].split() == ["~0", "-", "50.0", "t/s", "(+25%)", "20.0", "t/s", "(same)"], _l
assert _l[2].split() == ["2K", "300.0", "t/s", "(same)", "*", "25.0", "t/s", "(same)", "-"] and "since d1" in _o.getvalue(), _l
_sr = {"protocol": "share-v1", "status": "complete", "depth": 16384, "when": "d"}
h.benchmarks.remember_share(_sr, "osmos 0.1", "m")
assert "engine" not in _sr and h.benchmarks.remember("z", {**_sr, "engine": "osmos 0.2", "model": "m"}) and not h.benchmarks.remember("y", {**_sr, "engine": "Ollama 1", "model": "m"})
h.jput(_bf, _saved_bf)
print("ok: parallel stream probe, bench --streams, and profile")

# osmos DeepSeek-V4.1-Flash abliterated support and consistent hw_key
assert h.common.has_abl("osmos", "deepseek") is True
assert h._hw.hw_key("osmos", "osmos-osmos-evo", "abliterated", "deepseek") == h._hw.hw_key("osmos", "osmos-osmos-evo", "abliterated", "flash-next")

# --no-pi finish() writes harness-profile.json before calling verified(eng)
order = []
prof_path = os.path.join(h.AGENT, "harness-profile.json")
if os.path.exists(prof_path): os.remove(prof_path)
saved_fin = (h.common.no_pi, h.verified)
try:
    h.common.no_pi = lambda: True
    def fake_verified(eng):
        order.append(("verified", os.path.exists(prof_path), h.jget(prof_path).get("engine")))
        return True
    h.verified = fake_verified
    h.finish("osmos", "osmos-model", True)
finally:
    h.common.no_pi, h.verified = saved_fin
assert order == [("verified", True, "osmos")], order

# has_weights() covers ciru inkling2-mini/tess-4.5, gufo inkling2-mini, and kyojin glm-5.3-flash
hw_tmp = tempfile.mkdtemp()
try:
    saved_env3 = {k: os.environ.get(k) for k in ("CIRU_MODELS", "GUFO_MODELS_DIR", "KYOJIN_MODEL_DIR")}
    try:
        os.environ["CIRU_MODELS"] = os.path.join(hw_tmp, "ciru")
        os.environ["GUFO_MODELS_DIR"] = os.path.join(hw_tmp, "gufo")
        os.environ["KYOJIN_MODEL_DIR"] = os.path.join(hw_tmp, "kyojin")
        assert h._hw.has_weights("ciru", "inkling2-mini") is False
        assert h._hw.has_weights("ciru", "tess-4.5") is False
        assert h._hw.has_weights("gufo", "inkling2-mini") is False
        assert h._hw.has_weights("kyojin", "glm-5.3-flash") is False
        os.makedirs(os.path.join(hw_tmp, "ciru", "Inkling-2-Mini-CIRU-Halo-Agent-gfx1151"), exist_ok=True)
        open(os.path.join(hw_tmp, "ciru", "Inkling-2-Mini-CIRU-Halo-Agent-gfx1151", "model-00001-of-00001.safetensors"), "w").write("x")
        os.makedirs(os.path.join(hw_tmp, "ciru", "Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151"), exist_ok=True)
        open(os.path.join(hw_tmp, "ciru", "Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151", "model-00001-of-00001.safetensors"), "w").write("x")
        os.makedirs(os.path.join(hw_tmp, "gufo", "inkling2"), exist_ok=True)
        open(os.path.join(hw_tmp, "gufo", "inkling2", "inkling2-mini.gguf"), "w").write("x")
        os.makedirs(os.path.join(hw_tmp, "kyojin"), exist_ok=True)
        open(os.path.join(hw_tmp, "kyojin", "config.json"), "w").write("{}")
        open(os.path.join(hw_tmp, "kyojin", "model.safetensors.index.json"), "w").write("{}")
        assert h._hw.has_weights("ciru", "inkling2-mini") is True
        assert h._hw.has_weights("ciru", "tess-4.5") is True
        assert h._hw.has_weights("gufo", "inkling2-mini") is True
        assert h._hw.has_weights("kyojin", "glm-5.3-flash") is True
        os.environ.pop("KYOJIN_MODEL_DIR", None)
        os.environ["KYOJIN_MODELS"] = os.path.join(hw_tmp, "kyojin-base")
        assert h._hw.has_weights("kyojin", "flash-next") is False
        assert h._hw.has_weights("kyojin", "mimo-v2.6-flash") is False
        for sub in ("qwen38-flash-next-exl3", "mimo-v2.6-flash"):
            os.makedirs(os.path.join(hw_tmp, "kyojin-base", sub), exist_ok=True)
            open(os.path.join(hw_tmp, "kyojin-base", sub, "config.json"), "w").write("{}")
            open(os.path.join(hw_tmp, "kyojin-base", sub, "model.safetensors.index.json"), "w").write("{}")
        assert h._hw.has_weights("kyojin", "flash-next") is True
        assert h._hw.has_weights("kyojin", "mimo-v2.6-flash") is True
    finally:
        os.environ.pop("KYOJIN_MODELS", None)
        for k, v in saved_env3.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

    # find-gguf CLI resolves shared GGUF with --allow-incomplete and --dir
    fg_dir = os.path.join(hw_tmp, "fg")
    os.makedirs(fg_dir, exist_ok=True)
    fg_file = os.path.join(fg_dir, "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf")
    open(fg_file, "w").write("gguf")
    fg_env = dict(os.environ, HOME=hw_tmp, HF_HUB_CACHE=os.path.join(hw_tmp, "hf"), STRATA_DATA=os.path.join(hw_tmp, "strata"))
    r_fg = subprocess.run([sys.executable, os.path.join(h.REPO, "setup", "harness.py"), "find-gguf", "qwen4-q4", "--dir", fg_dir, "--allow-incomplete"],
                          env=fg_env, capture_output=True, text=True, check=True)
    assert r_fg.stdout.strip() == fg_file, r_fg.stdout
    r_fg_strict = subprocess.run([sys.executable, os.path.join(h.REPO, "setup", "harness.py"), "find-gguf", "qwen4-q4", "--dir", fg_dir],
                                 env=fg_env, capture_output=True, text=True)
    assert r_fg_strict.stdout.strip() == "", r_fg_strict.stdout  # shard 2 missing without --allow-incomplete

    # update-qwen4-mtp.sh splits a `#!/usr/bin/env python3` shebang cleanly instead of execing it as one filename
    fake_bin = os.path.join(hw_tmp, "bin")
    os.makedirs(fake_bin, exist_ok=True)
    fake_hf = os.path.join(fake_bin, "hf")
    open(fake_hf, "w").write("#!/usr/bin/env python3\nimport sys\nprint('FAKE_HF', sys.argv[1:])\n")
    os.chmod(fake_hf, 0o755)
    # Create a tiny fake shard so update-qwen4-mtp.sh reaches the python3 step (and fails on missing gguf_new_metadata, NOT `No such file or directory` on `/usr/bin/env python3`)
    mtp_dir = os.path.join(hw_tmp, "qwen4")
    os.makedirs(os.path.join(mtp_dir, "UD-Q4_K_XL"), exist_ok=True)
    open(os.path.join(mtp_dir, "UD-Q4_K_XL", "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf"), "wb").write(b"GGUF")
    open(os.path.join(mtp_dir, "UD-Q4_K_XL", "Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf"), "wb").write(b"GGUF")
    env_mtp = dict(os.environ, PATH=fake_bin + ":" + os.environ.get("PATH", ""), HF_BIN=fake_hf)
    r_mtp = subprocess.run(["bash", os.path.join(h.REPO, "scripts", "update-qwen4-mtp.sh"), mtp_dir],
                           env=env_mtp, capture_output=True, text=True)
    assert "/usr/bin/env python3: No such file or directory" not in r_mtp.stderr, r_mtp.stderr

    # Newly wired models + dropped deprecated osmos packs: launchers, catalog_id, has_weights
    assert "flash-next-ud-iq3_xxs" not in h.catalog()
    assert "osmos" not in h.catalog()["deepseek"]["engines"] and "osmos" not in h.catalog()["hy4-flash"]["engines"]
    assert h.catalog_id("deepseek41") == "deepseek-1214-gufo" and h.catalog_id("deepseek41-q2") == "deepseek-1214-gufo-q2"
    assert h.catalog_id("nemochonk-nano-95b-a7b-q4") == "mistral-5-nano" and h.catalog_id("qwen4-q8") == "qwen4-q8"
    assert h.catalog_id("halogen-qwen3.8-27b") == "qwen38-27b" and h.catalog_id("inkling-2-mini") == "inkling2-mini"  # the preview image's id (model card)
    assert h.catalog_id("Mistral-5-Nano-Ciru-MASTERCLASS") == "mistral-5-nano" and h.catalog_id("Mistral-5-Nano-Ciru-CROWN") == "mistral-5-nano-crown"
    assert h.catalog_id("maya-glm-5.3-maya-xs") == "glm-5.3" and h.catalog_id("maya-glm-5.3-ud-iq2_m") == "glm-5.3"
    assert h.catalog_id("ling-3.2-air-sq-96") == "ling-3.2-air-sq96" and h.catalog_id("MiMo-2.6-EXL3") == "mimo-v2.6-flash"
    assert h.catalog_id("qwen4-35b-a3b-compact") == "qwen4-compact" and h.catalog_id("qwen4-35b-a3b-balanced") == "qwen4-balanced"
    # gufo-managed models: DeepSeek-1214 (streamed + DSpark + mmproj + -j 1), NemoChonk-Nano (MTP + mmproj), Qwen4 Q8 (DFlash2 + mmproj)
    gd_new = os.path.join(hw_tmp, "gufo-new")
    os.makedirs(os.path.join(gd_new, "deepseek41"), exist_ok=True)
    open(os.path.join(gd_new, "deepseek41", "DeepSeek-V4.1-Flash-1214-DSpark-draft-Q2K-Q4K.gguf"), "wb").write(b"x")
    open(os.path.join(gd_new, "deepseek41", "mmproj-BF16.gguf"), "wb").write(b"x")
    os.makedirs(os.path.join(gd_new, "nemochonk-nano-95b-a7b-q4"), exist_ok=True)
    open(os.path.join(gd_new, "nemochonk-nano-95b-a7b-q4", "mtp-NemoChonk-Nano-95B-A7B-Preview-Q8_0.gguf"), "wb").write(b"x")
    open(os.path.join(gd_new, "nemochonk-nano-95b-a7b-q4", "mmproj-BF16.gguf"), "wb").write(b"x")
    fake_gbin = os.path.join(hw_tmp, "gbin")
    os.makedirs(fake_gbin, exist_ok=True)
    open(os.path.join(fake_gbin, "docker"), "w").write('#!/bin/sh\n[ "$1" = ps ] || echo "$*"\n')
    os.chmod(os.path.join(fake_gbin, "docker"), 0o755)
    g_env = dict(os.environ, GUFO_MODELS_DIR=gd_new, GUFO_CTX="65536", PATH=fake_gbin + ":" + os.environ["PATH"])
    g_ds = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-gufo-flashnext.sh")],
                          env=dict(g_env, GUFO_FAMILY="deepseek-1214-gufo"), capture_output=True, text=True).stdout
    assert "-m deepseek41" in g_ds and "--stream-experts" in g_ds and "--speculative dspark" in g_ds and "-j 1" in g_ds and "--mmproj /models/deepseek41/mmproj-BF16.gguf" in g_ds, g_ds
    g_m5 = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-gufo-flashnext.sh")],
                          env=dict(g_env, GUFO_FAMILY="mistral-5-nano"), capture_output=True, text=True).stdout
    assert "-m nemochonk-nano-95b-a7b-q4" in g_m5 and "--speculative mtp" in g_m5 and "--mmproj /models/nemochonk-nano-95b-a7b-q4/mmproj-BF16.gguf" in g_m5, g_m5
    # halogen Qwen3.8-27B and Inkling 2 Mini preview
    h27_dir = os.path.join(hw_tmp, "hal27"); os.makedirs(h27_dir, exist_ok=True)
    open(os.path.join(h27_dir, "qwen38-27b-ht4.hgn"), "wb").write(b"x")
    open(os.path.join(h27_dir, "qwen38-27b-vision.hgn"), "wb").write(b"x")
    h27_out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-halogen.sh")],
                             env=dict(os.environ, HALOGEN_FAMILY="qwen38-27b", HALOGEN_27B_DIR=h27_dir, PATH=fake_gbin + ":" + os.environ["PATH"]),
                             capture_output=True, text=True).stdout
    assert "HALOGEN_CHECKPOINT=/models/qwen38-27b-ht4.hgn" in h27_out and "HALOGEN_VISION_TOWER=1" in h27_out, h27_out
    assert "HALOGEN_CTX=262144" in h27_out and "HALOGEN_KV_SLOTS=4" in h27_out, h27_out
    q4h_dir = os.path.join(hw_tmp, "halq4"); os.makedirs(q4h_dir, exist_ok=True)
    open(os.path.join(q4h_dir, "qwen4-35b-a3b-ht4.hgn"), "wb").write(b"x")
    q4h_env = dict(os.environ, HALOGEN_FAMILY="qwen4-q4", HALOGEN_QWEN4_DIR=q4h_dir, HALOGEN_WEIGHTS="stock", HALOGEN_KV_SLOTS="6", PATH=fake_gbin + ":" + os.environ["PATH"])
    q4h_out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-halogen.sh")], env=q4h_env, capture_output=True, text=True).stdout
    assert "HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht4.hgn" in q4h_out and "HALOGEN_CTX=262144" in q4h_out and "HALOGEN_KV_SLOTS=6" in q4h_out, q4h_out
    q4ht5_dir = os.path.join(hw_tmp, "halq4ht5"); os.makedirs(q4ht5_dir, exist_ok=True)
    open(os.path.join(q4ht5_dir, "qwen4-35b-a3b-ht5.hgn"), "wb").write(b"x")
    q4ht5_env = dict(os.environ, HALOGEN_FAMILY="qwen4-ht5", HALOGEN_QWEN4_HT5_DIR=q4ht5_dir, HALOGEN_DRAFTER="mtp", HALOGEN_KV_SLOTS="6", PATH=fake_gbin + ":" + os.environ["PATH"])
    q4ht5_out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-halogen.sh")], env=q4ht5_env, capture_output=True, text=True).stdout
    assert "HALOGEN_CHECKPOINT=/models/qwen4-35b-a3b-ht5.hgn" in q4ht5_out and "HALOGEN_MODEL_ID=halogen-qwen4-35b-a3b-ht5" in q4ht5_out and "HALOGEN_DRAFTER=mtp" in q4ht5_out and "HALOGEN_KV_SLOTS=6" in q4ht5_out, q4ht5_out
    os.environ["HALOGEN_QWEN4_HT5_DIR"] = q4ht5_dir
    assert h.has_weights("halogen", "qwen4-ht5")
    os.environ.pop("HALOGEN_QWEN4_HT5_DIR", None)
    # already up: its log is followed, as on Flash-Next; a second docker run would fail on the port
    up_bin = os.path.join(hw_tmp, "upbin"); os.makedirs(up_bin, exist_ok=True)
    open(os.path.join(up_bin, "docker"), "w").write('#!/bin/sh\ncase "$1" in ps) echo c1 ;; inspect) echo ghcr.io/peonist-ai/halogen-flash-server:x ;; *) echo "docker $*" ;; esac\n')
    os.chmod(os.path.join(up_bin, "docker"), 0o755)
    q4h_out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-halogen.sh")], env=dict(q4h_env, PATH=up_bin + ":" + os.environ["PATH"]), capture_output=True, text=True).stdout
    assert "docker logs -f c1" in q4h_out and "docker run" not in q4h_out, q4h_out
    hink_dir = os.path.join(hw_tmp, "halink"); os.makedirs(hink_dir, exist_ok=True)
    for fn in ("inkling2-mini.hgn", "inkling2-mini-mtp.hgn", "inkling2-mini-mtp-vmap.bin", "inkling2-mini-vision.hgn"):
        open(os.path.join(hink_dir, fn), "wb").write(b"x")
    hink_out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-halogen.sh")],
                              env=dict(os.environ, HALOGEN_FAMILY="inkling2-mini", HALOGEN_INKLING_DIR=hink_dir, PATH=fake_gbin + ":" + os.environ["PATH"]),
                              capture_output=True, text=True).stdout
    assert "0.20.7-inkling-preview@sha256:89fea1e2" in hink_out and "HALOGEN_VISION_TOWER=1" in hink_out, hink_out
    # Kyojin multi-model dispatch (Flash-Next -> qwen, MiMo -> mimo)
    for kfam, kdir, kmod in (("flash-next", "qwen38-flash-next-exl3", "qwen"), ("mimo-v2.6-flash", "mimo-v2.6-flash", "mimo")):
        kp = os.path.join(hw_tmp, "ky", kdir); os.makedirs(kp, exist_ok=True)
        open(os.path.join(kp, "config.json"), "w").write("{}")
        open(os.path.join(kp, "model.safetensors.index.json"), "w").write('{"weight_map":{"a":"w.safetensors"}}')
        open(os.path.join(kp, "w.safetensors"), "wb").write(b"x")
        ko = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-kyojin.sh")],
                            env=dict(os.environ, KYOJIN_FAMILY=kfam, KYOJIN_MODELS=os.path.join(hw_tmp, "ky"), KYOJIN_CACHE_DIR=os.path.join(hw_tmp, "kc"), PATH=fake_gbin + ":" + os.environ["PATH"]),
                            capture_output=True, text=True).stdout
        assert f"KYOJIN_MODEL={kmod}" in ko and f"-v {kp}:/models:ro" in ko, ko
    # CIRU Mistral 5 Nano MASTERCLASS & CROWN
    cm5_dir = os.path.join(hw_tmp, "ciru_m5")
    for fam, pkg, files, preset in (
        ("mistral-5-nano", "Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS", ("nemochonk-base.safetensors", "nemochonk-masterclass-v2-dense.safetensors", "nemochonk-mx.safetensors", "nemochonk-phead128k-g4.safetensors", "nemochonk-vision.safetensors"), "masterclass-dsa-mtp2-1m-c8"),
        ("mistral-5-nano-crown", "Mistral-5-Nano-95B-A7B-Ciru-CROWN", ("nemochonk-base.safetensors", "nemochonk-crown-dense.safetensors", "nemochonk-mx.safetensors", "nemochonk-blk40-g4.safetensors", "nemochonk-phead128k-g4.safetensors", "nemochonk-vision.safetensors"), "crown-dsa-mtp2-1m-c8"),
    ):
        mp = os.path.join(cm5_dir, pkg, "parameter"); os.makedirs(mp, exist_ok=True)
        open(os.path.join(cm5_dir, pkg, "model.json"), "w").write("{}")
        for fn in files:
            open(os.path.join(mp, fn), "wb").write(b"x")
        lv = os.path.join(hw_tmp, "lv5"); os.makedirs(os.path.join(lv, "bin"), exist_ok=True)
        open(os.path.join(lv, "bin", "loom-serve"), "w").write('#!/bin/sh\necho "$*"\n')
        os.chmod(os.path.join(lv, "bin", "loom-serve"), 0o755)
        co = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-ciru.sh")],
                            env=dict(os.environ, CIRU_FAMILY=fam, CIRU_MODELS=cm5_dir, CIRU_LOOM_VENV=lv),
                            capture_output=True, text=True).stdout
        assert f"--preset={preset}" in co and "--model=./model.json" in co, co
    # strix-llama.cpp Qwen3.8-27B
    l27 = os.path.join(hw_tmp, "LLMBench", "models", "qwen38-27b"); os.makedirs(l27, exist_ok=True)
    open(os.path.join(l27, "Qwen3.8-27B-UD-Q4_K_XL.gguf"), "wb").write(b"x")
    open(os.path.join(l27, "Qwen3.8-27B-DFlash2-Q4_K_M.gguf"), "wb").write(b"x")
    open(os.path.join(l27, "mmproj-BF16.gguf"), "wb").write(b"x")
    l27_out = subprocess.run(["bash", os.path.join(h.REPO, "server", "start-qwen36.sh")],
                             env=dict(os.environ, LLAMACPP_FAMILY="qwen38-27b", HOME=hw_tmp, QWEN36_GGUF="", PATH=fake_gbin + ":" + os.environ["PATH"]),
                             capture_output=True, text=True).stdout
    assert "-m /models/Qwen3.8-27B-UD-Q4_K_XL.gguf --alias qwen3.8-27b" in l27_out and "--spec-type dflash" in l27_out and "-mm /models/mmproj-BF16.gguf" in l27_out, l27_out
finally:
    shutil.rmtree(hw_tmp, ignore_errors=True)
print("ok: audit regression checks")

# ---- audit: switching engines (consent, stopping what is really there, loading containers, unattended pick, saved answers)
def _proc(out="", rc=0): return subprocess.CompletedProcess((), rc, out, "")


@contextlib.contextmanager
def _patched(**stubs):
    saved = {n: getattr(h, n) for n in stubs}
    try:
        for n, v in stubs.items():
            setattr(h, n, v)
        yield
    finally:
        for n, v in saved.items():
            setattr(h, n, v)


# [use-consent] no terminal and no --yes: `use` of a down engine stops and downloads nothing (docs/SETUP.md)
ran, real_in = [], h.sys.stdin
with _patched(detect=lambda: {"engines": []}, plan_start=lambda e, r, **kw: {"stop": ["halogen"], "download": True, "weights": None},
              prepare_start=lambda *a: ran.append("prepare") or True, bring_up=lambda d, e, p, y, mod="", esc=None: (e, "m"),
              install_extensions=lambda *a, **k: ran.append("wire") or True, finish=lambda *a, **k: ran.append("finish"), sidecar_up=lambda: False):
    h.sys.stdin = io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            h.cmd_use(types.SimpleNamespace(target="gufo", yes=False, no_tune=True, verbose=False))
        raise AssertionError(f"ran without consent: {ran}")
    except SystemExit as e:
        assert "nothing changed" in str(e) and "--yes" in str(e) and not ran, (e, ran)
    finally:
        h.sys.stdin = real_in

# [stop] stopping an engine: the list of what runs is a snapshot, docker can fail, Maya takes minutes
box, kills, clock = {}, [], [0.0]


def _fake_tool(*a, **k):
    if a[0] == "ss":
        up = box["listen"] and not (kills and clock[0] >= box["free_after"])
        return _proc('LISTEN 0 1 127.0.0.1:8080 users:(("x",pid=4242,fd=3))\n' if up else "")
    return _proc(rc=box["stop_rc"] if a[:2] == ("docker", "stop") else 0)


def _stop(**state):
    box.update(listen=False, free_after=0, cids=[[]], stop_rc=0, at="gufo")
    box.update(state); kills.clear(); clock[0] = 0.0
    with contextlib.redirect_stdout(io.StringIO()):
        return h.stop_engine("gufo", {})


real_kill, real_sleep = os.kill, time.sleep
with _patched(tool=_fake_tool, engine_containers=lambda e: box["cids"].pop(0) if len(box["cids"]) > 1 else box["cids"][0],
              engine_at=lambda p: box["at"], gtt_gb=lambda: 0, mem_after_stop=lambda: ""):
    os.kill, time.sleep = (lambda p, s: kills.append(p)), (lambda s: clock.__setitem__(0, clock[0] + s))
    try:
        assert _stop() is True and not kills, "it already exited: nothing to stop, the switch goes on"
        assert _stop(listen=True, at="llama-server", free_after=1) is False and not kills, "another server on :8080 was killed"
        assert _stop(listen=True, free_after=150) is True and kills == [4242], "Maya needs up to 150 s to let go"
        assert _stop(cids=[["c1"]], stop_rc=1) is False, "docker stop failed and the container still runs"
        assert _stop(cids=[["c1"], []], stop_rc=1) is True, "the container ended by itself meanwhile"
        # a failed stop: the caller's list (stopped_note reads it) keeps only what did stop
        box.update(cids=[["c1"]], stop_rc=1)
        stops = ["gufo"]
        with contextlib.redirect_stdout(io.StringIO()):
            assert h.prepare_start({"stop": stops, "download": False, "weights": None}, {}) is False and stops == [], stops
    finally:
        os.kill, time.sleep = real_kill, real_sleep

# [loading] a container still loading answers no HTTP: it is stopped all the same, or two models load
with _patched(engine_containers=lambda e: ["c1"] if e == "gufo" else [], maya_installed=lambda: True, sidecar_up=lambda: False):
    with contextlib.redirect_stdout(io.StringIO()):
        plan = h.plan_start("maya", {}, ask_start=False, ask=False)
    assert plan["stop"] == ["gufo"], plan["stop"]

# [unattended] setup --yes / no terminal keeps the saved engine while it runs; halogen first only without one
up2 = {"engines": [{"engine": e, "port": 0, "models": ["m"]} for e in ("ollama", "gufo", "halogen")]}
with _patched(saved_engine=lambda: "gufo"):
    assert h.pick_engine(up2, True) == ("gufo", None), h.pick_engine(up2, True)
with _patched(saved_engine=lambda: None):
    assert h.pick_engine(up2, True) == ("halogen", None)

# [answers] a cancelled wizard puts back its own keys only: sandbox and taint_gate set meanwhile stay
real_agent, h.AGENT = h.AGENT, tempfile.mkdtemp()
ex = f"{h.AGENT}/harness-extras.json"
real_ex, h.common.EXTRAS = h.common.EXTRAS, ex
try:
    h.jput(ex, {"voice": False})
    snap = h.snapshot_answers()
    h.jput(ex, {"voice": True, "ciru_preset": "64gb", "sandbox": "off", "taint_gate": "ask"})
    h.restore_answers(snap)
    assert h.jget(ex) == {"voice": False, "sandbox": "off", "taint_gate": "ask"}, h.jget(ex)
    os.remove(ex)
    snap = h.snapshot_answers()  # no file yet: what the wizard created goes again
    h.jput(ex, {"voice": True})
    h.restore_answers(snap)
    assert not os.path.exists(ex)
    # the answer to a question is added to the file as it is after the question, not before it
    real_in = h.sys.stdin
    with _patched(ask_yn=lambda q, *a, **k: h.jput(ex, {"sandbox": "off"}) or True):
        h.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
        try:
            assert h.ask_once("voice", "?", False) is True and h.jget(ex) == {"sandbox": "off", "voice": True}, h.jget(ex)
        finally:
            h.sys.stdin = real_in
finally:
    h.AGENT, h.common.EXTRAS = real_agent, real_ex
print("ok: use asks before stopping, stop_engine stops only what is there, loading containers, saved engine, own answers")
