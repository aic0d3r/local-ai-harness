"""python3 tests/test_maya.py - Project Maya wiring: profile/catalog mapping, variant choice, launcher flags, ablation,
detection, install plan, prune inventory and monitor selection (no GPU, no real Maya)."""
import http.server, json, os, subprocess, sys, tempfile, threading, types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
T = tempfile.mkdtemp()
os.environ.update(HOME=T, PI_CODING_AGENT_DIR=f"{T}/agent", MAYA_DIR=f"{T}/maya")
os.makedirs(os.environ["PI_CODING_AGENT_DIR"])
sys.path.insert(0, os.path.join(ROOT, "setup"))
import harness as h

# profile, catalog and served-id mapping
assert h.PROFILES["engines"]["maya"]["provider"] == "maya" and h.PROFILES["engines"]["maya"]["script"] == "server/start-maya.sh"
CAT = h.catalog()
assert "maya" in CAT["glm-5.3-flash"]["engines"] and CAT["glm-5.3-flash"]["maya"] == "glm-maya-s"
assert [o["id"] for o in CAT["glm-5.3-flash"]["maya_opts"]] == ["glm-maya-xs", "glm-maya-s24", "glm-maya-s", "glm-maya-m", "glm-maya-l"]
assert [o["id"] for o in CAT["hy4-flash"]["maya_opts"]] == ["hy4-flash-maya-xs", "hy4-flash-maya-s", "hy4-flash-maya-m", "hy4-flash-maya-l"]
assert "maya" in CAT["deepseek-1214-maya-xs"]["engines"] and CAT["deepseek-1214-maya-xs"]["maya_cfg"] == "maya-deepseek-1214-maya-xs.json"
assert [o["id"] for o in CAT["deepseek-1214-maya-xs"]["maya_opts"]] == ["deepseek-1214-maya-xs", "deepseek-1214-maya-s", "deepseek-1214-maya-m"]
assert "maya" in CAT["mistral-5-nano"]["engines"] and CAT["mistral-5-nano"]["maya"] == "nemochonk-maya-l" and CAT["mistral-5-nano"]["maya_cfg"] == "maya-nemochonk-maya-l.json"
assert [o["id"] for o in CAT["mistral-5-nano"]["maya_opts"]] == ["nemochonk-maya-s", "nemochonk-maya-m", "nemochonk-maya-l"]
assert h.catalog_id("maya-maya-s-v2-iq2_xxs") == "glm-5.3-flash"
assert h.catalog_id("maya-glm-maya-s") == "glm-5.3-flash"
assert h.catalog_id("maya-maya-s24") == "glm-5.3-flash"
assert h.catalog_id("maya-hy4-flash-maya-l") == "hy4-flash"
assert h.catalog_id("maya-deepseek-1214-maya-xs") == "deepseek-1214-maya-xs"
assert h.catalog_id("maya-deepseek-1214-maya-s") == "deepseek-1214-maya-xs"
assert h.catalog_id("maya-deepseek-1214-maya-m") == "deepseek-1214-maya-xs"
assert h.catalog_id("maya-nemochonk-maya-l") == "mistral-5-nano"
assert h.catalog_id("maya-nemochonk-maya-m") == "mistral-5-nano"
assert h.catalog_id("maya-nemochonk-maya-s") == "mistral-5-nano"
assert h.catalog_id("maya-minimax-maya-xs") == "minimax-m3.1-flash"
assert h.catalog_id("maya-inkling-2-mini") == "inkling2-mini"
assert h.catalog_id("maya-qwen4-ud-q4_k_xl") == "qwen4-q4"
for mid, params in (("maya-maya-s-v2-iq2_xxs", {"temperature": 1.0, "top_p": 0.95}),
                    ("maya-deepseek-1214-maya-xs", {"temperature": 0.9, "top_p": 0.95}),
                    ("maya-hy4-flash-maya-s", {"temperature": 0.9, "top_p": 1.0}),
                    ("maya-nemochonk-maya-l", {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005}),
                    ("maya-nemochonk-maya-m", {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005}),
                    ("maya-nemochonk-maya-s", {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005})):
    mp = h.entries.model_profile(mid)
    assert mp["reasoning"] and mp["samplingParams"] == params, (mid, mp)
assert h._hw.engine_title("maya", "maya-maya-s-v2-iq2_xxs") == "maya · GLM-5.3-Flash"

# hardware-aware size choice: GLM XS/S24/S/M/L and Hy4 XS/S/M/L
def mt(model, ram, vram, name="RTX 4090"):
    return h._hw.maya_target(model, {"gpu": "nvidia", "ram_gb": ram, "mem_gb": ram},
                             {"gpu_name": name, "vram_gb": vram, "fast_gb": vram})
assert mt("glm-5.3-flash", 64, 24)["id"] == "glm-maya-xs"
assert mt("glm-5.3-flash", 104, 24)["id"] == "glm-maya-s24"
assert mt("glm-5.3-flash", 96, 32)["id"] == "glm-maya-s"
assert mt("glm-5.3-flash", 112, 48)["id"] == "glm-maya-m"
assert mt("glm-5.3-flash", 128, 64)["id"] == "glm-maya-l"
assert mt("hy4-flash", 40, 16)["id"] == "hy4-flash-maya-xs"
assert mt("hy4-flash", 48, 24)["id"] == "hy4-flash-maya-s"
assert mt("hy4-flash", 64, 24)["id"] == "hy4-flash-maya-m"
assert mt("hy4-flash", 96, 24)["id"] == "hy4-flash-maya-l"
assert mt("deepseek-1214-maya-xs", 128, 32)["id"] == "deepseek-1214-maya-xs"
assert mt("deepseek-1214-maya-xs", 160, 32)["id"] == "deepseek-1214-maya-s"
assert mt("deepseek-1214-maya-xs", 192, 32)["id"] == "deepseek-1214-maya-m"
assert mt("mistral-5-nano", 32, 16)["id"] == "nemochonk-maya-s"
assert mt("mistral-5-nano", 32, 24)["id"] == "nemochonk-maya-m"
assert mt("mistral-5-nano", 64, 24)["id"] == "nemochonk-maya-l"

# desktop recommendation picks Maya for big models (about 128 GB VRAM+RAM), Strata stays for small cards / 128 GB VRAM Flash-Next
rec = h.recommend({"gpu": "nvidia", "ram_gb": 96, "npu": False},
                  {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 32, "fast_gb": 32, "disk_free_gb": 500})
assert rec["engine"] == "maya" and rec["model"] == "glm-5.3-flash" and rec["quant"] == "Maya-S", rec
rec = h.recommend({"gpu": "nvidia", "ram_gb": 48, "npu": False},
                  {"gpu_name": "NVIDIA RTX 4060", "vram_gb": 16, "fast_gb": 16, "disk_free_gb": 500})
assert rec["engine"] == "maya" and rec["model"] == "hy4-flash" and rec["quant"] == "Maya-XS", rec
rec = h.recommend({"gpu": "nvidia", "ram_gb": 64, "npu": False},
                  {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 24, "fast_gb": 24, "disk_free_gb": 500})
assert rec["engine"] == "strata" and rec["model"] == "inkling2-mini", rec
rec = h.recommend({"gpu": "nvidia", "ram_gb": 64, "npu": False},
                  {"gpu_name": "NVIDIA RTX 4090", "vram_gb": 128, "fast_gb": 128, "disk_free_gb": 500})
assert rec["engine"] == "strata" and rec["model"].startswith("flash-next"), rec

# checkout: launcher --print-* read the saved model's config; has_weights follows it
MDIR = os.environ["MAYA_DIR"]
os.makedirs(MDIR)
open(f"{MDIR}/maya.py", "w").write("# fake\n")
open(f"{MDIR}/maya.sh", "w").write("#!/bin/sh\necho \"$@\"\n")
open(f"{MDIR}/setup.sh", "w").write("#!/bin/sh\nexit 0\n")
open(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json", "w").write(json.dumps({"args": ["--model", "/x/m.gguf"]}))
open(f"{MDIR}/run-maya-maya-s-v2-iq2_xxs.sh", "w").write("#!/bin/sh\n")
START = os.path.join(ROOT, "server", "start-maya.sh")
def launch(*a, **env):
    return subprocess.run(["bash", START, *a], capture_output=True, text=True, env={**os.environ, **env})
assert launch("--print-dir").stdout.strip() == MDIR
assert launch("--print-config").stdout.strip().endswith("maya-maya-s-v2-iq2_xxs.json")
assert launch("--print-run").stdout.strip().endswith("run-maya-maya-s-v2-iq2_xxs.sh")
assert launch("--print-model").stdout.strip() == "/x/m.gguf"
assert launch("--print-tag").stdout.strip() == "1.2.36"
assert launch("--check").returncode == 0
assert h._hw.has_weights("maya", "glm-5.3-flash")
assert launch("--print-run", MAYA_MODEL="minimax-m3.1-flash").stdout.strip() == ""
assert launch("--check", MAYA_MODEL="minimax-m3.1-flash").returncode == 1
out = launch("x", MAYA_PORT="18088").stdout.strip()
assert out == f"--config {MDIR}/maya-maya-s-v2-iq2_xxs.json --port 18088", out
# model-info exposes the dynamic variant fields scripts use
assert subprocess.run(["python3", os.path.join(ROOT, "setup/harness.py"), "model-info", "glm-5.3-flash", "maya_cfg_default"],
                      capture_output=True, text=True, env=os.environ).stdout.strip() == "maya-maya-s-v2-iq2_xxs.json"
assert subprocess.run(["python3", os.path.join(ROOT, "setup/harness.py"), "model-info", "glm-5.3-flash", "maya_ablate"],
                      capture_output=True, text=True, env=os.environ).stdout.strip() == "1"
assert subprocess.run(["python3", os.path.join(ROOT, "setup/harness.py"), "model-info", "hy4-flash", "maya_ablate"],
                      capture_output=True, text=True, env=os.environ).stdout.strip() == "0"

# detection on a shared :8080: Maya's /health max_context tells it from gufo/llama.cpp; Strata 0.2.37+ sends it too, with its service name
class Mock(http.server.BaseHTTPRequestHandler):
    strata, reply, page = False, None, None  # reply: (/health, model entry) of another server; page: one body for every path
    def log_message(self, *a): pass
    def do_GET(self):
        o = {"status": "ok", "max_context": 131072, "version": "1.2.36"} if self.path == "/health" else \
            {"data": [{"id": "maya-maya-s-v2-iq2_xxs", "meta": {"n_ctx": 131072}, "context_length": 131072,
                       "architecture": {"input_modalities": ["text", "image"]}}]}
        if self.strata:
            o = {"status": "ok", "max_context": 131072, "model": "nemochonk-compact", "service": "strata"} if self.path == "/health" else \
                {"data": [{"id": "nemochonk-compact"}]}
        if self.reply:
            o = self.reply[0] if self.path == "/health" else {"data": [{"id": "m", **self.reply[1]}]}
        b = self.page or json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_port
saved = {e: h.PROFILES["engines"][e]["port"] for e in ("maya", "strata", "gufo", "llamacpp", "llama-server")}
try:
    for e in saved: h.PROFILES["engines"][e]["port"] = port
    assert h._hw.maya_at(port) and h._hw.identify("maya", port) and not h._hw.identify("strata", port)
    assert not h._hw.identify("gufo", port) and not h._hw.identify("llamacpp", port) and not h._hw.identify("llama-server", port)
    assert h.served_models(port, "maya") == ["maya-maya-s-v2-iq2_xxs"]
    assert h.server_ctx(port) == 131072 and h.server_input(port) == ["text", "image"]
    Mock.strata = True
    assert not h._hw.maya_at(port) and h._hw.identify("strata", port) and not h._hw.identify("maya", port)
    # every engine on the port: its name wins over fields it shares with another, and exactly one engine (or none) claims it
    real_tool, image = h.common.tool, ""
    h.common.tool = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=("c1\n" if a[1] == "ps" and any(x.startswith("publish=") for x in a) and image else
                                                                             "c1\n" if a[1] == "ps" and "strix-llama" in image else image if a[1] == "inspect" else ""))
    try:
        mc = {"status": "ok", "max_context": 4096, "model_label": "x"}  # Maya's markers, on everybody
        for want, health, model, image in (
                ("strata", mc, {"owned_by": "strata"}, ""), ("gufo", mc, {"owned_by": "gufo"}, ""), ("llama-server", mc, {"owned_by": "llamacpp"}, ""),
                ("llamacpp", mc, {"owned_by": "llamacpp"}, "ghcr.io/halo-box/strix-llama.cpp:x"), ("maya", mc, {}, ""),
                ("maya", {"service": "maya"}, {}, ""), ("strata", {**mc, "service": "strata"}, {}, ""),
                ("gufo", mc, {}, "ghcr.io/gufo-org/toolboxes/gufo-runtime:x"), ("strata", mc, {}, "ghcr.io/niko1221/strata:x"),
                ("strata", {"ok": 1}, {}, ""), (None, {"ok": 1}, {"owned_by": "vllm"}, ""), (None, {"ok": 1}, {"owned_by": "somebody"}, "")):
            Mock.reply = (health, model)
            got = [e for e in h._hw.SHARED if h._hw.identify(e, port)]
            assert got == ([want] if want else []), (want, got, health, model, image)
        # a web page that answers every path (somebody's dev server), or a JSON API with no models: no engine, so never stopped as one
        for page in (b"<!doctype html><div id=app></div>", b'{"ok": true}', b'{"data": []}'):
            Mock.page = page
            assert h._hw.engine_at(port) is None, page
        Mock.page = None
    finally:
        h.common.tool = real_tool
finally:
    for e, p in saved.items(): h.PROFILES["engines"][e]["port"] = p
    srv.shutdown()

# plan_start asks to install Maya when the saved model's config is missing, and prepare_start runs install-maya.sh
asked, ran = [], []
real = h.tui.ask_yn, h.common.free_gb, h.subprocess.run, h.common.launcher_out, h._hw.maya_target
try:
    h.tui.ask_yn = lambda q, d=False, notes=(): asked.append(q) or True
    h.common.free_gb = lambda *_: 500
    h.subprocess.run = lambda cmd, *a, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr="")
    h.common.launcher_out = lambda *a, **k: ""
    h._hw.maya_target = lambda *a, **k: {"id": "glm-maya-s", "cfg": "maya-maya-s-v2-iq2_xxs.json", "label": "Maya-S", "gb": 97}
    os.remove(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json")
    plan = h.plan_start("maya", {}, ask_start=False)
    assert plan and plan["install"] == "maya" and plan["maya_model"] == "glm-5.3-flash", plan
    assert asked and "Install Maya for GLM-5.3-Flash (Maya-S)?" in asked[0] and "~97 GB" in asked[0], asked
    assert h.prepare_start(plan, {})
    call = next(c for c in ran if "install-maya.sh" in str(c))
    assert call[-1] == "--yes", call
finally:
    h.tui.ask_yn, h.common.free_gb, h.subprocess.run, h.common.launcher_out, h._hw.maya_target = real

# scripts/install-maya.sh builds the saved model and applies the ablation setting
SETUP = os.path.join(MDIR, "setup.sh")
DS_CFG = h._hw.maya_target("deepseek-1214-maya-xs")["cfg"]
open(SETUP, "w").write('#!/bin/sh\nprintf "%s\\n" "$*" >> "$(dirname "$0")/args.log"\n'
                       'case "$*" in *"--model deepseek-1214-maya-"*) '
                       f'printf \'{{"ablate":{{"file":"/x/d.gguf","default":false}}}}\\n\' > "$(dirname "$0")/{DS_CFG}" ;; esac\n')
if os.path.exists(f"{MDIR}/{DS_CFG}"): os.remove(f"{MDIR}/{DS_CFG}")
env = {**os.environ, "MAYA_DIR": MDIR, "MAYA_MODEL": "deepseek-1214-maya-xs", "MAYA_ABLATION": "on"}
r = subprocess.run(["bash", os.path.join(ROOT, "scripts", "install-maya.sh"), "--yes"], capture_output=True, text=True, env=env)
assert r.returncode == 0 and os.path.isfile(f"{MDIR}/{DS_CFG}"), (r.returncode, r.stdout, r.stderr)
assert "--ablation on" in open(f"{MDIR}/args.log").read()
assert json.load(open(f"{MDIR}/{DS_CFG}"))["ablate"]["default"] is True
# off reruns setup with --ablation off and removes the direction record from the config
r = subprocess.run(["bash", os.path.join(ROOT, "scripts", "install-maya.sh"), "--yes"], capture_output=True, text=True,
                   env={**env, "MAYA_REINSTALL": "1", "MAYA_ABLATION": "off"})
assert r.returncode == 0 and "--ablation off" in open(f"{MDIR}/args.log").read(), (r.returncode, r.stdout, r.stderr)
assert "ablate" not in json.load(open(f"{MDIR}/{DS_CFG}"))
assert h.common.maya_supports_ablation("glm-5.3-flash") and h.common.maya_supports_ablation("qwen4-q4") and h.common.maya_supports_ablation("mistral-5-nano")
assert not h.common.maya_supports_ablation("hy4-flash") and not h.common.maya_supports_ablation("flash-next")

# prune inventory: configured model folders stay in use; an unreferenced folder under Maya's models dir is offered
MODELS = f"{T}/Maya-data/models"  # Maya's default: beside its checkout
os.makedirs(f"{MODELS}/Maya-S/pack"); os.makedirs(f"{MODELS}/old-model/pack")
open(f"{MODELS}/Maya-S/pack/model.gguf", "w").write("x")
open(f"{MODELS}/old-model/pack/model.gguf", "w").write("y")
json.dump({"installer": {"models_dir": MODELS}, "args": ["--glm-pack", f"{MODELS}/Maya-S/pack"]},
          open(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json", "w"))
top, used = h.upkeep.maya_model_dirs()
assert os.path.join(MODELS, "Maya-S") in used and os.path.join(MODELS, "old-model") in top, (top, used)
os.environ["MAYA_DIR"] = MDIR
plan = h.upkeep.weight_plan(["maya"], live={"maya"})
assert [os.path.basename(x[2]) for x in plan] == ["old-model"], plan
freed = h.upkeep.prune(["maya"], yes=True)
assert freed > 0 and not os.path.exists(f"{MODELS}/old-model") and os.path.isdir(f"{MODELS}/Maya-S"), freed

# a models folder you chose (MAYA_MODELS_DIR) can hold anything: nothing in it is offered, what Maya's config loads still counts
# as used. Same for Maya-data/models linked to your shared models folder
MINE, LINKED = f"{T}/my-disk", f"{T}/linked/Maya-data/models"
os.makedirs(f"{MINE}/Maya-S/pack"); os.makedirs(f"{MINE}/family-photos")
os.makedirs(f"{T}/models/your-model"); os.makedirs(os.path.dirname(LINKED)); os.symlink(f"{T}/models", LINKED)
for root in (MINE, LINKED):
    json.dump({"installer": {"models_dir": root}, "args": ["--glm-pack", f"{root}/Maya-S/pack"]},
              open(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json", "w"))
    top, used = h.upkeep.maya_model_dirs()
    assert not [p for p in top if p.startswith(root)] and used == [f"{root}/Maya-S"] * (root == MINE), (top, used)

# config menu: Maya ablation sits under 'what runs' right after weights, and choices_items lists it after weights
saved = {n: getattr(h, n) for n in ("active", "running_engines", "sidecar_up", "rollback_pins", "prune_plans", "weight_plan", "choose",
                                    "osmos_budget_row", "installed_version")}
saved_cm = (h.common.maya_ablation_on, h.upkeep.engine_update, h.tui.choose, h.sys.stdin)
try:
    h.active = lambda: {"engine": "maya", "model": "glm-5.3-flash"}
    h.running_engines, h.sidecar_up, h.rollback_pins, h.prune_plans, h.weight_plan = (lambda: []), (lambda: False), (lambda e: {}), (lambda r: ({}, 0)), (lambda engs, live=None: [])
    h.osmos_budget_row, h.installed_version = (lambda: ("x", "x")), (lambda e: "v1")
    h.common.maya_ablation_on, h.upkeep.engine_update = (lambda m=None: True), (lambda e: "")
    h.sys.stdin = types.SimpleNamespace(isatty=lambda: True)
    seen_rows, seen_headers = [], []
    def _choose(q, o, y, esc=None, notes=(), headers=(), start=None):
        seen_headers.extend(headers)
        seen_rows.extend(o)
        return esc
    h.tui.choose = _choose
    h.cmd_config(None)
    body = [o for o in seen_rows if o not in seen_headers]
    keys = [o.split("  ")[0] for o in body]
    assert "ablation" in keys and keys[keys.index("ablation") + 1] == "running", keys  # no weights row for Maya
    # under 'what runs': before the '── extras' header
    assert seen_rows.index(next(o for o in seen_rows if o.startswith("ablation"))) < seen_rows.index("── extras"), seen_rows
    items = h.config_menu.choices_items("maya")
    assert items.index(next(i for i in items if i.startswith("ablation "))) == items.index(next(i for i in items if i.startswith("model "))) + 1, items
finally:
    for n, v in saved.items():
        setattr(h, n, v)
    h.common.maya_ablation_on, h.upkeep.engine_update, h.tui.choose, h.sys.stdin = saved_cm

# monitor uses halogen-top.sh --maya
TOP = os.path.join(os.path.realpath(ROOT), "scripts", "halogen-top.sh")
assert h.monitor_cmd("maya") == ["bash", TOP, "--maya"]
assert h.monitor_cmd("maya", "http://nas:8080", True) == ["bash", TOP, "--maya", "http://nas:8080"]
assert h._hw.maya_sizes("mistral-5-nano").count("[") == 1 and h._hw.maya_sizes("minimax-m3.1-flash") and not h._hw.maya_sizes("qwen4-q4")
os.environ["MAYA_SIZE"] = "s"  # a chosen size beats the RAM+VRAM pick
try:
    assert mt("mistral-5-nano", 64, 24)["id"] == "nemochonk-maya-s" and mt("glm-5.3-flash", 128, 64)["id"] == "glm-maya-s"
    os.environ["MAYA_SIZE"] = "zz"  # unknown size: auto
    assert mt("mistral-5-nano", 64, 24)["id"] == "nemochonk-maya-l"
finally:
    del os.environ["MAYA_SIZE"]
print("ok: Maya profile, variants, ablation, launcher, detection, install, prune and monitor")
