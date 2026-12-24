"""python3 tests/test_entries.py - the shared provider-entry builder: the halogen and sidecar entries equal what setup.sh used to
hard-code, and every install path gives a model the same settings."""
import json, os, sys, tempfile, threading, http.server

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import adopt, entries

# the literal setup.sh's inline Python carried before the merge (halogen entry); any drift in profiles.json "qwen3" shows up here
QWEN3_COMPAT = {"thinkingFormat": "chat-template",
                "chatTemplateKwargs": {"reasoning_effort": {"$var": "thinking.effort"}, "enable_thinking": {"$var": "thinking.enabled"}}}
LEVELS = {"minimal": None, "low": "low", "medium": "medium", "high": "xhigh", "xhigh": None, "max": None}
SAMPLING = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0}

h = entries.halogen_provider()
assert h["baseUrl"] == "http://127.0.0.1:8731/v1" and h["api"] == "openai-completions" and h["apiKey"] == "dummy"
assert h["models"] == [{"id": "halogen-qwen3.8-flash-next", "name": "halogen Qwen3.8-Flash-Next", "reasoning": True, "contextWindow": 262144,
                        "maxTokens": 8192, "compat": QWEN3_COMPAT, "thinkingLevelMap": LEVELS, "samplingParams": SAMPLING, "input": ["text", "image"]}], h

# the sidecar: what setup.sh ended up with (compat replaced to switch thinking off), minus the image input it wrongly claimed
t = entries.tiny_provider()
assert t["baseUrl"] == "http://127.0.0.1:8090/v1"
assert t["models"] == [{"id": "ling3.0-tiny", "name": "Ling-3.0-tiny sidecar", "reasoning": True, "contextWindow": 131072, "maxTokens": 8192,
                        "compat": {"thinkingFormat": "chat-template", "chatTemplateKwargs": {"enable_thinking": False}},
                        "thinkingLevelMap": LEVELS, "samplingParams": SAMPLING, "input": ["text"]}], t

# a model family gets its settings from profiles.json, an unknown one the default; the engine prefix is not repeated in the name
q = entries.build_provider("http://x/v1", "gufo", "qwen3.8-flash-next", 65536, ["text"])["models"][0]
assert q["reasoning"] and q["compat"] == QWEN3_COMPAT and q["thinkingLevelMap"] == LEVELS and q["maxTokens"] == 8192 and q["name"] == "qwen3.8-flash-next (gufo)"
u = entries.build_provider("http://x/v1", "ollama", "mystery-7b", 8192, ["text"])["models"][0]
assert not u["reasoning"] and "compat" not in u and u["maxTokens"] == 1024  # max(1024, 8192 // 8)
assert entries.build_provider("http://x/v1", "vllm", "vllm-m1", 4096)["models"][0]["name"] == "m1 (vllm)"
assert entries.build_provider("http://x/v1", "vllm", "m1", 4096, name="Mine")["models"][0]["name"] == "Mine"
assert entries.build_provider("http://x/v1", "gufo", "m", 65536, max_tokens=4096)["models"][0]["maxTokens"] == 4096  # an explicit value wins
# pi's models.json schema only allows text/image: a server-advertised "video" is dropped, an unknown-only list falls back to text
assert entries.build_provider("http://x/v1", "maya", "inkling-2-mini", 262144, ["text", "image", "video"])["models"][0]["input"] == ["text", "image"]
assert entries.build_provider("http://x/v1", "maya", "m", 262144, ["audio"])["models"][0]["input"] == ["text"]
# thinking models get room to think (32k); halogen Qwen4 generated 12k on 0.22.4 (2026-12-09), only Flash-Next keeps 8192
assert entries.default_max_tokens("ciru", "Qwen4-35B-A3B-Ciru-MASTERCLASS", 262144) == 32768
assert entries.default_max_tokens("halogen", "halogen-qwen4-35b-a3b", 262144) == 32768
assert entries.halogen_provider()["models"][0]["maxTokens"] == 8192

# the flag/Windows installer (adopt.provider) now gives a served model the same entry the wizard would
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = json.dumps({"data": [{"id": "qwen3.8-flash-next", "context_length": 65536, "architecture": {"input_modalities": ["text", "image"]}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}"
adopt.provider(url, "gufo")
srv.shutdown()
got = json.load(open(os.path.join(AGENT, "models.json")))["providers"]["gufo"]
assert got == entries.build_provider(url + "/v1", "gufo", "qwen3.8-flash-next", 65536, ["text", "image"]), got
assert got["models"][0]["compat"] == QWEN3_COMPAT  # the settings the old adopt.provider left out

# Hy4-Flash (must match models.hy4 rather than models.osmos-deepseek) and GLM-5.3-Flash on Kyojin
hy4 = entries.build_provider("http://x/v1", "osmos", "osmos-hy4-flash", 1048576, ["text"])["models"][0]
assert hy4["samplingParams"] == {"temperature": 0.9, "top_p": 1.0} and hy4["maxTokens"] == 32768, hy4
assert hy4["thinkingLevelMap"] == {"off": "none", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": None, "max": "max"}, hy4
hy4_s = entries.build_provider("http://x/v1", "strata", "hy4-flash-sq-64", 131072, ["text", "image"])["models"][0]
assert hy4_s["samplingParams"] == {"temperature": 0.9, "top_p": 1.0} and hy4_s["input"] == ["text", "image"], hy4_s
glm = entries.build_provider("http://x/v1", "kyojin", "glm-5.3-exl3", 131072, ["text", "image"])["models"][0]
assert glm["samplingParams"] == {"temperature": 1.0, "top_p": 0.95} and glm["maxTokens"] == 16384, glm  # 131072 // 8
assert glm["thinkingLevelMap"] == {"off": None, "minimal": None, "low": "low", "medium": "medium", "high": "high", "xhigh": None, "max": "max"}, glm
assert glm["input"] == ["text", "image"], glm
q4 = entries.build_provider("http://x/v1", "gufo", "qwen4-q4", 262144, ["text", "image"])["models"][0]
assert q4["compat"] == {"thinkingFormat": "openai"} and q4["thinkingLevelMap"] == {"off": "off", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": "xhigh", "max": None}, q4
assert q4["samplingParams"] == {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0} and q4["input"] == ["text", "image"], q4
# DeepSeek-V4.1-Flash-1214 packs on osmos: DeepSeek reasoning/sampling (top_p 1.0 per packs.json), distinct pack names (not legacy osmos-evo's)
for pid in ("osmos-evo-1214-s", "ud-iq1_m-1214", "ud-q2_k_xl-1214", "osmos-evo-1214"):
    d1214 = entries.build_provider("http://x/v1", "osmos", f"osmos-{pid}", 1048576, ["text"])["models"][0]
    assert d1214["name"] == f"{pid} (osmos)" and d1214["reasoning"] is True and d1214["maxTokens"] == 32768, d1214
    assert d1214["compat"] == {"thinkingFormat": "openai"} and d1214["samplingParams"] == {"temperature": 1.0, "top_p": 1.0}, d1214
    assert d1214["thinkingLevelMap"] == {"off": "none", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": None, "max": "max"}, d1214
# Mistral 5 Nano & Flash on osmos (must match models.nemochonk rather than models.osmos-deepseek)
for pid in ("nemochonk-nano", "nemochonk-nano-liberated", "nemochonk-nano-liberated-q1", "nemochonk-flash"):
    m5 = entries.build_provider("http://x/v1", "osmos", f"osmos-{pid}", 1048576, ["text"])["models"][0]
    assert m5["name"] == f"{pid} (osmos)" and m5["reasoning"] is True and m5["maxTokens"] == 32768, m5
    assert m5["compat"] == {"thinkingFormat": "openai"} and m5["samplingParams"] == {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005}, m5
    assert m5["thinkingLevelMap"] == {"off": "none", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": None, "max": "max"}, m5
# Mistral 5 Nano on Strata 0.2.36+ (nemochonk-ultra / nemochonk-compact) and 0.2.42+ (GSQ-RCO GGUFs)
for pid in ("nemochonk-ultra", "nemochonk-compact", "nemochonk-gsq-rco-iq3_s", "nemochonk-gsq-rco-iq3_xxs", "nemochonk-gsq-rco-iq2_s", "nemochonk-gsq-rco-iq2_xs", "nemochonk-gsq-rco-iq2_xxs"):
    m5s = entries.build_provider("http://x/v1", "strata", pid, 131072, ["text", "image"])["models"][0]
    assert m5s["reasoning"] is True and m5s["samplingParams"] == {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005}, m5s
    assert m5s["thinkingLevelMap"] == {"off": "none", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": None, "max": "max"}, m5s
    assert m5s["input"] == ["text", "image"], m5s
# Mistral 5 Nano on CIRU hrx-loom (Mistral-5-Nano-Ciru-MASTERCLASS / CROWN)
for pid in ("Mistral-5-Nano-Ciru-MASTERCLASS", "Mistral-5-Nano-Ciru-CROWN"):
    m5c = entries.build_provider("http://x/v1", "ciru", pid, 1048576, ["text", "image"])["models"][0]
    assert m5c["reasoning"] is True and m5c["samplingParams"] == {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005}, m5c
    assert m5c["thinkingLevelMap"] == {"off": "none", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": None, "max": "max"}, m5c
    assert m5c["input"] == ["text", "image"], m5c
# Meta Muse-Glimmer-1.5-30B on osmos & Strata 0.2.38+ (always reasons: low/medium/high/xhigh only; must match models.muse-glimmer)
mg = entries.build_provider("http://x/v1", "osmos", "osmos-muse-glimmer-1.5", 1048576, ["text"])["models"][0]
assert mg["name"] == "muse-glimmer-1.5 (osmos)" and mg["reasoning"] is True and mg["maxTokens"] == 32768, mg
assert mg["compat"] == {"thinkingFormat": "openai"} and mg["samplingParams"] == {"temperature": 1.0, "top_p": 0.95, "top_k": 64}, mg
assert mg["thinkingLevelMap"] == {"off": None, "minimal": None, "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": None}, mg
for pid in ("muse-glimmer", "glimmer-gsq-rco-iq3_s", "glimmer-gsq-rco-iq2_xs", "glimmer-ud-q4_k_xl"):
    mgs = entries.build_provider("http://x/v1", "strata", pid, 131072, ["text", "image"])["models"][0]
    assert mgs["reasoning"] is True and mgs["samplingParams"] == {"temperature": 1.0, "top_p": 0.95, "top_k": 64}, mgs
    assert mgs["thinkingLevelMap"] == {"off": None, "minimal": None, "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": None}, mgs
    assert mgs["input"] == ["text", "image"], mgs
# Newly wired models: gufo & Strata DeepSeek-1214 (deepseek41*, deepseek-v4.1-flash-gsq-rco-*), osmos MiniCPM5 & osmos35b, Kyojin MiMo, Strata Ling 3.2 Air, CIRU Mistral 5 Nano
for gid in ("deepseek41", "deepseek41-q2", "deepseek41-q4"):
    gd = entries.build_provider("http://x/v1", "gufo", gid, 262144, ["text", "image"])["models"][0]
    assert gd["reasoning"] is True and gd["samplingParams"] == {"temperature": 1.0, "top_p": 1.0} and gd["compat"] == {"thinkingFormat": "openai"}, gd
for sid in ("deepseek-v4.1-flash-gsq-rco-iq1_s", "deepseek-v4.1-flash-gsq-rco-iq1_m", "deepseek-v4.1-flash-gsq-rco-iq2_xxs"):
    sd = entries.build_provider("http://x/v1", "strata", sid, 131072, ["text", "image"])["models"][0]
    assert sd["reasoning"] is True and sd["samplingParams"] == {"temperature": 1.0, "top_p": 1.0} and sd["compat"] == {"thinkingFormat": "openai"}, sd
    assert sd["thinkingLevelMap"] == {"off": "none", "minimal": None, "low": "low", "medium": None, "high": "high", "xhigh": None, "max": "max"}, sd
    assert sd["input"] == ["text", "image"], sd
mc = entries.build_provider("http://x/v1", "osmos", "osmos-minicpm5", 524288, ["text"])["models"][0]
assert mc["name"] == "minicpm5 (osmos)" and mc["reasoning"] is True and mc["samplingParams"] == {"temperature": 1.0, "top_p": 0.95}, mc
o35 = entries.build_provider("http://x/v1", "osmos", "osmos-osmos35b", 1048576, ["text"])["models"][0]
assert o35["name"] == "osmos35b (osmos)" and o35["samplingParams"] == {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0}, o35
mm = entries.build_provider("http://x/v1", "kyojin", "MiMo-2.6-EXL3", 131072, ["text"])["models"][0]
assert mm["reasoning"] is True and mm["samplingParams"] == {"temperature": 1.0, "top_p": 0.95}, mm
lg = entries.build_provider("http://x/v1", "strata", "ling-3.2-air-sq-96", 262144, ["text", "image"])["models"][0]
assert lg["reasoning"] is True and lg["samplingParams"] == {"temperature": 1.0, "top_p": 0.95}, lg
cm5 = entries.build_provider("http://x/v1", "ciru", "Mistral-5-Nano-Ciru-MASTERCLASS", 1048576, ["text", "image"])["models"][0]
assert cm5["reasoning"] is True and cm5["samplingParams"] == {"temperature": 1.0, "top_p": 1.0, "min_p": 0.005}, cm5
print("ok")
