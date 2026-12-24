#!/usr/bin/env bash
# scripts/upgrade-osmos.sh against a fake libosmos (a git repo with tags, a Makefile that "builds" a tiny osmos-api, and a
# bare remote), no GPU, no model, no network: the upgrade, "already current", your local edits carried over, a checkout
# that conflicts with them (refused before anything is stopped) and a release that fails to start (rolled back, old server
# serving again). Everything lives in a temp dir; it needs the port below free.
#   tests/upgrade-osmos.test.sh
# shellcheck disable=SC2034  # the check() expressions read OUT, RC ... through eval
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=18091
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); trap 'pkill -f "$T/" 2>/dev/null; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent"; mkdir -p "$HOME" "$PI_CODING_AGENT_DIR"
git config --global user.email t@t; git config --global user.name t; git config --global init.defaultBranch main
git config --global protocol.file.allow always

# the fake engine: GET /health, GET /v1/models, POST /v1/chat/completions -> "OK" and a usage count
cat > "$T/fake_api.py" <<'PY'
import http.server, json, sys
port = int(sys.argv[sys.argv.index("--port") + 1])
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.send({"status": "ok"} if self.path == "/health" else {"data": [{"id": "osmos-test"}]})
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send({"choices": [{"message": {"content": "OK"}}], "usage": {"completion_tokens": 300}})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY

# the "remote": v0.1.0 (the install), v0.2.0 (a normal release), v0.3.0 (its osmos-api dies at start), v0.4.0 (rewrites the line we edit)
mkdir "$T/src" && cd "$T/src" && git init -q
mkdir -p tools/install; printf '#!/bin/sh\n' > tools/install/osmos_install.py; chmod +x tools/install/osmos_install.py
cat > Makefile <<'MK'
all:
serve:
	@mkdir -p bin && printf '#!/bin/sh\n' > bin/osmos-serve && chmod +x bin/osmos-serve
api:
	@mkdir -p bin && { echo '#!/bin/bash'; echo '[ "$$1" = --version ] && { echo "osmos $(shell cat VERSION)"; exit 0; }'; \
	  echo '[ "$(shell cat BROKEN 2>/dev/null)" = 1 ] && exit 1'; echo 'exec -a "$$0" python3 $(FAKE) "$$0" "$$@"'; } > bin/osmos-api && chmod +x bin/osmos-api
MK
printf 'top\nmid\nedit-me\n' > host.txt
rel() { echo "$1" > VERSION; [ -n "${2:-}" ] && echo "$2" > BROKEN; [ -n "${3:-}" ] && echo "$3" > host.txt; git add -A; git commit -qm "$1"; git tag "v$1"; }
rel 0.1.0; sed -i 's/^top$/top-0.2/' host.txt; rel 0.2.0;  # 0.2.0 edits host.txt, away from our line
 rel 0.30.3; git checkout -q v0.2.0;
 git checkout -q -b broken; rel 0.3.0 1; git checkout -q main; git checkout -q -b conflict; rel 0.4.0 "" "release-edit"; git checkout -q main
git clone -q --bare "$T/src" "$T/origin.git"
git clone -q "$T/origin.git" "$T/libosmos"; cd "$T/libosmos" && git checkout -q v0.1.0 && git checkout -q -B main v0.1.0
mkdir -p "$T/models/osmos-evo-1214-s"; echo '{}' > "$T/models/osmos-evo-1214-s/osmos.json"
export OSMOS_DIR="$T/libosmos" OSMOS_MODELS="$T/models" OSMOS_PORT=$PORT OSMOS_POLL_S=1
export FAKE="$T/fake_api.py"
up() { (cd "$OSMOS_DIR" && make -s serve api >/dev/null) && setsid nohup bash "$REPO/server/start-osmos.sh" > "$T/start.log" 2>&1 < /dev/null & for _ in $(seq 1 30); do curl -sf -m1 "localhost:$PORT/health" >/dev/null && return 0; sleep 0.3; done; return 1; }
ver() { "$OSMOS_DIR/bin/osmos-api" --version; }
run() { bash "$REPO/scripts/upgrade-osmos.sh" "$@" 2>&1; }

echo "== v0.1.0 serving, upgrade to v0.2.0 with a local edit to a tracked file"
up; check "v0.1.0 is up" 'curl -sf localhost:$PORT/health >/dev/null'
echo "mine" >> "$OSMOS_DIR/host.txt"   # same file the release edits, other lines
OUT=$(run v0.2.0); RC=$?
check "exits 0 and says OK" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "^OK: osmos"'
check "the binary is rebuilt at 0.2.0" '[ "$(ver)" = "osmos 0.2.0" ]'
check "osmos answers on the new build" 'curl -sf localhost:$PORT/health >/dev/null'
check "the local edit is still there, merged with the release's" 'grep -q "^mine$" "$OSMOS_DIR/host.txt" && grep -q "^top-0.2$" "$OSMOS_DIR/host.txt"'
check "the branch moved to the release (no detached HEAD)" '[ "$(git -C "$OSMOS_DIR" symbolic-ref --short -q HEAD)" = main ] && [ "$(git -C "$OSMOS_DIR" describe --tags)" = v0.2.0 ]'
check "the upgrade said it kept the local edit" 'echo "$OUT" | grep -q "keeping your local edits: host.txt"'
check "v0.1.0 kept as the ./harness config rollback" 'grep -qx OSMOS_TAG=v0.2.0 "$PI_CODING_AGENT_DIR/harness-pins" && grep -qx PREV_OSMOS_TAG=v0.1.0 "$PI_CODING_AGENT_DIR/harness-pins"'

echo "== already on it"
OUT=$(run v0.2.0); check "second run: nothing to do, exit 0" '[ $? = 0 ] && echo "$OUT" | grep -q "nothing to do"'

echo "== a release that conflicts with the local edit is refused before anything is stopped"
git -C "$OSMOS_DIR" checkout -q -- host.txt 2>/dev/null; echo "mine-conflicting" > "$OSMOS_DIR/host.txt"
OUT=$(run v0.4.0); RC=$?
check "exit 1 with the reason" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "v0.4.0 changes the same lines as your local edits"'
check "the old server was never stopped" 'curl -sf localhost:$PORT/health >/dev/null && [ "$(ver)" = "osmos 0.2.0" ]'
check "the edit and the checkout are as they were" '[ "$(cat "$OSMOS_DIR/host.txt")" = mine-conflicting ] && [ "$(git -C "$OSMOS_DIR" describe --tags)" = v0.2.0 ] && [ -z "$(git -C "$OSMOS_DIR" stash list)" ]'
git -C "$OSMOS_DIR" checkout -q -- host.txt

echo "== a release whose osmos-api dies at start is rolled back"
OUT=$(run v0.3.0); RC=$?
check "exit 1, says it rolled back" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "rolling back to v0.2.0"'
check "0.2.0 is serving again before the script exits" 'echo "$OUT" | grep -q "v0.2.0 is serving again" && curl -sf localhost:$PORT/health >/dev/null'
check "the checkout and the binary are back on 0.2.0" '[ "$(git -C "$OSMOS_DIR" describe --tags)" = v0.2.0 ] && [ "$(ver)" = "osmos 0.2.0" ]'
check "a failed upgrade leaves the rollback alone" 'grep -qx OSMOS_TAG=v0.2.0 "$PI_CODING_AGENT_DIR/harness-pins" && grep -qx PREV_OSMOS_TAG=v0.1.0 "$PI_CODING_AGENT_DIR/harness-pins"'

echo "== ./harness config's rollback: back to the older release (HEAD on a tag, so not 'commits the release lacks')"
OUT=$(run v0.1.0); RC=$?
check "exit 0, serving 0.1.0" '[ "$RC" = 0 ] && [ "$(ver)" = "osmos 0.1.0" ] && curl -sf localhost:$PORT/health >/dev/null'
OUT=$(run v0.2.0); check "and forward again" '[ "$(ver)" = "osmos 0.2.0" ]'

echo "== a pack with a file gone is refused before anything is stopped"
P="$T/models/osmos-evo-1214-s"; touch "$P/m-00001-of-00003.gguf" "$P/m-00002-of-00003.gguf"; ln -s "$T/nowhere" "$P/patch.gguf"
echo "{\"model\": \"$P/m-00001-of-00003.gguf\", \"overlay\": \"$P/patch.gguf\"}" > "$P/osmos.json"
OUT=$(bash "$REPO/server/start-osmos.sh" --check); RC=$?; WANT=$(printf '%s\n%s' "$P/patch.gguf" "$P/m-00003-of-00003.gguf")
check "--check lists the dangling overlay and the missing shard, not the present ones" '[ "$RC" = 1 ] && [ "$OUT" = "$WANT" ]'
OUT=$(run v0.3.0); RC=$?
check "exit 1 naming the file" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "missing files" && echo "$OUT" | grep -q "patch.gguf"'
check "the old server was never stopped, nor the checkout moved" 'curl -sf localhost:$PORT/health >/dev/null && [ "$(git -C "$OSMOS_DIR" describe --tags)" = v0.2.0 ]'
touch "$P/m-00003-of-00003.gguf"; rm "$P/patch.gguf"; touch "$P/patch.gguf"
check "--check passes once every file is there" 'bash "$REPO/server/start-osmos.sh" --check'
# Qwen4's pack: the MTP drafter is inline (no file) and its own Engram table stands in for the last shard
rm "$P/m-00003-of-00003.gguf"; touch "$P/engram.gguf_file"
echo "{\"model\": \"$P/m-00001-of-00003.gguf\", \"drafter\": \"inline\", \"engram\": \"$P/engram.gguf_file\"}" > "$P/osmos.json"
check "an inline drafter and an Engram table in the last shard's place are a complete pack" 'bash "$REPO/server/start-osmos.sh" --check'
rm "$P/engram.gguf_file"
check "without its Engram table it is not" '[ "$(bash "$REPO/server/start-osmos.sh" --check)" = "$P/engram.gguf_file" ]'
touch "$P/m-00003-of-00003.gguf"
# Vision projector (e.g. Mistral 5 Pixtral 30L --vision): missing mmproj fails --check, present passes
echo "{\"model\": \"$P/m-00001-of-00003.gguf\", \"drafter\": \"inline\", \"vision\": {\"mmproj\": \"$P/mmproj.gguf\"}}" > "$P/osmos.json"
check "missing vision.mmproj fails --check" '[ "$(bash "$REPO/server/start-osmos.sh" --check)" = "$P/mmproj.gguf" ]'
touch "$P/mmproj.gguf"
check "present vision.mmproj passes --check" 'bash "$REPO/server/start-osmos.sh" --check'
# Dynamic dense quantization calibration file (libosmos v0.36.0+ --calib): missing calib fails --check, present passes
echo "{\"model\": \"$P/m-00001-of-00003.gguf\", \"dense_quant\": \"q5k\", \"calib\": \"$P/imatrix.gguf\"}" > "$P/osmos.json"
check "missing calib fails --check" '[ "$(bash "$REPO/server/start-osmos.sh" --check)" = "$P/imatrix.gguf" ]'
touch "$P/imatrix.gguf"
check "present calib passes --check" 'bash "$REPO/server/start-osmos.sh" --check'
# Runtime residual-direction adapter (libosmos v0.37.0+ --adapter): missing adapter fails --check, present passes
echo "{\"model\": \"$P/m-00001-of-00003.gguf\", \"adapter\": \"$P/adapter.gguf\"}" > "$P/osmos.json"
check "missing adapter fails --check" '[ "$(bash "$REPO/server/start-osmos.sh" --check)" = "$P/adapter.gguf" ]'
touch "$P/adapter.gguf"
check "present adapter passes --check" 'bash "$REPO/server/start-osmos.sh" --check'

echo "== another server on the port is neither stopped nor taken for osmos"
pkill -f "$OSMOS_DIR/bin/osmos-api"; for _ in $(seq 1 20); do curl -sf -m1 "localhost:$PORT/health" >/dev/null || break; sleep 0.25; done
python3 -m http.server --bind 127.0.0.1 "$PORT" >/dev/null 2>&1 & OTHER=$!
for _ in $(seq 1 20); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && break; sleep 0.25; done
OUT=$(run v0.1.0); RC=$?
check "exit 1 naming the other server, which still runs, checkout not moved" '[ "$RC" = 1 ] && echo "$OUT" | grep -q "something else serves" && kill -0 "$OTHER" && [ "$(git -C "$OSMOS_DIR" describe --tags)" = v0.2.0 ]'
kill "$OTHER"; wait "$OTHER" 2>/dev/null

echo "== --build-only builds a new tag without the pack on disk and does not start osmos"
rm -f "$P/osmos.json"
OUT=$(run --build-only v0.1.0); RC=$?
check "exit 0, built v0.1.0, server not running" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "^OK: osmos v0.2.0 → v0.1.0, built" && [ "$(ver)" = "osmos 0.1.0" ] && ! curl -sf localhost:$PORT/health >/dev/null'

echo "== v0.30.3 prints external Engram re-layout tip when a DeepSeek pack lacks engram, silent once migrated"
mkdir -p "$T/models/osmos-evo-1214-s" "$T/models/engram"
echo '{"model": "m.gguf"}' > "$T/models/osmos-evo-1214-s/osmos.json"
touch "$T/models/engram/copy.gguf"
OUT=$(run --build-only v0.30.3); RC=$?
check "v0.30.3 prints engram tip for stale DeepSeek pack" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "external Engram" && echo "$OUT" | grep -q "osmos-evo-1214-s"'
run --build-only v0.1.0 >/dev/null
echo '{"model": "m.gguf", "engram": "e.gguf"}' > "$T/models/osmos-evo-1214-s/osmos.json"
rm -f "$T/models/engram/copy.gguf"
OUT=$(run --build-only v0.30.3); RC=$?
check "v0.30.3 omits engram tip once migrated" '[ "$RC" = 0 ] && ! echo "$OUT" | grep -q "external Engram"'

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; echo "--- last output:"; echo "$OUT" | tail -15; exit 1; }
