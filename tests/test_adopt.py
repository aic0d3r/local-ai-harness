"""python3 tests/test_adopt.py - setup/adopt.py against a temp HOME: copy sections, provider merge, rtk install (fake archives, no network)."""
import hashlib, http.server, io, json, os, socket, subprocess, sys, tarfile, tempfile, threading, zipfile

HOME = tempfile.mkdtemp()
os.environ.update(HOME=HOME, USERPROFILE=HOME, PI_HOME=os.path.join(HOME, ".pi"))
os.environ.pop("XDG_CONFIG_HOME", None)  # the ask_user_question config then lands in HOME/.config
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import adopt

AGENT, EXT = adopt.AGENT, adopt.EXT_DIR
cap = io.StringIO()


def run(fn, *a):
    old, sys.stdout = sys.stdout, cap
    cap.seek(0); cap.truncate()
    try:
        fn(*a)
    finally:
        sys.stdout = old
    return cap.getvalue()


# extensions: engine-free install skips the NPU ones, drops stale files, re-run changes nothing
os.makedirs(EXT, exist_ok=True)
open(os.path.join(EXT, "npu-triage.ts"), "w").write("old")
os.makedirs(os.path.join(EXT, "plan-mode"))  # yours, or pi's example: never removed
out = run(adopt.extensions, True)
assert not os.path.exists(os.path.join(EXT, "npu-retrieval.ts")) and not os.path.exists(os.path.join(EXT, "auto-guard.ts")), out
assert os.path.isfile(os.path.join(EXT, "taint-gate.ts")) and os.path.isfile(os.path.join(EXT, "subagent", "index.ts"))
assert "removed npu-triage.ts" in out and os.path.isdir(os.path.join(EXT, "plan-mode")), out
assert open(os.path.join(AGENT, "harness-repo")).read().strip() == adopt.REPO
assert "already current" in run(adopt.extensions, True)
open(os.path.join(EXT, "subagent", "index.ts"), "a").write("// drift")  # a changed dir is replaced
assert "installed subagent/" in run(adopt.extensions, True)
run(adopt.extensions, False)
assert os.path.isfile(os.path.join(EXT, "npu-retrieval.ts"))  # with halogen they come too
out = run(adopt.extensions, True)  # switching back off removes the stale NPU extensions
assert not os.path.exists(os.path.join(EXT, "npu-retrieval.ts")) and not os.path.exists(os.path.join(EXT, "auto-guard.ts")), out
assert "removed npu-retrieval.ts" in out, out
run(adopt.extensions, False)
assert os.path.isfile(os.path.join(EXT, "npu-retrieval.ts"))

# provider: from a mock /v1/models; an existing provider and saved defaults are left alone
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if NEED and self.headers.get("Authorization") != f"Bearer {NEED}":
            self.send_response(401); self.end_headers(); return
        b = json.dumps({"data": [{"id": "m1", "context_length": 65536, "architecture": {"input_modalities": ["text", "image"]}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


NEED = None
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}"
run(adopt.provider, url, "strata")
m = json.load(open(os.path.join(AGENT, "models.json")))["providers"]["strata"]
assert m["baseUrl"] == url + "/v1" and m["models"][0]["id"] == "m1" and m["models"][0]["contextWindow"] == 65536 and m["models"][0]["input"] == ["text", "image"], m
assert json.load(open(os.path.join(AGENT, "settings.json")))["defaultModel"] == "m1"
# another port than the one this harness starts Strata on: a custom endpoint with the URL, so status, start.sh and the doctor
# go there and never start a local engine; the wizard's own port stays "strata"
prof = json.load(open(os.path.join(AGENT, "harness-profile.json")))
assert prof["engine"] == "custom" and prof["url"] == url and prof["provider"] == "strata", prof
os.remove(os.path.join(AGENT, "harness-profile.json"))
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    _unused = _s.getsockname()[1]
run(adopt.provider, f"http://127.0.0.1:{_unused}", "strata")  # nothing answers there: no profile is written
assert not os.path.exists(os.path.join(AGENT, "harness-profile.json"))
m["apiKey"] = "secret"
json.dump({"providers": {"strata": m}}, open(os.path.join(AGENT, "models.json"), "w"))
assert "left untouched" in run(adopt.provider, url, "strata")
assert json.load(open(os.path.join(AGENT, "models.json")))["providers"]["strata"]["apiKey"] == "secret"
# a model served again after another one: already listed, it moves to the top and is the default again, the user's edits kept
for default, want in (("strata", "m1"), ("other", "old-model")):
    json.dump({"providers": {"strata": dict(m, models=[{"id": "old-model"}, {"id": "m1", "maxTokens": 7}])}}, open(os.path.join(AGENT, "models.json"), "w"))
    json.dump({"defaultProvider": default, "defaultModel": "old-model", "theme": "x"}, open(os.path.join(AGENT, "settings.json"), "w"))
    run(adopt.provider, url, "strata")
    got = json.load(open(os.path.join(AGENT, "models.json")))["providers"]["strata"]["models"]
    assert got == [{"id": "m1", "maxTokens": 7}, {"id": "old-model"}], got
    st = json.load(open(os.path.join(AGENT, "settings.json")))
    assert st["defaultModel"] == want and st["theme"] == "x", st
# provider() updates an existing provider when the served model id changes, keeping apiKey and updating defaultModel
m_old = dict(m, models=[{"id": "old-model"}])
json.dump({"providers": {"strata": m_old}}, open(os.path.join(AGENT, "models.json"), "w"))
json.dump({"defaultProvider": "strata", "defaultModel": "old-model"}, open(os.path.join(AGENT, "settings.json"), "w"))
out_upd = run(adopt.provider, url, "strata")
m_new = json.load(open(os.path.join(AGENT, "models.json")))["providers"]["strata"]
assert "updated strata provider with model m1" in out_upd and m_new["apiKey"] == "secret" and [x["id"] for x in m_new["models"]] == ["m1", "old-model"], (out_upd, m_new)
assert json.load(open(os.path.join(AGENT, "settings.json")))["defaultModel"] == "m1"
# Strata in Docker serves only with its key: the probe sends it and the new provider stores it
NEED = "k1"
os.environ["STRATA_DATA"] = tempfile.mkdtemp()
open(os.path.join(os.environ["STRATA_DATA"], "harness-key"), "w").write("k1\n")
os.remove(os.path.join(AGENT, "models.json"))
run(adopt.provider, url, "strata")
m = json.load(open(os.path.join(AGENT, "models.json")))["providers"]["strata"]
assert m["apiKey"] == "k1" and m["models"][0]["id"] == "m1", m
# a broken settings.json stops it before models.json is written (setup.sh then says "left untouched", which must be true)
os.remove(os.path.join(AGENT, "models.json"))
settings = open(os.path.join(AGENT, "settings.json")).read()
open(os.path.join(AGENT, "settings.json"), "w").write("{broken")
try:
    adopt.provider(url, "strata"); assert False
except ValueError:
    assert not os.path.exists(os.path.join(AGENT, "models.json"))
open(os.path.join(AGENT, "settings.json"), "w").write(settings)
srv.shutdown()
assert "provider not added" in run(adopt.provider, url, "gufo") and not os.path.exists(os.path.join(AGENT, "models.json"))  # engine down: nothing guessed
assert adopt.provider(url, "gufo") is False  # and the exit code says so (setup.sh printed a green check after it)
open(os.path.join(AGENT, "models.json"), "w").write("{broken")  # a parse error must not be overwritten
try:
    adopt.provider(url, "gufo"); assert False
except ValueError:
    assert open(os.path.join(AGENT, "models.json")).read() == "{broken"

# agents: user-owned file never overwritten
open(os.path.join(AGENT, "AGENTS.md"), "w").write("mine")
assert "left untouched" in run(adopt.agents) and open(os.path.join(AGENT, "AGENTS.md")).read() == "mine"
# an unedited copy of an older shipped AGENTS.md is replaced; the current one is never listed as old
old = b"# Agent notes (an older shipped version)\n"
adopt.OLD_AGENTS.add(hashlib.sha256(old).hexdigest())
open(os.path.join(AGENT, "AGENTS.md"), "wb").write(old)
assert "updated AGENTS.md" in run(adopt.agents)
assert open(os.path.join(AGENT, "AGENTS.md")).read() == open(os.path.join(adopt.REPO, "config", "AGENTS.md")).read()
assert hashlib.sha256(open(os.path.join(adopt.REPO, "config", "AGENTS.md"), "rb").read()).hexdigest() not in adopt.OLD_AGENTS
# the prompt-cost files: installed when absent (the ask config where the package reads it), then left alone
assert os.path.isfile(os.path.join(AGENT, "APPEND_SYSTEM.md"))
# an unedited older shipped APPEND_SYSTEM.md (the real previous one) is refreshed; an edited one is left alone
shipped = open(os.path.join(adopt.REPO, "config", "APPEND_SYSTEM.md")).read()
prev = subprocess.run(["git", "-C", adopt.REPO, "show", "281d949:config/APPEND_SYSTEM.md"], capture_output=True).stdout
assert hashlib.sha256(prev).hexdigest() in adopt.OLD_APPEND_SYSTEM
open(os.path.join(AGENT, "APPEND_SYSTEM.md"), "wb").write(prev)
assert "updated APPEND_SYSTEM.md" in run(adopt.agents) and open(os.path.join(AGENT, "APPEND_SYSTEM.md")).read() == shipped
assert hashlib.sha256(shipped.encode()).hexdigest() not in adopt.OLD_APPEND_SYSTEM
open(os.path.join(AGENT, "APPEND_SYSTEM.md"), "w").write("mine")
assert "left untouched" in run(adopt.agents) and open(os.path.join(AGENT, "APPEND_SYSTEM.md")).read() == "mine"
# daily mode takes the fastest route (upstream fixes allowed); the no-copy rule is for leaderboard runs only (harbor-mode)
assert "upstream already fixed it" in shipped and "pip download" not in shipped
assert "pip download" in open(os.path.join(adopt.REPO, "harness_harbor", "harbor-mode", "core.ts")).read()
ask = os.path.join(HOME, ".config", "rpiv-ask-user-question", "config.json")
assert json.load(open(ask))["guidance"]["description"]
open(ask, "w").write("{}")
assert "config.json exists" in run(adopt.agents) and open(ask).read() == "{}"

# skills: a pi-side micro-interactions is the user's only copy unless ~/.agents/skills has one
mine = os.path.join(AGENT, "skills", "micro-interactions")
os.makedirs(mine)
run(adopt.skills)
assert os.path.isdir(mine)
os.makedirs(os.path.join(HOME, ".agents", "skills", "micro-interactions"))
run(adopt.skills)
assert not os.path.isdir(mine)

# rtk: pinned sha256, tar (Linux) and zip (Windows), mismatch refused
exe_data = b"MZ-fake-rtk"
def tar_bytes():
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        ti = tarfile.TarInfo("rtk"); ti.size = len(exe_data); t.addfile(ti, io.BytesIO(exe_data))
    return b.getvalue()
def zip_bytes():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("LICENSE", "x"); z.writestr("rtk.exe", exe_data)
    return b.getvalue()

class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False

def try_rtk(system, arch, payload, sha):
    adopt.platform.system = lambda: system
    adopt.platform.machine = lambda: arch
    adopt.RTK_ASSETS[(system.lower(), "x86_64")] = ("x.zip" if system == "Windows" else "x.tar.gz", sha)
    adopt.urllib.request.urlopen = lambda *a, **k: Resp(payload)
    adopt.rtk_version = lambda: (None, "")
    adopt.shutil.which = lambda n: None
    return run(adopt.rtk_binary)

bindir = os.path.join(HOME, ".local", "bin")
p = tar_bytes()
out = try_rtk("Linux", "x86_64", p, hashlib.sha256(p).hexdigest())
assert "installed to" in out and open(os.path.join(bindir, "rtk"), "rb").read() == exe_data, out
p = zip_bytes()
out = try_rtk("Windows", "AMD64", p, hashlib.sha256(p).hexdigest())  # AMD64 is what Windows reports
assert "installed to" in out and open(os.path.join(bindir, "rtk.exe"), "rb").read() == exe_data, out
os.remove(os.path.join(bindir, "rtk.exe"))
out = try_rtk("Windows", "AMD64", p, "0" * 64)
assert "download failed" in out and not os.path.exists(os.path.join(bindir, "rtk.exe")), out  # swapped asset: nothing installed

# rtk config: placed where `rtk config` says (on Windows the path carries its own colon), never overwritten
toml = os.path.join(HOME, "cfg", "rtk", "config.toml")
adopt.shutil.which = lambda n: "rtk"
adopt.subprocess.run = lambda *a, **k: type("R", (), {"stdout": f"Config: {toml}\n\n(default config, file not created)\n"})()  # a shell-script fake cannot run on Windows
run(adopt.rtk_config)
assert open(toml).read() == open(os.path.join(adopt.REPO, "config", "rtk", "config.toml")).read()
open(toml, "w").write("mine")
run(adopt.rtk_config)
assert open(toml).read() == "mine"
adopt.shutil.which = lambda n: None
adopt.RTK_BIN = os.path.join(HOME, "nowhere")
run(adopt.rtk_config)  # no rtk at all: silent no-op
# unpinned packages: one warning naming them all, one command to paste; the pinned one is just present
P = adopt.PACKAGES
json.dump({"packages": ["git:github.com/DietrichGebert/ponytail", "npm:@juicesharp/rpiv-ask-user-question", P[2][1]]}, open(os.path.join(AGENT, "settings.json"), "w"))
adopt.pi_cmd, adopt.rtk_binary, adopt.rtk_config = (lambda: "pi"), (lambda: None), (lambda: None)
out = run(adopt.packages)
assert out.count("reviewed version") == 1 and f"pi install {P[0][1]}; pi install {P[1][1]}" in out and "pi-rtk-optimizer package present" in out, out
# declined in the wizard: quiet for those specs; a newer reviewed spec (not in the file) warns again
assert adopt.loose_packages() == [(P[0][2], P[0][1]), (P[1][2], P[1][1])]
open(adopt.PIN_DECLINED, "w").write(f"{P[0][1]}\n{P[1][1]}\n")
assert "reviewed version" not in run(adopt.packages)
open(adopt.PIN_DECLINED, "w").write(f"{P[0][1]}\n")
assert "reviewed version" in run(adopt.packages)
os.remove(adopt.PIN_DECLINED)

# halogen_providers() handles dict-form package entries when stripping pi-llama-cpp
json.dump({}, open(os.path.join(AGENT, "models.json"), "w"))
settings_p = os.path.join(AGENT, "settings.json")
json.dump({"packages": [{"source": "npm:pi-llama-cpp"}, {"source": "npm:keep-me"}, "git:foo"]}, open(settings_p, "w"))
run(adopt.halogen_providers)
pkgs = json.load(open(settings_p))["packages"]
assert pkgs == [{"source": "npm:keep-me"}, "git:foo"], pkgs

# agents(): installs subagent definitions when missing, updates unedited old copies, leaves user edits untouched
scout_dst = os.path.join(AGENT, "agents", "scout.md")
scout_src = os.path.join(adopt.REPO, "extensions", "subagent", "agents", "scout.md")
if os.path.isfile(scout_dst):
    os.remove(scout_dst)
out = run(adopt.agents)
assert "installed agents/scout.md" in out and open(scout_dst).read() == open(scout_src).read(), out
open(scout_dst, "w").write("custom scout")
assert "agents/scout.md" not in run(adopt.agents) and open(scout_dst).read() == "custom scout"
old_scout = b"old-scout-fixture"
adopt.OLD_SUBAGENTS.add(hashlib.sha256(old_scout).hexdigest())
open(scout_dst, "wb").write(old_scout)
assert "updated agents/scout.md" in run(adopt.agents) and open(scout_dst).read() == open(scout_src).read()

# provider(): existing world-readable models.json gets chmod 600 with Strata's key, existing baseUrl and profile model update,
# and a broken settings.json stops before models.json is changed
models_p, settings_p, profile_p = (os.path.join(AGENT, f) for f in ("models.json", "settings.json", "harness-profile.json"))
real_open, real_skey = adopt.urllib.request.urlopen, adopt.common.strata_key
adopt.urllib.request.urlopen = lambda req, timeout=3: io.BytesIO(json.dumps({"data": [{"id": "m2", "context_length": 32768}]}).encode())
adopt.common.strata_key = lambda: "sk"
try:
    old_models = {"providers": {"strata": {"baseUrl": "http://old:8080/v1", "apiKey": "old", "models": [{"id": "m2"}]}}}
    json.dump(old_models, open(models_p, "w")); os.chmod(models_p, 0o644)
    json.dump({"engine": "strata", "provider": "strata", "model": "old-served"}, open(profile_p, "w"))
    open(settings_p, "w").write("{broken")
    try:
        adopt.provider("http://new:8080", "strata"); assert False
    except ValueError:
        assert json.load(open(models_p)) == old_models and (os.stat(models_p).st_mode & 0o777) == 0o644
    json.dump({"defaultProvider": "other"}, open(settings_p, "w"))
    assert adopt.provider("http://new:8080", "strata") is True
    m2 = json.load(open(models_p))["providers"]["strata"]
    assert m2["baseUrl"] == "http://new:8080/v1" and m2["apiKey"] == "sk", m2
    assert (os.stat(models_p).st_mode & 0o777) == 0o600
    prof2 = json.load(open(profile_p))
    assert prof2["engine"] == "custom" and prof2["provider"] == "strata" and prof2["model"] == "m2" and prof2["url"] == "http://new:8080", prof2
    # halogen_providers() reads settings before its first write too
    open(settings_p, "w").write("{broken")
    before = open(models_p).read()
    try:
        adopt.halogen_providers(); assert False
    except ValueError:
        assert open(models_p).read() == before
finally:
    adopt.urllib.request.urlopen, adopt.common.strata_key = real_open, real_skey

print("ok")
