"""python3 tests/test_download_guard.py - the halogen download: refuses before it asks when the disk is too small, a custom
folder is found by the launcher, and no script ever clones a model repo (~190 GB) instead of fetching named files."""
import glob, os, re, stat, subprocess, tempfile

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
T = tempfile.mkdtemp()
home = os.path.join(T, "home")
os.makedirs(os.path.join(T, "bin"))
os.makedirs(home)


def stub(name, body):
    p = os.path.join(T, "bin", name)
    open(p, "w").write("#!/bin/sh\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


stub("df", 'echo "Avail"; echo "  5G"\n')  # every disk has 5 GB free
stub("hf", 'echo HF-WAS-CALLED >> "$HOME/hf-calls"; exit 1\n')  # must never run when the space check fails
env = dict(os.environ, HOME=home, PATH=f"{T}/bin:{os.environ['PATH']}", PI_CODING_AGENT_DIR=os.path.join(home, "agent"))
for k in ("HALOGEN_MODELS", "PI_HOME", "HALOGEN_WEIGHTS_REV"):
    env.pop(k, None)

# 1. not enough space: exits 1 BEFORE the "download now?" question (stdin is closed: a question would read EOF and abort differently),
#    says how much and where to put it instead, and never reaches hf
r = subprocess.run(["bash", f"{REPO}/scripts/download-halogen.sh"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert r.returncode == 1, r
assert "only 5 GB free" in r.stderr and "HALOGEN_MODELS=" in r.stderr and "download now?" not in r.stdout + r.stderr, (r.stdout, r.stderr)
assert not os.path.exists(f"{home}/hf-calls")

# 2. a folder that already holds part of the download counts toward what is needed (a resume)
part = os.path.join(home, "models", "halogen-qwen3.8-flash-next")
os.makedirs(part)
stub("du", 'echo "130G\t$2"\n')  # 130 GB already there: only ~5 GB missing, and 5 GB is free
r = subprocess.run(["bash", f"{REPO}/scripts/download-halogen.sh", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert "only 5 GB free" not in r.stderr, r.stderr  # it got past the space check (and then reached the stub hf, which fails)
assert os.path.exists(f"{home}/hf-calls")

# 3. the launcher looks in HALOGEN_MODELS, and in the folder the download remembered
big = os.path.join(T, "bigdisk", "halogen-qwen3.8-flash-next")
os.makedirs(big)
open(os.path.join(big, "qwen38-flash-next-v2.hgn"), "w").write("x")
for e, label in (({"HALOGEN_MODELS": os.path.join(T, "bigdisk")}, "env"), ({}, "remembered")):
    en = dict(env, **e)
    if label == "remembered":
        os.makedirs(os.path.join(home, "agent"), exist_ok=True)
        open(os.path.join(home, "agent", "harness-models-dir"), "w").write(os.path.join(T, "bigdisk") + "\n")
    out = subprocess.run(["bash", f"{REPO}/server/start-halogen.sh", "--print-stock"], env=en, capture_output=True, text=True).stdout.strip()
    assert out == os.path.join(big, "qwen38-flash-next-v2.hgn"), (label, out)
# ... even when an older copy in ~/models sorts first (ls sorts its arguments unless -U)
z = os.path.join(T, "zdisk", "halogen-qwen3.8-flash-next")
for d in (z, os.path.join(home, "models", "halogen-qwen3.8-flash-next")):
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "qwen38-flash-next-v2.hgn"), "w").write("x")
out = subprocess.run(["bash", f"{REPO}/server/start-halogen.sh", "--print-stock"], env=dict(env, HALOGEN_MODELS=os.path.join(T, "zdisk")),
                     capture_output=True, text=True).stdout.strip()
assert out == os.path.join(z, "qwen38-flash-next-v2.hgn"), out
# download-halogen.sh resumes into the remembered folder too when HALOGEN_MODELS is not set again
r = subprocess.run(["bash", f"{REPO}/scripts/download-halogen.sh"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert os.path.join(T, "bigdisk", "halogen-qwen3.8-flash-next") in r.stdout, (r.stdout, r.stderr)

# 4. no script clones or snapshot-downloads a whole model repo: every fetch names its files (hf_dl REPO files... / --include)
for f in glob.glob(f"{REPO}/scripts/*.sh") + glob.glob(f"{REPO}/server/*.sh") + [f"{REPO}/setup.sh"]:
    for n, line in enumerate(open(f), 1):
        s = line.split("#")[0]
        assert not re.search(r"git\s+clone\s+\S*huggingface\.co", s), f"{f}:{n} clones a model repo: {line.strip()}"
        m = re.search(r"\bhf_dl\s+(\S+)(.*)", s)
        if m and "--local-dir" in s and not re.search(r"\.(hgn|gguf)|--include|/\"|\"\$", m.group(2)) and "npu" not in m.group(1) and "$" not in m.group(1):
            raise AssertionError(f"{f}:{n} downloads a whole repo (name the files): {line.strip()}")

# 5. a model file that is there but short (a killed download, a bad disk) is not "already there": the fast path verifies
#    against the repo listing (a local HF_ENDPOINT here: sizes only) and exits 1 naming the file; whole files pass as before
import http.server, json, threading

first = subprocess.run(["bash", f"{REPO}/server/start-gufo-flashnext.sh", "--print-model"], env=dict(env, GUFO_WEIGHTS="stock"), capture_output=True, text=True).stdout.strip()
sdir, root, n = os.path.dirname(first), os.path.dirname(os.path.dirname(first)), int(re.search(r"-of-0*(\d+)\.gguf$", first).group(1))
shards = [first.replace("-00001-of-", f"-{i:05d}-of-") for i in range(1, n + 1)]
mtp, proj = "mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf", "mmproj-BF16.gguf"
os.makedirs(sdir)
for f in shards:
    open(f, "w").write("abc")  # 3 bytes each
open(os.path.join(root, mtp), "w").write("m")
open(os.path.join(root, proj), "w").write("p")
repo_prefix = os.path.relpath(sdir, root)
SIZES = {f"{repo_prefix}/{os.path.basename(f)}": 3 for f in shards}  # what the "repo" says: whole at first
SIZES[proj] = 1
SIZES[f"MTP/{mtp}"] = 1


class Listing(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        b = json.dumps([{"type": "file", "path": p, "size": s, "lfs": {"size": s, "oid": None}} for p, s in SIZES.items()]).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


ls = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Listing)
threading.Thread(target=ls.serve_forever, daemon=True).start()
env["HF_ENDPOINT"] = f"http://127.0.0.1:{ls.server_port}"
os.remove(f"{home}/hf-calls")
r = subprocess.run(["bash", f"{REPO}/scripts/download-stock.sh", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert r.returncode == 0 and "already there" in r.stdout and "verified" in r.stdout, (r.returncode, r.stdout, r.stderr)
assert not os.path.exists(f"{home}/hf-calls"), "a complete, whole download must not call hf"
SIZES[f"{repo_prefix}/{os.path.basename(shards[1])}"] = 3000  # the repo's real size: the file on disk is cut short
r = subprocess.run(["bash", f"{REPO}/scripts/download-stock.sh", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert r.returncode == 1 and "cut short" in r.stderr and os.path.basename(shards[1]) in r.stderr and "already there" not in r.stdout, (r.returncode, r.stdout, r.stderr)
assert not os.path.exists(f"{home}/hf-calls"), "a bad file is deleted by hand, never re-fetched over (hf skips present files)"
SIZES[f"MTP/{mtp}"] = 2  # the shared MTP head is verified too, not just checked for existence
r = subprocess.run(["bash", f"{REPO}/scripts/download-stock.sh", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert r.returncode == 1 and mtp in r.stderr and "already there" not in r.stdout, (r.returncode, r.stdout, r.stderr)
assert not os.path.exists(f"{home}/hf-calls")
SIZES[f"MTP/{mtp}"] = 1

# 6. download-abliterated.sh gufo: shard 1 + MTP alone must NOT claim "already there" when shards 2..5 are missing
abl_first = subprocess.run(["bash", f"{REPO}/server/start-gufo-flashnext.sh", "--print-model"], env=dict(env, GUFO_WEIGHTS="abliterated"), capture_output=True, text=True).stdout.strip()
abl_dir = os.path.dirname(abl_first)
abl_shards = [abl_first.replace("-00001-of-", f"-{i:05d}-of-") for i in range(1, 6)]
os.makedirs(abl_dir, exist_ok=True)
open(abl_shards[0], "w").write("abc")
SIZES.update({os.path.basename(f): 3 for f in abl_shards})
stub("df", 'echo "Avail"; echo "  200G"\n')
r = subprocess.run(["bash", f"{REPO}/scripts/download-abliterated.sh", "gufo", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert r.returncode == 1 and "already there" not in r.stdout and os.path.exists(f"{home}/hf-calls"), (r.returncode, r.stdout, r.stderr)
# a resume counts the shards already finished: 90 GB done, so 50 GB free covers the rest
stub("df", 'echo "Avail"; echo "  50G"\n')
stub("du", 'case "$*" in *incomplete*) printf "0G\\ttotal\\n" ;; *) printf "90G\\ttotal\\n" ;; esac\n')
r = subprocess.run(["bash", f"{REPO}/scripts/download-abliterated.sh", "gufo", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert "only 50 GB free" not in r.stderr, r.stderr
stub("df", 'echo "Avail"; echo "  200G"\n')
for f in abl_shards[1:]:
    open(f, "w").write("abc")
os.remove(f"{home}/hf-calls")
r = subprocess.run(["bash", f"{REPO}/scripts/download-abliterated.sh", "gufo", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert r.returncode == 0 and "already there" in r.stdout and "verified" in r.stdout and not os.path.exists(f"{home}/hf-calls"), (r.returncode, r.stdout, r.stderr)
# download-stock.sh resumes: hf's partial files (under <root>/.cache/huggingface/download/, outside the quant folder) count as there
os.remove(shards[-1])
stub("df", 'echo "Avail"; echo "  30G"\n')
stub("du", 'case "$*" in *huggingface/download*) printf "90G\\ttotal\\n" ;; *) printf "1G\\ttotal\\n" ;; esac\n')
r = subprocess.run(["timeout", "3", "bash", f"{REPO}/scripts/download-stock.sh", "--yes"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
assert "only 30 GB free" not in r.stderr and os.path.exists(f"{home}/hf-calls"), (r.returncode, r.stdout, r.stderr)
ls.shutdown()
# Ctrl-C stops a download for good: real hf lets running files finish after SIGINT (it outlived the wizard, and hf_dl's retry
# loop restarted it). This fake hf ignores SIGINT the same way; Ctrl-C on the terminal must still end it, with no retry.
import pty, select, time
fake = os.path.join(T, "fakehf")
open(fake, "w").write("#!/usr/bin/env python3\nimport signal, sys, time\nsignal.signal(signal.SIGINT, lambda *a: None)\n"
                       "sys.exit(0) if '--dry-run' in sys.argv else time.sleep(60)\n")
os.chmod(fake, 0o755)
pid, fd = pty.fork()
if pid == 0:
    os.execvpe("bash", ["bash", "-c", f'. "{REPO}/scripts/lib-hf.sh"; hf_dl some/repo f.gguf --local-dir "{T}/dl"'], dict(env, HF_BIN=fake))
out, t0 = b"", time.time()
while time.time() - t0 < 2:
    if select.select([fd], [], [], 0.1)[0]:
        out += os.read(fd, 4096)
hf = [l.split()[0] for l in subprocess.run(["ps", "-o", "pid=,args=", "--ppid", str(pid)], capture_output=True, text=True).stdout.splitlines() if "fakehf" in l]
os.write(fd, b"\x03")
t0, st = time.time(), None
while st is None and time.time() - t0 < 5:  # the old loop kept going (retry after retry): fail, do not hang
    done, s = os.waitpid(pid, os.WNOHANG)
    st = s if done else time.sleep(0.05)
if st is None:
    os.kill(pid, 9)
    [os.kill(int(p), 9) for p in hf if os.path.exists(f"/proc/{p}")]
    raise AssertionError("hf_dl still running 5 s after Ctrl-C")
try:
    while select.select([fd], [], [], 0.2)[0]:
        out += os.read(fd, 4096)
except OSError:
    pass  # the terminal closes with the shell
time.sleep(0.3)
assert hf and not any(os.path.exists(f"/proc/{p}") for p in hf), hf
assert os.waitstatus_to_exitcode(st) == 130 and b"download stopped" in out and b"resuming" not in out, (st, out)
# hf's messages under the one-line progress: each on its own line (they ran on from the progress text); a read timeout and
# hf's "Trying to resume" become one short line naming the file, other messages print as hf wrote them
open(fake, "w").write("#!/usr/bin/env python3\nimport sys\nif '--dry-run' in sys.argv: print('[dry-run] Will download 1 files (out of 1) totalling 1.0G.'); sys.exit()\n"
                       "sys.stderr.write('Error while downloading from https://huggingface.co/r/resolve/abc/UD/f-00001-of-00002.gguf: The read operation timed out\\n'"
                       "'Trying to resume download...\\nStill waiting to acquire lock on /tmp/.gitignore.lock (elapsed: 0.1 seconds)\\nsomething else\\n')\n")
pid, fd = pty.fork()
if pid == 0:
    os.execvpe("bash", ["bash", "-c", f'. "{REPO}/scripts/lib-hf.sh"; hf_dl some/repo f.gguf --local-dir "{T}/dl"'], dict(env, HF_BIN=fake))
out = b""
try:
    while select.select([fd], [], [], 5)[0]:
        out += os.read(fd, 4096)
except OSError:
    pass
os.waitpid(pid, 0)
assert b"\r\x1b[K  ! f-00001-of-00002.gguf: the server stopped sending; hf resumes it" in out and b"\r\x1b[K  something else" in out, out
assert b"Trying to resume" not in out and b"read operation" not in out and b"acquire lock" not in out, out

# 8. osmos: --install and the first start pick the same dense overlay. The saved q5k / q8 answers are each one ./harness config
#    row that only some packs show; another model's answer must not make the start fetch a second overlay (or strip the first)
lib, models, agent = (os.path.join(T, "osmos", d) for d in ("lib", "models", "agent"))
for d in (f"{lib}/tools/install", f"{lib}/bin", agent):
    os.makedirs(d)
for p, body in ((f"{lib}/tools/install/osmos_install.py", "import sys; print('install:' + ' '.join(sys.argv[1:]))\n"),
                (f"{lib}/bin/osmos-api", "print('served')\n")):
    open(p, "w").write("#!/usr/bin/env python3\n" + body)
    os.chmod(p, 0o755)
json.dump({"packs": {p: {"dense_q5k": "q5k", "dense_q8": "q8"} for p in ("nemochonk-flash", "nemochonk-nano-liberated")},
           "files": {k: {"repo": "o/r", "path": f"{k}.gguf", "bytes": 1, "sha256": "0"} for k in ("q5k", "q8")}},
          open(f"{lib}/tools/install/packs.json", "w"))
for pack, saved, keep, other in (("nemochonk-flash", {"osmos_q8_dense": True}, "q5k", "q8"),
                                 ("nemochonk-flash", {"osmos_q8_dense": False}, "q5k", "q8"),
                                 ("nemochonk-nano-liberated", {"osmos_q5k_dense": False}, "q8", "q5k")):
    d = os.path.join(models, pack)
    os.makedirs(d, exist_ok=True)
    json.dump(saved, open(f"{agent}/harness-extras.json", "w"))
    oenv = dict(env, OSMOS_DIR=lib, OSMOS_MODELS=models, OSMOS_PACK=pack, PI_CODING_AGENT_DIR=agent, XDG_CACHE_HOME=f"{T}/osmos/cache")
    for k in ("OSMOS_Q5K_DENSE", "OSMOS_Q8_DENSE", "OSMOS_INT4", "OSMOS_WEIGHTS"):
        oenv.pop(k, None)
    osmos = lambda *a: subprocess.run(["bash", f"{REPO}/server/start-osmos.sh", *a], env=oenv, capture_output=True, text=True, timeout=30)
    r = osmos("--install")
    assert f"--{keep}-dense" in r.stdout and f"--{other}-dense" not in r.stdout, (pack, saved, r.stdout, r.stderr)
    for f in ("m.gguf", f"{keep}.gguf"):  # what that install leaves on disk
        open(f"{d}/{f}", "w").write("x")
    json.dump({"model": f"{d}/m.gguf", "overlay": f"{d}/{keep}.gguf"}, open(f"{d}/osmos.json", "w"))
    r = osmos()
    assert r.stdout.strip() == "served" and json.load(open(f"{d}/osmos.json"))["overlay"] == f"{d}/{keep}.gguf", (pack, saved, r.stdout, r.stderr)
print("ok")
