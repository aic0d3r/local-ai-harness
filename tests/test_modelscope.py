"""python3 tests/test_modelscope.py - scripts/modelscope.py against a mock Hugging Face API + ModelScope: it continues hf's own
partial file with Range, checks the bytes against Hugging Face's SHA-256 (never ModelScope's), leaves hf's metadata behind,
skips files whose hashes differ, and deletes bytes that do not match. Then hf_dl's switch: a stalled hf is stopped once."""
import hashlib, http.server, importlib.util, json, os, subprocess, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..")
spec = importlib.util.spec_from_file_location("modelscope", os.path.join(REPO, "scripts", "modelscope.py"))
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)

A, B = os.urandom(3 << 20), os.urandom(1000)  # a.gguf is big enough for several reads; b.gguf differs on ModelScope
sha = lambda b: hashlib.sha256(b).hexdigest()
COMMIT = "c" * 40
SERVE = {"sub/a.gguf": A, "b.gguf": b"x" * 1000}  # what ModelScope's file server sends
MS_SHA = {"sub/a.gguf": sha(A), "b.gguf": sha(b"x" * 1000)}  # and what its list claims
ranges = []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def j(self, o):
        b = json.dumps(o).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        p = self.path
        if p.startswith("/api/models/o/r/tree/main"):
            return self.j([{"type": "file", "path": "sub/a.gguf", "size": len(A), "lfs": {"oid": sha(A), "size": len(A)}},
                           {"type": "file", "path": "b.gguf", "size": len(B), "lfs": {"oid": sha(B), "size": len(B)}}])
        if p.startswith("/api/models/o/r/revision/main"):
            return self.j({"sha": COMMIT})
        if p.startswith("/api/v1/models/o/r/repo/files"):
            return self.j({"Data": {"Files": [{"Path": k, "Sha256": v, "Size": len(SERVE[k])} for k, v in MS_SHA.items()]}})
        if p.startswith("/models/o/r/resolve/master/"):
            data = SERVE[p.split("/resolve/master/", 1)[1]]
            start = int(self.headers.get("Range", "bytes=0-")[6:].rstrip("-") or 0)
            ranges.append(start)
            self.send_response(206 if start else 200); self.send_header("Content-Length", str(len(data) - start)); self.end_headers()
            self.wfile.write(data[start:])
            return
        self.send_response(404); self.end_headers()


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
ms.HF = ms.MS = f"http://127.0.0.1:{srv.server_port}"

# hf's partial name: the real one hf 1.13 used for this shard today
assert os.path.basename(ms.partial("/d", "UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "c70c")) == "J6IrBR0B04_nEK07x6fEhMVZ-_I=.c70c.incomplete"
assert ms.parse(["o/r", "f1", "--include", "x/*", "--revision", "abc", "--local-dir", "/d", "--quiet"]) == ("o/r", ["f1"], ["x/*"], [], "abc", "/d")

d = tempfile.mkdtemp()
part = ms.partial(d, "sub/a.gguf", sha(A))
os.makedirs(os.path.dirname(part))
open(part, "wb").write(A[:1 << 20])  # 1 MiB already fetched by hf
assert ms.main(["o/r", "sub/a.gguf", "b.gguf", "--local-dir", d]) == 3  # b.gguf: ModelScope's hash differs -> partial (3), left to hf
assert open(f"{d}/sub/a.gguf", "rb").read() == A and not os.path.exists(part) and ranges == [1 << 20], ranges
assert open(os.path.join(os.path.dirname(part), "a.gguf.metadata")).read().split("\n")[:2] == [COMMIT, sha(A)]
assert not os.path.exists(f"{d}/b.gguf")
assert ms.main(["o/r", "sub/a.gguf", "--local-dir", d]) == 0  # all requested files already on disk -> complete (0)
assert ms.main(["o/r", "sub/a.gguf", "b.gguf", "--local-dir", d]) == 2  # a.gguf is done, b.gguf not there: nothing to fetch
# When every requested file matches on ModelScope, exit 0 (complete, so hf_dl skips re-running hf)
d2 = tempfile.mkdtemp()
assert ms.main(["o/r", "sub/a.gguf", "--local-dir", d2]) == 0
assert open(f"{d2}/sub/a.gguf", "rb").read() == A
# a folder argument ("tokenizer/", as download-halogen.sh passes it) means every file under it, as in hf
d3 = tempfile.mkdtemp()
assert ms.main(["o/r", "sub/", "--local-dir", d3]) == 0
assert os.path.isfile(f"{d3}/sub/a.gguf"), "folder argument dropped"
assert ms.wanted(["a", "t/x", "t/y/z", "tt"], ["a", "t/"], [], []) == ["a", "t/x", "t/y/z"]
assert ms.wanted(["a", "t/x", "u/x"], [], ["t/", "u/"], ["u/"]) == ["t/x"]
# ModelScope's list claims the right hash but its bytes are wrong: deleted, never moved into place
MS_SHA["b.gguf"] = sha(B)
assert ms.main(["o/r", "--include", "*.gguf", "--local-dir", d]) == 1
assert not os.path.exists(f"{d}/b.gguf") and not os.path.exists(ms.partial(d, "b.gguf", sha(B)))

# fetch() returns False cleanly if every retry fails before dst is created (no FileNotFoundError)
orig_sleep = ms.time.sleep
ms.time.sleep = lambda *_: None
try:
    assert ms.fetch("http://127.0.0.1:1/nope", os.path.join(d, "never-created.part"), 10, lambda: None) is False
finally:
    ms.time.sleep = orig_sleep

# fetch() retries http.client.IncompleteRead and deletes an oversized partial (have > size)
import http.client as hc
orig_open, orig_sleep = ms.urllib.request.urlopen, ms.time.sleep
ms.time.sleep = lambda *_: None
try:
    calls = [0]
    class FakeResp:
        status = 200
        def __init__(self, data, fail): self.data, self.fail, self.sent = data, fail, False
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, n=-1):
            if self.fail:
                self.fail = False
                raise hc.IncompleteRead(b"ab", 4)
            if self.sent: return b""
            self.sent = True
            return self.data
    def fake_open(req, timeout=None):
        calls[0] += 1
        return FakeResp(b"abcd", fail=(calls[0] == 1))
    ms.urllib.request.urlopen = fake_open
    dst_ir = os.path.join(d, "ir.part")
    assert ms.fetch("http://127.0.0.1:1/x", dst_ir, 4, lambda: None) is True
    assert open(dst_ir, "rb").read() == b"abcd" and calls[0] == 2
    dst_big = os.path.join(d, "big.part")
    open(dst_big, "wb").write(b"x" * 20)
    calls[0] = 0
    ms.urllib.request.urlopen = lambda req, timeout=None: FakeResp(b"abcd", fail=False)
    assert ms.fetch("http://127.0.0.1:1/x", dst_big, 4, lambda: None) is True
    assert open(dst_big, "rb").read() == b"abcd"
finally:
    ms.urllib.request.urlopen, ms.time.sleep = orig_open, orig_sleep

# hf_dl: hf that sends nothing for the window is stopped once, modelscope.py runs (a repo it cannot list, or offline: back to hf),
# then hf runs again and finishes; no "attempt n of 5" for the switch; and HF_PREFER_MS=1 carries to the second hf_dl in the same shell
T = tempfile.mkdtemp()
fake = os.path.join(T, "hf")
open(fake, "w").write(f"#!/bin/sh\ncase \"$*\" in *--dry-run*) exit 0 ;; esac\n"
                      f"[ -f {T}/ran ] && exit 0\ntouch {T}/ran; exec sleep 60\n")
os.chmod(fake, 0o755)
env = dict(os.environ, HF_BIN=fake, HF_STALL_S="4")
r = subprocess.run(["bash", "-c",
                    f'. "{REPO}/scripts/lib-hf.sh"; '
                    f'hf_dl nobody/none-such f.gguf --local-dir "{T}/dl" && '
                    f'hf_dl nobody/none-such f2.gguf --local-dir "{T}/dl"'],
                   env=env, capture_output=True, text=True, timeout=60)
assert r.returncode == 0 and "trying ModelScope" in r.stderr and "back to Hugging Face" in r.stderr and "attempt" not in r.stderr, r
assert "trying ModelScope first" in r.stderr, r.stderr

# hf_dl: non-zero exit from hf switches to ModelScope immediately without waiting for HF_STALL_S
fake_err = os.path.join(T, "hf_err")
open(fake_err, "w").write(f"#!/bin/sh\ncase \"$*\" in *--dry-run*) exit 0 ;; esac\n"
                          f"[ -f {T}/err_ran ] && exit 0\ntouch {T}/err_ran; exit 1\n")
os.chmod(fake_err, 0o755)
env_err = dict(os.environ, HF_BIN=fake_err, HF_STALL_S="60")
r2 = subprocess.run(["bash", "-c", f'. "{REPO}/scripts/lib-hf.sh"; hf_dl nobody/none-such f.gguf --local-dir "{T}/dl2"'],
                    env=env_err, capture_output=True, text=True, timeout=20)
assert r2.returncode == 0 and "Hugging Face failed (exit 1)" in r2.stderr and "trying ModelScope" in r2.stderr, r2
srv.shutdown()
print("ok")
