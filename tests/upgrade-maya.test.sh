#!/usr/bin/env bash
# scripts/upgrade-maya.sh against a fake Project Maya repo (git tags, maya.sh starting a stub HTTP server):
# normal upgrade with a local edit kept, already current, conflicting local edit refused before stopping, slow decode
# rolled back, dead start rolled back, and a non-Maya server on the port left alone.
#   tests/upgrade-maya.test.sh
# shellcheck disable=SC2034  # check() reads OUT, RC ... through eval
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${MAYA_TEST_PORT:-18093}
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); S=$T/state
mkdir -p "$T/bin"; printf '#!/bin/sh\nexit 0\n' > "$T/bin/docker"; chmod +x "$T/bin/docker"; export PATH="$T/bin:$PATH"  # never the real docker
trap '[ -f "$S/pid" ] && kill "$(cat "$S/pid")" 2>/dev/null; pkill -f "$T/" 2>/dev/null; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" MAYA_DIR="$T/maya" MAYA_PORT=$PORT MAYA_POLL_S=1 MAYA_WAIT_S=8
export GIT_CONFIG_GLOBAL="$T/gitconfig"
mkdir -p "$HOME" "$PI_CODING_AGENT_DIR" "$S" "$MAYA_DIR"
cat > "$GIT_CONFIG_GLOBAL" <<'EOF'
[user]
 name = t
 email = t@t
[init]
 defaultBranch = main
[protocol "file"]
 allow = always
EOF

cat > "$T/fake_maya.py" <<'PY'
import http.server, json, os, sys, time
a = sys.argv[1:]
port = int(a[a.index("--port") + 1]) if "--port" in a else 8080
slow = os.environ.get("FAKE_SLOW") == "1"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/health":
            self.send({"status": "ok", "max_context": 131072, "version": "1.2.39", "model_label": "GLM-5.3-Flash · Maya-S"})
        elif self.path.startswith("/props"):
            self.send({"default_generation_settings": {"n_ctx": 131072}, "total_slots": 1})
        else:
            self.send({"data": [{"id": "maya-maya-s-v2-iq2_xxs"}]})
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if b"Count from" in raw:
            if slow: time.sleep(1.5)
            n = 1
        else:
            n = 300
        self.send({"choices": [{"message": {"content": "OK"}}], "usage": {"completion_tokens": n}})
time.sleep(float(os.environ.get("FAKE_LOAD_S", "1.5")))  # like Maya: the port opens only once the model is loaded
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY

# the fake repo: v1.1 normal + local-edit file, v1.2 slow decode, v1.3 dead start, v1.4 conflicting edit, v1.5 never loads
cd "$T" || exit 1
mkdir src && cd src && git init -q
printf 'import runpy\nrunpy.run_path("%s", run_name="__main__")\n' "$T/fake_maya.py" > maya.py
cat > maya.sh <<SH
#!/bin/sh
cd "\$(dirname "\$0")" || exit 1
mode=\$(cat MODE 2>/dev/null || echo normal)
[ "\$mode" = dead ] && exit 1
[ "\$mode" = slow ] && export FAKE_SLOW=1
[ "\$mode" = hang ] && export FAKE_LOAD_S=600
exec python3 maya.py "\$@"
SH
chmod +x maya.sh
printf '#!/bin/sh\nexit 0\n' > setup.sh
printf 'top\nmid\nedit-me\n' > host.txt
rel() { echo "$1" > VERSION; [ -n "${2:-}" ] && printf '%s\n' "$2" > MODE || printf 'normal\n' > MODE; git add -A; git commit -qm "$1"; git tag "v$1"; }
rel 1.0.0
sed -i 's/^top$/top-1.1/' host.txt; rel 1.1.0
git checkout -q -b broken v1.1.0; rel 1.2.0 slow; rel 1.3.0 dead; git checkout -q main
git checkout -q -b hang v1.1.0; rel 1.5.0 hang; git checkout -q main
git checkout -q -b conflict v1.1.0; sed -i 's/^edit-me$/release-edit/' host.txt; rel 1.4.0; git checkout -q main
git clone -q --bare "$T/src" "$T/origin.git"
git clone -q "$T/origin.git" "$MAYA_DIR"
cd "$MAYA_DIR" && git checkout -q v1.0.0 && git checkout -q -B main v1.0.0
printf '{}' > "$MAYA_DIR/maya-maya-s-v2-iq2_xxs.json"
cd "$REPO" || exit 1
PINS="$PI_CODING_AGENT_DIR/harness-pins"

up(){ curl -sf -m 2 "http://127.0.0.1:$PORT/health" | grep -q max_context; }
start(){ setsid nohup bash "$REPO/server/start-maya.sh" > "$T/start.log" 2>&1 < /dev/null & }
wait_up(){ for _ in $(seq 1 40); do up && return 0; sleep 0.25; done; return 1; }
run(){ bash "$REPO/scripts/upgrade-maya.sh" "$@" 2>&1; }
maya_procs(){ pgrep -cf "maya\.py --config $MAYA_DIR/"; }
second(){ timeout 30 bash "$REPO/server/start-maya.sh" 2>&1; }

start
check "v1.0.0 is up" 'wait_up'

echo "== normal upgrade to v1.1.0 keeps a local edit away from the release's lines"
printf 'mine\n' >> "$MAYA_DIR/host.txt"
OUT=$(run v1.1.0); RC=$?
check "exits 0 and says OK" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "^OK: Maya"'
check "checkout is on v1.1.0 and still on branch main" '[ "$(git -C "$MAYA_DIR" describe --tags)" = v1.1.0 ] && [ "$(git -C "$MAYA_DIR" symbolic-ref --short -q HEAD)" = main ]'
check "local edit and release edit are both kept" 'grep -qx mine "$MAYA_DIR/host.txt" && grep -qx top-1.1 "$MAYA_DIR/host.txt"'
check "the upgrade named the kept edit" 'echo "$OUT" | grep -q "keeping your local edits: host.txt"'
check "v1.1.0 is serving" 'up'
check "pins keep v1.0.0 as the rollback" 'grep -qx MAYA_TAG=v1.1.0 "$PINS" && grep -qx PREV_MAYA_TAG=v1.0.0 "$PINS"'

echo "== already on it"
OUT=$(run v1.1.0); check "second run: nothing to do" '[ $? = 0 ] && echo "$OUT" | grep -q "nothing to do"'

echo "== a release conflicting with a local edit is refused before anything is stopped"
git -C "$MAYA_DIR" checkout -q -- host.txt
sed -i 's/^edit-me$/mine-conflicting/' "$MAYA_DIR/host.txt"
OUT=$(run v1.4.0); RC=$?
check "exit 1 with the conflict reason" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "changes the same lines as your local edits"'
check "old server never stopped and checkout stayed at v1.1.0" 'up && [ "$(git -C "$MAYA_DIR" describe --tags)" = v1.1.0 ] && grep -qx top-1.1 "$MAYA_DIR/host.txt" && grep -qx mine-conflicting "$MAYA_DIR/host.txt"'
git -C "$MAYA_DIR" checkout -q -- host.txt

echo "== a release whose decode falls below the floor rolls back"
OUT=$(run v1.2.0); RC=$?
check "exit 1, says rolling back to v1.1.0" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "rolling back to v1.1.0"'
check "v1.1.0 serving again before exit" 'echo "$OUT" | grep -q "v1.1.0 is serving again" && up'
check "checkout and pins are back on v1.1.0" '[ "$(git -C "$MAYA_DIR" describe --tags)" = v1.1.0 ] && grep -qx MAYA_TAG=v1.1.0 "$PINS" && grep -qx PREV_MAYA_TAG=v1.0.0 "$PINS"'

echo "== a release that dies at start rolls back"
OUT=$(run v1.3.0); RC=$?
check "exit 1 and v1.1.0 serving again" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "v1.1.0 is serving again" && up'
check "checkout is on v1.1.0" '[ "$(git -C "$MAYA_DIR" describe --tags)" = v1.1.0 ]'

echo "== a release still loading at the timeout is stopped before the old one starts again"
cp -r "$MAYA_DIR" "$T/other-maya"  # someone else's Maya, also still loading: not ours to stop
(cd "$T/other-maya" && FAKE_LOAD_S=600 exec setsid python3 maya.py --config "$T/other-maya/x.json" --port $((PORT+1))) >/dev/null 2>&1 & OTHERMAYA=$!
OUT=$(run v1.5.0); RC=$?
check "exit 1 and v1.1.0 serving again" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "v1.1.0 is serving again" && up'
check "the loading v1.5.0 is gone: one Maya from this checkout" '[ "$(maya_procs)" = 1 ]'
check "a Maya from another checkout is left alone" 'kill -0 "$OTHERMAYA"'
kill "$OTHERMAYA"

echo "== a second start-maya.sh is refused while Maya serves, and while it is still loading"
OUT=$(second); RC=$?
check "refused while serving" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "already loading or running" && [ "$(maya_procs)" = 1 ]'
pkill -f "maya\.py --config $MAYA_DIR/"; sleep 0.5
FAKE_LOAD_S=600 start; sleep 1.5
OUT=$(second); RC=$?
check "refused while loading" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "already loading or running" && [ "$(maya_procs)" = 1 ]'
pkill -f "maya\.py --config $MAYA_DIR/"; sleep 0.5
start; wait_up

echo "== another server on the port is neither stopped nor taken for Maya"
P=$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -oE 'pid=[0-9]+' | head -1 | cut -d= -f2)
[ -n "$P" ] && kill "$P" 2>/dev/null; sleep 0.5
python3 "$T/fake_maya.py" --port "$PORT" >/dev/null 2>&1 & OTHER=$!
echo "$OTHER" > "$S/pid"
sleep 0.5
# make it answer like a llama/Strata server (Strata 0.2.37+ sends max_context too, cwd outside the Maya checkout)
kill "$OTHER" 2>/dev/null; sleep 0.2
cat > "$T/other.py" <<'PY'
import http.server, json, sys
port = int(sys.argv[1])
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = json.dumps({"status": "ok", "max_context": 131072, "service": "strata"} if self.path == "/health" else {"data": [{"id": "stub-model"}]}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY
python3 "$T/other.py" "$PORT" >/dev/null 2>&1 & OTHER=$!
echo "$OTHER" > "$S/pid"
sleep 0.5
OUT=$(run v1.0.0); RC=$?
check "exit 1 naming the other server" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "something else serves"'
check "other server still alive and checkout unchanged" 'kill -0 "$(cat "$S/pid")" 2>/dev/null && [ "$(git -C "$MAYA_DIR" describe --tags)" = v1.1.0 ]'

echo "== a container on the port (root's docker-proxy: ss shows no pid) is not taken for Maya either"
kill "$(cat "$S/pid")" 2>/dev/null; sleep 0.3
printf '#!/bin/sh\n[ "$1 $2" = "ps -q" ] && echo c0ffee\n' > "$T/bin/docker"
OUT=$(run v1.0.0); RC=$?
check "exit 1 naming the other server, checkout unchanged" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "something else serves" && [ "$(git -C "$MAYA_DIR" describe --tags)" = v1.1.0 ]'

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; exit 1; }
