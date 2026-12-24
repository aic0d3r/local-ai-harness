#!/usr/bin/env bash
# scripts/upgrade-strata.sh (Docker route) against a fake docker: a script in PATH whose "images" and "containers" live in a
# temp dir and whose `run` starts a tiny stub engine. No GPU, no network, nothing on the real box is stopped: the normal
# upgrade (pull, restart on the new digest, acceptance), a release that fails acceptance (rolled back to the digest that was
# running, which serves again before the script exits), one that never answers (rolled back too), and a gufo container on
# the same port left alone. Everything lives in a temp dir; it needs the port below free.
#   tests/upgrade-strata.test.sh
# shellcheck disable=SC2034  # the check() expressions read OUT, RC ... through eval
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${STRATA_TEST_PORT:-18092}
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
OUTS=()
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); S=$T/state
trap 'for p in "$S"/pid.*; do [ -f "$p" ] && kill "$(cat "$p")" 2>/dev/null; done; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" STRATA_DATA="$T/data" STRATA_PORT=$PORT FAKE_STATE=$S
export STRATA_POLL_S=1 STRATA_WAIT_S=8 STRATA_MODEL=qwen36-q4 STRATA_IMAGE=ghcr.io/niko1221/strata:latest-test
unset API_KEY
mkdir -p "$HOME" "$PI_CODING_AGENT_DIR" "$STRATA_DATA" "$S" "$T/bin"

# the "engine" behind docker run: /v1/models, and a chat completion that answers OK and reports 1 token; FAKE_SLOW makes the
# decode check fail (a 1.5 s reply for 1 token = 0.7 t/s, below the 15 t/s floor). With API_KEY set (the Docker route) it wants it
cat > "$T/fake_strata.py" <<'PY'
import http.server, json, os, sys, time
port, slow = int(sys.argv[1]), os.environ.get("FAKE_SLOW") == "1"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        key = os.environ.get("API_KEY")
        if key and self.headers.get("Authorization") != f"Bearer {key}":
            self.send_response(401); self.end_headers(); return
        b = json.dumps({"data": [{"id": "stub-model"}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if slow and b"Count from" in body: time.sleep(1.5)
        b = json.dumps({"choices": [{"message": {"content": "OK"}}], "usage": {"completion_tokens": 1}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY

# fake docker. The registry's tag -> digest is $S/tagref:<tag>; `pull` is what moves the LOCAL tag ($S/local:<tag>) and marks
# the digest present, so `image inspect <tag>` before a pull names the digest that is really running, as on a real box.
# One Strata container (c1: the stub engine's pid) and one unrelated container (g1: a sleep, "gufo on the same port").
# Every pull, stop and run is logged to $S/log.
cat > "$T/bin/docker" <<'DK'
#!/usr/bin/env bash
set -u
S=$FAKE_STATE; PORT=$STRATA_PORT; T=$(dirname "$S")
log(){ echo "$*" >> "$S/log"; }
present(){ [ -f "$S/present:${1##*@}" ]; }
local_digest(){ echo "${1%:*}@$(cat "$S/local:${1##*:}" 2>/dev/null || echo sha256:none)"; }
digest_of(){ case "$1" in *@sha256:*) echo "$1" ;; *) local_digest "$1" ;; esac; }
pid_of(){ cut -d'|' -f2 "$S/c.$1" 2>/dev/null; }
running(){ [ -n "$(pid_of c1)" ] && kill -0 "$(pid_of c1)" 2>/dev/null; }
case "$1" in
  pull) case "$2" in *@sha256:*) d=$2 ;; *) d=$(echo "${2%:*}@$(cat "$S/tagref:${2##*:}")"); echo "${d##*@}" > "$S/local:${2##*:}" ;; esac
        touch "$S/present:${d##*@}"; log "pull $2"; exit 0 ;;
  image) ref=${*: -1}; d=$(digest_of "$ref"); present "$d" && echo "$d"; exit 0 ;;  # image inspect -f FMT REF
  ps) case "$*" in *name=^strata-*) running && echo c1 ;; *publish=*) running && echo c1; [ -f "$S/c.g1" ] && kill -0 "$(pid_of g1)" 2>/dev/null && echo g1 ;; esac; exit 0 ;;
  inspect) id=${*: -1}; cut -d'|' -f1 "$S/c.$id" 2>/dev/null; exit 0 ;;  # inspect -f FMT ID -> the image it runs
  stop|rm) for id in "$@"; do case "$id" in c1|g1) if [ -n "$(pid_of "$id")" ] && kill -0 "$(pid_of "$id")" 2>/dev/null; then log "stop $id"; kill "$(pid_of "$id")"; fi; rm -f "$S/c.$id" ;; esac; done; exit 0 ;;
  run) case "$*" in *--entrypoint*) exit 0 ;; esac
       ref=${*: -1}; d=$(digest_of "$ref"); log "run $d"; echo "$*" > "$S/last_run_args"; echo $$ > "$S/pid.c1"; echo "$ref|$$" > "$S/c.c1"
       if [ ! -f "$S/c.g1" ]; then sleep 100000 & echo $! > "$S/pid.g1"; echo "ghcr.io/gufo-org/toolboxes/gufo-runtime:1|$!" > "$S/c.g1"; fi
       grep -qx "${d##*@}" "$S/dead" 2>/dev/null && exec sleep 100000
       grep -qx "${d##*@}" "$S/slow" 2>/dev/null && export FAKE_SLOW=1
       if [ -f "$S/dl" ]; then echo "    Downloading the model files: 7.5 of 37.1 GB"; sleep 1.5; fi
       exec python3 "$T/fake_strata.py" "$PORT" ;;
  *) exit 0 ;;
esac
DK
chmod +x "$T/bin/docker"; export PATH="$T/bin:$PATH"
echo "sha256:aaaa" > "$S/tagref:latest-test"; docker pull ghcr.io/niko1221/strata:latest-test
up(){ curl -sf -m 2 -H "Authorization: Bearer $(cat "$STRATA_DATA/harness-key" 2>/dev/null)" "http://127.0.0.1:$PORT/v1/models" >/dev/null; }
wait_up(){ for _ in $(seq 1 40); do up && return 0; sleep 0.25; done; return 1; }
start(){ setsid nohup bash "$REPO/server/start-strata.sh" > "$T/start.log" 2>&1 < /dev/null & }
run(){ bash "$REPO/scripts/upgrade-strata.sh" "$@" 2>&1; }
runp(){ OUT=$(run); RC=$?; OUTS+=("$OUT"); }  # not OUT=$(run) at the call sites: RC must be the script's, and OUTS must survive the subshell
serving_digest(){ grep '^run ' "$S/log" | tail -1 | cut -d' ' -f2; }
gufo_alive(){ kill -0 "$(cat "$S/pid.g1")" 2>/dev/null; }

echo "== Strata aaaa serving, the tag moved to bbbb: pull, restart on the new digest, acceptance passes"
STRATA_DRAFTING=dflash2 STRATA_LOOP=on STRATA_VISION=cpu start; check "aaaa is up" 'wait_up'
check "STRATA_DRAFTING, STRATA_LOOP and STRATA_VISION forward to docker run" 'grep -q -- "-e DRAFTING=dflash2" "$S/last_run_args" && grep -q -- "-e LOOP=on" "$S/last_run_args" && grep -q -- "-e VISION=cpu" "$S/last_run_args"'
check "Strata's key is not on the docker command line, which any user can read" 'grep -q -- "-e API_KEY " "$S/last_run_args" && ! grep -q "$(cat "$STRATA_DATA/harness-key")" "$S/last_run_args"'
check "a per-model preset keeps Strata's saved launch from colliding after a model switch" 'grep -q -- "-e PRESET=harness-qwen36-q4" "$S/last_run_args"'
echo "sha256:bbbb" > "$S/tagref:latest-test"
runp
check "exits 0 and says OK" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "^OK: Strata .*updated and answering"'
check "the acceptance battery answered (with the image key sent)" 'echo "$OUT" | grep -q "answer: .OK."'
check "the new digest is what runs" '[ "$(serving_digest)" = "ghcr.io/niko1221/strata@sha256:bbbb" ] && up'
check "the old container was stopped by id, the new one started once" '[ "$(grep -c "^stop c1" "$S/log")" = 1 ] && [ "$(grep -c "^run " "$S/log")" = 2 ]'
check "the gufo container on the same port was not stopped" '! grep -q "^stop g1" "$S/log" && gufo_alive'
PINS=$PI_CODING_AGENT_DIR/harness-pins
check "floats on the tag, aaaa kept as the ./harness config rollback" 'grep -qx "STRATA_IMAGE=ghcr.io/niko1221/strata:latest-test" "$PINS" && grep -qx "PREV_STRATA_IMAGE=ghcr.io/niko1221/strata@sha256:aaaa" "$PINS"'

echo "== the tag has not moved: nothing restarted"
runp
check "exits 0, says so, no stop or run" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "nothing restarted" && [ "$(grep -c "^run " "$S/log")" = 2 ] && [ "$(grep -c "^stop c1" "$S/log")" = 1 ] && up'

echo "== a release that fails the decode check is rolled back to the digest that was running"
echo "sha256:cccc" > "$S/tagref:latest-test"; echo "sha256:cccc" > "$S/slow"
runp
check "exit 1, says it rolls back to bbbb" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "rolling back to sha256:bbbb"'
check "bbbb is serving again before the script exits" 'echo "$OUT" | grep -q "sha256:bbbb is serving again" && [ "$(serving_digest)" = "ghcr.io/niko1221/strata@sha256:bbbb" ] && up'
mkdir -p "$T/kfd/1"; printf 'gfx_target_version 110501\n' > "$T/kfd/1/properties"  # a gfx1151 box: the launcher's own tag, not STRATA_IMAGE
check "the next start runs bbbb too, not the tag that now points at cccc" '[ "$(env -u STRATA_IMAGE KFD_NODES="$T/kfd" STRATA_TAG=latest-test bash "$REPO/server/start-strata.sh" --print-image)" = "ghcr.io/niko1221/strata@sha256:bbbb" ]'
check "the failed image was run first, its container stopped after" 'grep -q "^run ghcr.io/niko1221/strata@sha256:cccc" "$S/log" && [ "$(grep -c "^pull " "$S/log")" = 4 ] && [ "$(grep -c "^stop c1" "$S/log")" = 3 ]'
rm -f "$S/slow"

echo "== a release that never answers is rolled back too"
echo "sha256:dddd" > "$S/tagref:latest-test"; echo "sha256:dddd" > "$S/dead"
runp
check "exit 1 after the wait, says it rolls back" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "not answering after 8s" && echo "$OUT" | grep -q "rolling back to sha256:bbbb"'
check "bbbb is serving again" '[ "$(serving_digest)" = "ghcr.io/niko1221/strata@sha256:bbbb" ] && up'
rm -f "$S/dead"

echo "== a normal upgrade after that: eeee"
echo "sha256:eeee" > "$S/tagref:latest-test"
runp
check "upgrade to eeee succeeds" '[ "$RC" = 0 ] && [ "$(serving_digest)" = "ghcr.io/niko1221/strata@sha256:eeee" ] && up'
check "the failed upgrades left the rollback alone; eeee's is bbbb" 'grep -qx "PREV_STRATA_IMAGE=ghcr.io/niko1221/strata@sha256:bbbb" "$PINS" && [ "$(grep -c ^PREV_ "$PINS")" = 1 ]'
check "the gufo container was never stopped in any scenario" '! grep -q "^stop g1" "$S/log" && gufo_alive'

echo "== Strata down under a TTY with HARNESS_INDENT: says starting and surfaces download progress"
docker stop c1 >/dev/null 2>&1; docker stop g1 >/dev/null 2>&1; sleep 0.5
echo "sha256:ff00" > "$S/tagref:latest-test"; touch "$S/dl"
rm -f "$STRATA_DATA/harness-key"  # never started: no key yet, the first start writes it
OUT_PTY=$(HARNESS_INDENT="  " python3 -c 'import os, pty, select, subprocess, sys
m, s = pty.openpty()
p = subprocess.Popen(["bash", sys.argv[1]], stdin=s, stdout=s, stderr=s, close_fds=True)
os.close(s); buf = bytearray()
while True:
    if not select.select([m], [], [], 10)[0]: break
    try: chunk = os.read(m, 4096)
    except OSError: break
    if not chunk: break
    buf.extend(chunk)
os.close(m); p.wait(); sys.stdout.buffer.write(buf); sys.exit(p.returncode)' "$REPO/scripts/upgrade-strata.sh"); RC_PTY=$?
rm -f "$S/dl"; OUTS+=("$OUT_PTY")
check "exits 0, indents steps, says starting Strata (not restarting)" '[ "$RC_PTY" = 0 ] && printf "%s" "$OUT_PTY" | grep -q "  \[2/3\] starting Strata (log: ~/.cache/strata-upgrade.log.server)"'
check "shows live download progress from the server log on a TTY" 'printf "%s" "$OUT_PTY" | grep -q "waiting for Strata .*Downloading the model files: 7.5 of 37.1 GB"'

echo "== Strata down, gufo answering on its port: refused before anything is pulled or stopped"
docker stop c1 >/dev/null 2>&1; sleep 0.5
PULLS=$(grep -c '^pull ' "$S/log"); echo "sha256:ffff" > "$S/tagref:latest-test"
runp
check "exit 1, names the other server, nothing pulled, gufo kept" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "something else serves" && [ "$(grep -c "^pull " "$S/log")" = "$PULLS" ] && gufo_alive'
docker stop g1 >/dev/null 2>&1; sleep 0.5  # free the port for the stopped-Strata cases below

echo "== Strata down after a rollback: the old image is the pinned digest, not the moved tag"
printf 'BASE_STRATA_IMAGE=ghcr.io/niko1221/strata:latest-test\nSTRATA_IMAGE=ghcr.io/niko1221/strata@sha256:bbbb\n' > "$PINS"
echo "sha256:cccc" > "$S/local:latest-test"  # the tag's local image was the rejected one
mkdir -p "$T/kfd/1"; printf 'gfx_target_version 110501\n' > "$T/kfd/1/properties"
echo "sha256:7777" > "$S/tagref:latest-test"; echo "sha256:7777" > "$S/slow"
OUT=$(KFD_NODES="$T/kfd" STRATA_TAG=latest-test STRATA_IMAGE= bash "$REPO/scripts/upgrade-strata.sh" 2>&1); RC=$?; OUTS+=("$OUT")
check "a failed upgrade while stopped rolls back to the pinned bbbb, not the tag's cccc" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "rolling back to sha256:bbbb" && [ "$(serving_digest)" = "ghcr.io/niko1221/strata@sha256:bbbb" ]'
rm -f "$S/slow"; docker stop c1 >/dev/null 2>&1; sleep 0.5
# a docker run re-created the fake gufo container: drop it so nothing answers on the port for this stopped-Strata case
kill "$(cut -d'|' -f2 "$S/c.g1" 2>/dev/null)" 2>/dev/null; rm -f "$S/c.g1"

echo "== Strata down and already on the newest image: the rollback offered before stays"
printf 'BASE_STRATA_IMAGE=ghcr.io/niko1221/strata:latest-test\nSTRATA_IMAGE=ghcr.io/niko1221/strata:latest-test\nPREV_STRATA_IMAGE=ghcr.io/niko1221/strata@sha256:bbbb\n' > "$PINS"
OUT=$(KFD_NODES="$T/kfd" STRATA_TAG=latest-test STRATA_IMAGE= bash "$REPO/scripts/upgrade-strata.sh" 2>&1); RC=$?; OUTS+=("$OUT")
check "exits 0 and keeps PREV_STRATA_IMAGE" '[ "$RC" = 0 ] && grep -qx "PREV_STRATA_IMAGE=ghcr.io/niko1221/strata@sha256:bbbb" "$PINS" && up'
docker stop c1 >/dev/null 2>&1; sleep 0.5

echo "== a different saved model gets its own launch preset"
STRATA_MODEL=mistral-5-nano-compact start; check "another model is up" 'wait_up'
check "the other model uses its own preset" 'grep -q -- "-e PRESET=harness-mistral-5-nano-compact" "$S/last_run_args"'
docker stop c1 >/dev/null 2>&1; sleep 0.5
STRATA_MODEL=mistral-5-nano-iq3_s start; check "mistral-5-nano-iq3_s is up" 'wait_up'
check "mistral-5-nano-iq3_s forwards FAMILY=nemochonk, MODEL=GSQ-RCO-IQ3_S and its own preset" 'grep -q -- "-e FAMILY=nemochonk" "$S/last_run_args" && grep -q -- "-e MODEL=GSQ-RCO-IQ3_S" "$S/last_run_args" && grep -q -- "-e PRESET=harness-mistral-5-nano-iq3_s" "$S/last_run_args"'
docker stop c1 >/dev/null 2>&1; sleep 0.5
STRATA_MODEL=muse-glimmer-1.5 start; check "muse-glimmer-1.5 is up" 'wait_up'
check "muse-glimmer-1.5 forwards FAMILY=glimmer, MODEL=GSQ-RCO-IQ3_S and its own preset" 'grep -q -- "-e FAMILY=glimmer" "$S/last_run_args" && grep -q -- "-e MODEL=GSQ-RCO-IQ3_S" "$S/last_run_args" && grep -q -- "-e PRESET=harness-muse-glimmer-1.5" "$S/last_run_args"'
docker stop c1 >/dev/null 2>&1; sleep 0.5
STRATA_MODEL=deepseek-1214-strata start; check "deepseek-1214-strata is up" 'wait_up'
check "deepseek-1214-strata forwards FAMILY=deepseek41, MODEL=GSQ-RCO-IQ1_S and its own preset" 'grep -q -- "-e FAMILY=deepseek41" "$S/last_run_args" && grep -q -- "-e MODEL=GSQ-RCO-IQ1_S" "$S/last_run_args" && grep -q -- "-e PRESET=harness-deepseek-1214-strata" "$S/last_run_args"'
docker stop c1 >/dev/null 2>&1; sleep 0.5

echo "== source rollback waits until the restored server answers before exiting"
docker stop c1 >/dev/null 2>&1 || true
SR="$T/src-strata"
mkdir -p "$SR"
git -C "$SR" init -q
git -C "$SR" config user.email t@t
git -C "$SR" config user.name t
cat > "$SR/setup.py" <<'PY'
# stub
PY
cat > "$SR/update.sh" <<SH
#!/bin/sh
git checkout -q "\$(cat "$T/next" 2>/dev/null || echo v2)"
SH
cat > "$SR/setup.sh" <<'SH'
#!/bin/sh
exit 0
SH
cat > "$SR/run-unsloth-ud-q4_k_xl.sh" <<SH
#!/bin/sh
if [ "\$(cat "$SR/ver")" = "v2" ]; then
  FAKE_SLOW=1 exec python3 "$T/fake_strata.py" "$PORT"
fi
sleep 1.2
exec python3 "$T/fake_strata.py" "$PORT"
SH
echo v1 > "$SR/ver"
chmod +x "$SR/update.sh" "$SR/setup.sh" "$SR/run-unsloth-ud-q4_k_xl.sh"
git -C "$SR" add -A && git -C "$SR" commit -qm v1 && git -C "$SR" tag v1
echo v2 > "$SR/ver" && git -C "$SR" add ver && git -C "$SR" commit -qm v2 && git -C "$SR" tag v2
echo v3 > "$SR/ver" && git -C "$SR" add ver && git -C "$SR" commit -qm v3 && git -C "$SR" tag v3
git -C "$SR" checkout -q -B main v1
# run stub server as serve/server.py so upgrade-strata.sh recognizes its /proc/$PID/cmdline
mkdir -p "$SR/serve"
cat > "$SR/serve/server.py" <<PY
import os, sys, time
open(f"$S/pid.srv{os.getpid()}", "w").write(str(os.getpid()))
ver = open("$SR/ver").read().strip()
if ver == "v2":
    os.environ["FAKE_SLOW"] = "1"
else:
    time.sleep(600 if ver == "v3" else 1.2)  # v3 never gets as far as opening its port
exec(open("$T/fake_strata.py").read(), {"__name__": "__main__", "sys": sys})
PY
setsid nohup bash -c "cd '$SR' && exec python3 serve/server.py $PORT" > "$T/src-start.log" 2>&1 < /dev/null &
check "source Strata v1 is up" 'wait_up'
OUT_SRC=$(STRATA_SOURCE=1 STRATA_DIR="$SR" STRATA_IMAGE= STRATA_POLL_S=1 STRATA_WAIT_S=8 bash "$REPO/scripts/upgrade-strata.sh" 2>&1); RC_SRC=$?
OUTS+=("$OUT_SRC")
check "source rollback exits 1 after v2 fails decode" '[ "$RC_SRC" = 1 ] && echo "$OUT_SRC" | grep -q "rolling back to v1"'
check "rolled-back source server is already answering when upgrade-strata.sh exits" 'echo "$OUT_SRC" | grep -q "v1 is serving again" && up'
src_alive(){ local f n=0; for f in "$S"/pid.srv*; do kill -0 "$(cat "$f")" 2>/dev/null && n=$((n+1)); done; echo "$n"; }

echo "== a source release still loading at the timeout is stopped before the old one starts again"
echo v3 > "$T/next"
OUT_SRC=$(STRATA_SOURCE=1 STRATA_DIR="$SR" STRATA_IMAGE= bash "$REPO/scripts/upgrade-strata.sh" 2>&1); RC_SRC=$?
OUTS+=("$OUT_SRC")
check "exit 1, v1 serving again" '[ "$RC_SRC" = 1 ] && echo "$OUT_SRC" | grep -q "v1 is serving again" && up'
check "the loading v3 is gone: one server" '[ "$(src_alive)" = 1 ]'

echo "== a second source start is refused"
OUT_SRC=$(STRATA_SOURCE=1 STRATA_DIR="$SR" STRATA_IMAGE= timeout 30 bash "$REPO/server/start-strata.sh" 2>&1); RC_SRC=$?
OUTS+=("$OUT_SRC")
check "exit 1, says so, one server" '[ "$RC_SRC" = 1 ] && echo "$OUT_SRC" | grep -q "already loading or running" && [ "$(src_alive)" = 1 ]'

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; echo "--- outputs:"; for o in "${OUTS[@]}"; do echo "$o" | grep -v '^      waiting' | tail -12; echo ---; done; exit 1; }
