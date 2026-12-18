#!/usr/bin/env bash
# scripts/upgrade-gufo.sh against fake docker and fake curl: passing upgrade (moves GUFO_VERSION/GUFO_DIGEST pins),
# and failed acceptance (stops failed container, rolls back and confirms old version answers before exiting).
#   tests/upgrade-gufo.test.sh
# shellcheck disable=SC2034
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${GUFO_TEST_PORT:-18094}; GUFO_PORT=$PORT
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); S=$T/state
trap '[ -f "$S/pid" ] && kill "$(cat "$S/pid")" 2>/dev/null; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" PORT GUFO_PORT GUFO_POLL_S=1 FAKE_STATE=$S
export ENGINE_DIR="$T/models"
mkdir -p "$HOME" "$PI_CODING_AGENT_DIR" "$ENGINE_DIR/UD-Q4_K_XL" "$S" "$T/bin"
for i in 1 2 3 4; do touch "$ENGINE_DIR/UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-0000${i}-of-00004.gguf"; done
touch "$ENGINE_DIR/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf"
PINS="$PI_CODING_AGENT_DIR/harness-pins"

cat > "$T/fake_gufo.py" <<'PY'
import http.server, json, os, sys, time
port, slow = int(sys.argv[1]), os.environ.get("FAKE_SLOW") == "1"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply({"data": [{"id": "qwen3.8-flash-next", "owned_by": "gufo"}]})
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
  pull) ver=${2##*:}; echo "sha256:$ver" > "$S/digest:$ver"; exit 0 ;;
  image) ref=${*: -1}; ver=${ref##*:}; echo "${ref%:*}@$(cat "$S/digest:$ver" 2>/dev/null || echo sha256:0000)"; exit 0 ;;
  ps) alive && echo c1; exit 0 ;;
  inspect) echo "ghcr.io/gufo-org/toolboxes/gufo-runtime:0"; exit 0 ;;
  stop) alive && { kill "$(cat "$S/pid")"; rm -f "$S/pid"; sleep 0.2; }; exit 0 ;;
  run) for a in "$@"; do case "$a" in ghcr.io/*) ref=$a ;; esac; done
       echo "$ref" > "$S/c"; echo $$ > "$S/pid"
       d=${ref##*@}
       grep -qx "$d" "$S/slow" 2>/dev/null && export FAKE_SLOW=1
       exec python3 "$T/fake_gufo.py" "$PORT" ;;
  *) exit 0 ;;
esac
DK
REAL_CURL=$(command -v curl)
cat > "$T/bin/curl" <<DK
#!/usr/bin/env bash
S=$S
case "\$*" in
  *ghcr.io/token*) echo '{"token":"t"}' ;;
  *tags/list*) cat "\$S/tags" ;;
  *) exec "$REAL_CURL" "\$@" ;;
esac
DK
chmod +x "$T/bin/docker" "$T/bin/curl"; export PATH="$T/bin:$PATH"

up(){ curl -sf -m 2 "http://127.0.0.1:$PORT/v1/models" | grep -q '"owned_by": *"gufo"'; }
echo '{"tags":["0.99.0"]}' > "$S/tags"
setsid nohup bash "$REPO/server/start-gufo-flashnext.sh" > "$T/g0.log" 2>&1 < /dev/null &
for _ in $(seq 1 20); do up && break; sleep 0.2; done

OUT1=$(bash "$REPO/scripts/upgrade-gufo.sh" 2>&1); RC1=$?
check "normal upgrade passes and updates pins" '[ "$RC1" = 0 ] && grep -qx "GUFO_VERSION=0.99.0" "$PINS" && grep -qx "GUFO_DIGEST=sha256:0.99.0" "$PINS" && up'

echo '{"tags":["0.99.0","0.99.1"]}' > "$S/tags"
echo "sha256:0.99.1" > "$S/slow"
OUT2=$(bash "$REPO/scripts/upgrade-gufo.sh" 2>&1); RC2=$?
check "slow decode rolls back to 0.99.0 and confirms server is answering" '[ "$RC2" = 1 ] && echo "$OUT2" | grep -q "rolling back to 0.99.0" && echo "$OUT2" | grep -q "0.99.0 is serving again" && up'
check "pins stayed on 0.99.0 after rollback" 'grep -qx "GUFO_VERSION=0.99.0" "$PINS"'

# Qwen4 saved on a pin too old for it (0.38.1 < its gufo_min 0.40.0): the upgrade is the way there, so it must load it on the new image
Q4="$T/qwen4"; export GUFO_QWEN4_DIR=$Q4; mkdir -p "$Q4/UD-Q4_K_XL"
for i in 1 2; do touch "$Q4/UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-0000${i}-of-00002.gguf"; done; touch "$Q4/mmproj-BF16.gguf"
echo qwen4-q4 > "$PI_CODING_AGENT_DIR/harness-model"
sed -i 's/^GUFO_VERSION=.*/GUFO_VERSION=0.38.1/' "$PINS"
echo '{"tags":["0.99.0","0.99.1","0.99.2"]}' > "$S/tags"
OUT3=$(bash "$REPO/scripts/upgrade-gufo.sh" 2>&1); RC3=$?
check "Qwen4 on a too-old pin upgrades onto the new image" '[ "$RC3" = 0 ] && grep -qx "GUFO_VERSION=0.99.2" "$PINS" && grep -q "0.99.2" "$S/c" && up'

# gufo down, another server on its port (Strata, strix-llama.cpp): refused at once, not after a 900 s wait
docker stop c1
for _ in $(seq 1 50); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null || break; sleep 0.2; done  # the fake gufo lets go of the port
python3 -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1 & OTHER=$!
for _ in $(seq 1 50); do curl -s -m 1 -o /dev/null "http://127.0.0.1:$PORT/" && break; sleep 0.2; done
echo '{"tags":["0.99.0","0.99.1","0.99.2","0.99.3"]}' > "$S/tags"
OUT4=$(bash "$REPO/scripts/upgrade-gufo.sh" 2>&1); RC4=$?
kill "$OTHER" 2>/dev/null
check "another server on the port: refused, pin unchanged" '[ "$RC4" = 1 ] && echo "$OUT4" | grep -q "something else serves" && grep -qx "GUFO_VERSION=0.99.2" "$PINS"'

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; exit 1; }
