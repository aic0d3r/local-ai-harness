#!/usr/bin/env bash
# scripts/upgrade-kyojin.sh against fake docker and fake curl: passing release upgrade (drops the GitHub tag's v,
# moves KYOJIN_VERSION/KYOJIN_DIGEST pins), failed acceptance (stops failed container, rolls back to the old pin),
# already-current no-op, and another server on the port refused.
#   tests/upgrade-kyojin.test.sh
# shellcheck disable=SC2034
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${KYOJIN_TEST_PORT:-18092}; KYOJIN_PORT=$PORT
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); S=$T/state
trap '[ -f "$S/pid" ] && kill "$(cat "$S/pid")" 2>/dev/null; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" PORT KYOJIN_PORT KYOJIN_POLL_S=1 FAKE_STATE=$S
export KYOJIN_MODEL_DIR="$T/models/glm-5.3-flash" KYOJIN_CACHE_DIR="$T/cache"
unset KYOJIN_IMAGE KYOJIN_VERSION KYOJIN_FLOAT
mkdir -p "$HOME" "$PI_CODING_AGENT_DIR" "$KYOJIN_MODEL_DIR" "$S" "$T/bin"
open_json(){ printf '%s\n' "$2" > "$1"; }
open_json "$KYOJIN_MODEL_DIR/config.json" '{"model_type": "glm4_moe"}'
open_json "$KYOJIN_MODEL_DIR/model.safetensors.index.json" '{"weight_map": {"a": "part1.safetensors"}}'
touch "$KYOJIN_MODEL_DIR/part1.safetensors"
PINS="$PI_CODING_AGENT_DIR/harness-pins"
DEF_DIGEST=$(grep -oE '^DEFAULT_DIGEST=sha256:[0-9a-f]+' "$REPO/server/start-kyojin.sh" | cut -d= -f2)
echo "1.9.3" > "$S/ver:$DEF_DIGEST"

cat > "$T/fake_kyojin.py" <<'PY'
import http.server, json, os, sys, time
port, slow = int(sys.argv[1]), os.environ.get("FAKE_SLOW") == "1"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply({"data": [{"id": "glm-5.3-exl3"}]})
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if slow and b"Count from" in body: time.sleep(1.5)
        self.reply({"choices": [{"message": {"content": "OK"}}], "usage": {"completion_tokens": 1}})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY

cat > "$T/bin/docker" <<'DK'
#!/usr/bin/env bash
S=$FAKE_STATE; T=$(dirname "$S"); PORT=$PORT
alive(){ [ -f "$S/pid" ] && kill -0 "$(cat "$S/pid")" 2>/dev/null; }
case "$1" in
  pull) ver=${2##*:}; echo "sha256:$ver" > "$S/digest:$ver"; echo "$ver" > "$S/ver:sha256:$ver"; exit 0 ;;
  image)
    [ "$2" = inspect ] || exit 0
    fmt=$4; ref=$5
    case "$fmt" in
      *RepoDigests*) tag=${ref##*:}; echo "${ref%:*}@$(cat "$S/digest:$tag" 2>/dev/null || echo sha256:0)" ;;
      *opencontainers.image.version*)
        case "$ref" in
          *@sha256:*) cat "$S/ver:${ref##*@}" 2>/dev/null ;;
          *:*) tag=${ref##*:}; [ -f "$S/digest:$tag" ] && echo "$tag" ;;
        esac ;;
      *Id*) echo "$ref" ;;
    esac; exit 0 ;;
  ps) alive && echo c1; exit 0 ;;
  inspect) echo "$(cat "$S/c")"; exit 0 ;;
  stop) alive && { kill "$(cat "$S/pid")"; rm -f "$S/pid"; sleep 0.2; }; exit 0 ;;
  images) exit 0 ;;
  rmi) exit 0 ;;
  run) for a in "$@"; do case "$a" in ghcr.io/*) ref=$a ;; esac; done
       echo "$ref" > "$S/c"; echo $$ > "$S/pid"
       d=${ref##*@}
       grep -qx "$d" "$S/slow" 2>/dev/null && export FAKE_SLOW=1
       exec python3 "$T/fake_kyojin.py" "$PORT" ;;
  *) exit 0 ;;
esac
DK
REAL_CURL=$(command -v curl)
cat > "$T/bin/curl" <<DK
#!/usr/bin/env bash
S=$S
case "\$*" in
  *api.github.com/repos/Yamz-Labs/kyojin/releases/latest*) cat "\$S/release" ;;
  *ghcr.io/token*) echo '{"token":"t"}' ;;
  *) exec "$REAL_CURL" "\$@" ;;
esac
DK
chmod +x "$T/bin/docker" "$T/bin/curl"; export PATH="$T/bin:$PATH"

up(){ curl -sf -m 2 "http://127.0.0.1:$PORT/v1/models" >/dev/null 2>&1; }
echo '{"tag_name":"v1.9.4","html_url":"https://github.com/Yamz-Labs/kyojin/releases/tag/v1.9.4"}' > "$S/release"
setsid nohup bash "$REPO/server/start-kyojin.sh" > "$T/g0.log" 2>&1 < /dev/null &
for _ in $(seq 1 20); do up && break; sleep 0.2; done
echo 0 > "$S/slow"

OUT1=$(bash "$REPO/scripts/upgrade-kyojin.sh" 2>&1); RC1=$?
check "release upgrade drops the v, passes and updates pins" '[ "$RC1" = 0 ] && grep -qx "KYOJIN_VERSION=1.9.4" "$PINS" && grep -qx "KYOJIN_DIGEST=sha256:1.9.4" "$PINS" && grep -q "@sha256:1.9.4" "$S/c" && up'

echo '{"tag_name":"v1.9.5","html_url":"https://github.com/Yamz-Labs/kyojin/releases/tag/v1.9.5"}' > "$S/release"
echo "sha256:1.9.5" > "$S/slow"
OUT2=$(bash "$REPO/scripts/upgrade-kyojin.sh" 2>&1); RC2=$?
check "slow decode rolls back to 1.9.4 and confirms server is answering" '[ "$RC2" = 1 ] && echo "$OUT2" | grep -q "rolling back to 1.9.4" && echo "$OUT2" | grep -q "1.9.4 is serving again" && up'
check "pins stayed on 1.9.4 after rollback" 'grep -qx "KYOJIN_VERSION=1.9.4" "$PINS" && grep -qx "KYOJIN_DIGEST=sha256:1.9.4" "$PINS"'

echo '{"tag_name":"v1.9.4","html_url":"https://github.com/Yamz-Labs/kyojin/releases/tag/v1.9.4"}' > "$S/release"
OUT3=$(bash "$REPO/scripts/upgrade-kyojin.sh" 2>&1); RC3=$?
check "already on the latest release: nothing to do" '[ "$RC3" = 0 ] && echo "$OUT3" | grep -q "already on 1.9.4 - nothing to do"'

# Kyojin down, another server on its port: refused at once, pin unchanged
docker stop c1
for _ in $(seq 1 50); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null || break; sleep 0.2; done
python3 -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1 & OTHER=$!
for _ in $(seq 1 50); do curl -s -m 1 -o /dev/null "http://127.0.0.1:$PORT/" && break; sleep 0.2; done
echo '{"tag_name":"v1.9.6","html_url":"https://github.com/Yamz-Labs/kyojin/releases/tag/v1.9.6"}' > "$S/release"
OUT4=$(bash "$REPO/scripts/upgrade-kyojin.sh" 2>&1); RC4=$?
kill "$OTHER" 2>/dev/null
check "another server on the port: refused, pin unchanged" '[ "$RC4" = 1 ] && echo "$OUT4" | grep -q "something else serves" && grep -qx "KYOJIN_VERSION=1.9.4" "$PINS"'

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; exit 1; }
