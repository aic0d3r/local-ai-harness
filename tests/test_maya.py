"""python3 tests/test_maya.py - Project Maya wiring: profile/catalog mapping, launcher flags, detection and install plan."""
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
assert "maya" in CAT["deepseek-1214-maya-xs"]["engines"] and CAT["deepseek-1214-maya-xs"]["maya_cfg"] == "maya-deepseek-1214-maya-xs.json"
assert h.catalog_id("maya-maya-s-v2-iq2_xxs") == "glm-5.3-flash"
assert h.catalog_id("maya-glm-maya-s") == "glm-5.3-flash"
assert h.catalog_id("maya-deepseek-1214-maya-xs") == "deepseek-1214-maya-xs"
assert h.catalog_id("maya-minimax-maya-xs") == "minimax-m3.1-flash"
assert h.catalog_id("maya-inkling-2-mini") == "inkling2-mini"
assert h.catalog_id("maya-qwen4-ud-q4_k_xl") == "qwen4-q4"
for mid, params in (("maya-maya-s-v2-iq2_xxs", {"temperature": 1.0, "top_p": 0.95}),
                    ("maya-deepseek-1214-maya-xs", {"temperature": 0.9, "top_p": 0.95}),
                    ("maya-hy4-flash-maya-s", {"temperature": 0.9, "top_p": 1.0})):
    mp = h.entries.model_profile(mid)
    assert mp["reasoning"] and mp["samplingParams"] == params, (mid, mp)
assert h._hw.engine_title("maya", "maya-maya-s-v2-iq2_xxs") == "maya · GLM-5.3-Flash"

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
assert launch("--print-tag").stdout.strip() == "1.2.19"
assert launch("--check").returncode == 0
assert h._hw.has_weights("maya", "glm-5.3-flash")
assert launch("--print-run", MAYA_MODEL="minimax-m3.1-flash").stdout.strip() == ""
assert launch("--check", MAYA_MODEL="minimax-m3.1-flash").returncode == 1
out = launch("x", MAYA_PORT="18088").stdout.strip()
assert out == f"--config {MDIR}/maya-maya-s-v2-iq2_xxs.json --port 18088", out

# detection on a shared :8080: Maya's /health max_context tells it from Strata/gufo/llama.cpp
class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        o = {"status": "ok", "max_context": 131072, "version": "1.2.19"} if self.path == "/health" else \
            {"data": [{"id": "maya-maya-s-v2-iq2_xxs", "meta": {"n_ctx": 131072}, "context_length": 131072,
                       "architecture": {"input_modalities": ["text", "image"]}}]}
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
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
finally:
    for e, p in saved.items(): h.PROFILES["engines"][e]["port"] = p
    srv.shutdown()

# plan_start asks to install Maya when the saved model's config is missing, and prepare_start runs install-maya.sh
asked, ran = [], []
real = h.tui.ask_yn, h.common.free_gb, h.subprocess.run, h.common.launcher_out
try:
    h.tui.ask_yn = lambda q, d=False, notes=(): asked.append(q) or True
    h.common.free_gb = lambda *_: 500
    h.subprocess.run = lambda cmd, *a, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr="")
    os.remove(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json")
    plan = h.plan_start("maya", {}, ask_start=False)
    assert plan and plan["install"] == "maya" and plan["maya_model"] == "glm-5.3-flash", plan
    assert asked and "Install Maya for GLM-5.3-Flash?" in asked[0] and "~100 GB" in asked[0], asked
    assert h.prepare_start(plan, {})
    call = next(c for c in ran if "install-maya.sh" in str(c))
    assert call[-1] == "--yes", call
finally:
    h.tui.ask_yn, h.common.free_gb, h.subprocess.run, h.common.launcher_out = real

# scripts/install-maya.sh builds the saved model with Maya's setup and the catalog's setup id
if os.path.exists(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json"): os.remove(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json")
open(f"{MDIR}/setup.sh", "w").write('#!/bin/sh\ncase "$*" in *"--model glm-maya-s"*) echo "{}" > "$(dirname "$0")/maya-maya-s-v2-iq2_xxs.json" ;; esac\n')
r = subprocess.run(["bash", os.path.join(ROOT, "scripts", "install-maya.sh"), "--yes"], capture_output=True, text=True,
                   env={**os.environ, "MAYA_DIR": MDIR, "MAYA_MODEL": "glm-5.3-flash"})
assert r.returncode == 0 and os.path.isfile(f"{MDIR}/maya-maya-s-v2-iq2_xxs.json"), (r.returncode, r.stdout, r.stderr)
print("ok: Maya profile, catalog mapping, launcher, detection and install")
