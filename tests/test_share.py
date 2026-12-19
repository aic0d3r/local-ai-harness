"""./harness bench --share (share-v1 row + fingerprint) and ./harness serve, against a mock Ollama-like server."""
import contextlib, getpass, io, json, os, socket, sys, tempfile, threading, types, http.server, urllib.error

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import harness as h

CUT = {"n": 0}  # >0: the server reads only that many prompt tokens (Ollama's default num_ctx)


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _j(self, o, code=200):
        b = json.dumps(o).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/v1/models": self._j({"data": [{"id": "/home/someone/models/qwen3-8b-Q4_K_M.gguf", "owned_by": "library"}]})
        elif self.path == "/api/version": self._j({"version": "0.12.3"})
        else: self._j({}, 404)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ptok = int(len(body["messages"][0]["content"].split()) * 1.8)
        self.send_response(200); self.end_headers()
        try:  # live_reply hangs up after the first token
            for c in ('{"choices":[{"delta":{"content":"x"}}]}', json.dumps({"choices": [], "usage": {"prompt_tokens": min(ptok, CUT["n"] or ptok), "completion_tokens": 5}}), "[DONE]"):
                self.wfile.write(f"data: {c}\n\n".encode())
        except ConnectionError:
            pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}"

assert h.server_engine(URL, None) == "Ollama 0.12.3"

# osmos 0.22.1+ names the served weights' quantization in /v1/models; an entry without it still falls through to the model id
_http, h.http = h.http, lambda url, *a, **k: io.BytesIO(json.dumps({"data": [{"id": "osmos-inkling-2-mini", "quantization": "NVFP4+MXFP8+BF16+F32"}]}).encode()) if url.endswith("/v1/models") else (_ for _ in ()).throw(OSError())
assert h.server_quant("http://x", None, "osmos-inkling-2-mini") == "NVFP4+MXFP8+BF16+F32"
assert h.server_quant("http://x", None, "other") == "?"
h.http = _http

# depth: 16k when the window fits twice that (or is unknown), 4k under 32k
assert h.share_bench(URL, None, "m", 65536)["depth"] == 16384 and h.share_bench(URL, None, "m", 0)["depth"] == 16384
r = h.share_bench(URL, None, "m", 8192)
assert r["depth"] == 4096 and r["protocol"] == "share-v1" and r["prefill"] > 0 and r["decode"] > 0, r

# a refused 16k prompt, and a 16k prefill over 60 s, both step down to 4k
real = h.stream_once
def refuse(port, mid, prompt, n, timeout=None, base=None, key=None, timings=None):
    if len(prompt) > 50000:
        raise urllib.error.HTTPError(base, 400, "too long", {}, None)
    return real(port, mid, prompt, n, timeout, base, key)
h.stream_once = refuse
assert h.share_bench(URL, None, "m", 0)["depth"] == 4096
h.stream_once = lambda port, mid, prompt, n, *a, **k: (16000, 90.0 if len(prompt) > 50000 else 0.5, 20.0)
assert h.share_bench(URL, None, "m", 0)["depth"] == 4096
h.stream_once = real

# the row: one header, separator and row; a path model id keeps its file name; '|' never splits a cell
fp = {"gpu": "Radeon | 8060S", "memory": "128 GB unified", "cpu": "AMD RYZEN AI MAX+ 395", "ram": "128 GB", "os": "Linux 6.18", "power": "balanced"}
row = h.share_row({**r, "prompt_tokens": 16300}, fp, "Ollama 0.12.3", "/home/someone/models/q.gguf", 65536).splitlines()
assert len(row) == 3 and all(l.count("|") == len(h.SHARE_COLS) + 1 for l in row), row
assert "| q.gguf |" in row[2] and "16.3k" in row[2] and "someone" not in row[2] and "Radeon 8060S" in row[2], row[2]
assert "~4k" in h.share_row({**r, "prompt_tokens": 0}, fp, "x", "m", 0)  # no server count: nominal, marked approximate

# the fingerprint never carries this box's name or user
f = h.fingerprint()
assert set(f) == {"gpu", "memory", "cpu", "ram", "os", "power"}, f
blob = json.dumps(f).lower()
assert socket.gethostname().lower() not in blob and getpass.getuser().lower() not in blob, f

# end to end with --url: no setup needed, the row names the server's engine and the model file
def run(fn, **kw):
    o = io.StringIO()
    with contextlib.redirect_stdout(o):
        fn(types.SimpleNamespace(**kw))
    return o.getvalue()


out = run(h.cmd_share, url=URL + "/v1", model=None, key=None)
assert "| Ollama 0.12.3 | qwen3-8b-Q4_K_M.gguf |" in out and "share-v1" in out and h.SHARE_URL in out, out
CUT["n"] = 2048  # Ollama cutting the prompt to its num_ctx: said before the row
assert "read only 2048" in run(h.cmd_share, url=URL, model=None, key=None)
CUT["n"] = 0

# serve: a custom endpoint profile -> export lines for eval (progress on stderr), budget from models.json
json.dump({"engine": "custom", "provider": "custom", "model": "m1", "url": URL}, open(os.path.join(AGENT, "harness-profile.json"), "w"))
json.dump({"providers": {"custom": {"apiKey": "s3cret", "models": [{"id": "m1", "contextWindow": 40000, "maxTokens": 5000}]}}}, open(os.path.join(AGENT, "models.json"), "w"))
assert h.budget("custom", "m1") == (40000, 5000, 10000)
err = io.StringIO()
with contextlib.redirect_stderr(err):
    env = run(h.cmd_serve, export_env=True, port=8788)
lines = dict(l[len("export "):].split("=", 1) for l in env.splitlines())
assert lines["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8788" and lines["ANTHROPIC_AUTH_TOKEN"] == "s3cret" and lines["OPENAI_BASE_URL"] == f"{URL}/v1" and lines["OPENAI_API_KEY"] == "s3cret" and lines["HARNESS_CTX"] == "40000" and lines["HARNESS_MAX_OUTPUT"] == "5000" and lines["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "40000", env
assert "answered" in err.getvalue(), err.getvalue()
# a script started meanwhile writes to fd 1 (the MTP update check's "verifying" line, a download): it lands on stderr, not in the eval
import subprocess
real_lr = sys.modules["benchmarks"].live_reply
sys.modules["benchmarks"].live_reply = lambda *a, **k: (subprocess.run(["echo", "  verifying shard (23.0 GiB) ..."]), real_lr(*a, **k))[1]
fd1, fd2 = tempfile.TemporaryFile(), tempfile.TemporaryFile()
saved = os.dup(1), os.dup(2)
os.dup2(fd1.fileno(), 1); os.dup2(fd2.fileno(), 2)
try:
    with contextlib.redirect_stderr(io.StringIO()):
        env = run(h.cmd_serve, export_env=True, port=8788)
finally:
    os.dup2(saved[0], 1); os.dup2(saved[1], 2); os.close(saved[0]); os.close(saved[1])
    sys.modules["benchmarks"].live_reply = real_lr
fd1.seek(0); fd2.seek(0)
assert fd1.read() == b"" and b"verifying" in fd2.read() and all(l.startswith("export ") for l in env.splitlines()), env
BOUND = []
h.apiproxy.server = lambda *a: BOUND.append(a) or types.SimpleNamespace(serve_forever=lambda: None)  # the bridge runs until Ctrl-C
human = run(h.cmd_serve, export_env=False, port=8788)
assert BOUND == [(URL, "s3cret", "m1", 8788)] and 'wire_api = "responses"' in human and "model_context_window = 40000" in human, (BOUND, human)
assert "s3cret" not in human and "replies up to 5000" in human and f"{URL}/v1" in human, human
os.remove(os.path.join(AGENT, "harness-profile.json"))
try:
    h.cmd_serve(types.SimpleNamespace(export_env=False, port=8788)); raise AssertionError("serve without a profile must stop")
except SystemExit as e:
    assert "not set up yet" in str(e)
print("ok")
