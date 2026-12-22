"""setup/strata_doctor.py: known Strata failure text -> advice, port/model-id checks against a mock server."""
import http.server, json, os, sys, tempfile, threading

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import strata_doctor as d

# Strata in Docker serves only with its key (a request without it is a 401): the doctor sends it, read as harness.strata_key does
KEYDIR = tempfile.mkdtemp()
os.environ["STRATA_DATA"] = KEYDIR
open(os.path.join(KEYDIR, "harness-key"), "w").write("k" * 32 + "\n")
KEY = "Bearer " + "k" * 32

# explain: each known failure, plus nothing for unrelated text
assert "#5542" in d.explain("--version exited 3221225785: no output")[0]
assert "Smart App Control" in d.explain("OSError: [WinError 4551] blocked")[0]
v = d.explain("strata-q36: not enough VRAM left (1696 MiB needed, 989 MiB free after the weights, the context)")
assert "short by 707 MiB" in v[0], v
both = d.explain("989 MiB free after the weights; 1696 MiB needed, 989 MiB free after the weights\nignoring --vram-reserve-mib 0 (not an option of this engine)")
assert len(both) == 2 and "ignores 'GPU memory for other apps'" in both[1], both
assert d.explain("all good") == []

# check: mock engine + provider drift
OWNER = {"v": None}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.headers.get("Authorization") != KEY:  # what the Docker image does to a bare request
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return
        b = json.dumps({"data": [{"id": "real-model", **({"owned_by": OWNER["v"]} if OWNER["v"] else {})}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


s = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=s.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{s.server_port}"
d.feed_status = lambda *a: None  # no network in tests
json.dump({"providers": {"strata": {"models": [{"id": "local"}]}}}, open(os.path.join(AGENT, "models.json"), "w"))

r = d.check(url)
assert r[0][0] == "ok" and "real-model" in r[0][1], r
assert any("'local'" in t and "404" in t for _, t in r), r  # #5574: provider id not served
# an older id kept after the served one (setup keeps them on purpose) is no 404: pi uses the first
json.dump({"providers": {"strata": {"models": [{"id": "real-model"}, {"id": "old-model"}]}}}, open(os.path.join(AGENT, "models.json"), "w"))
r = d.check(url)
assert not any("404" in t.replace(url, "") for _, t in r), r  # the random port can contain 404
OWNER["v"] = "gufo"
r = d.check(url)
assert r[0][0] == "warn" and "gufo answers" in r[0][1] and len(r) == 1, r  # no model-id complaint about another engine's list
OWNER["v"] = "strata"  # Strata 0.2.37 names itself
assert d.check(url)[0][0] == "ok"
s.shutdown()
r = d.check(url)  # down: warns, no crash
assert r[0][0] == "warn" and "nothing answers" in r[0][1], r
os.remove(os.path.join(KEYDIR, "harness-key"))
r = d.check(url)  # no key on this box: Docker Strata refuses the doctor too, and it says so instead of a traceback
assert r[0][0] == "warn" and "nothing answers" in r[0][1] and len(r) == 1, r

# feed: HTTP error is reported, a dead connection is not
import importlib; importlib.reload(d)
assert d.feed_status("http://127.0.0.1:1/x") is None
print("ok")
