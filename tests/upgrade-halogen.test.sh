#!/usr/bin/env bash
# scripts/upgrade-halogen.sh against fake docker, hf, curl and pi: passing upgrade (pins move, prunes old),
# failed decode (NPU files restored, rolls back to old pin), and --no-pi (skips pi smoke without rolling back).
#   tests/upgrade-halogen.test.sh
# shellcheck disable=SC2034
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${HALOGEN_TEST_PORT:-18731}
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); S=$T/state
trap '[ -f "$S/pid" ] && kill "$(cat "$S/pid")" 2>/dev/null; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" HALOGEN_PORT=$PORT HALOGEN_POLL_S=1 FAKE_STATE=$S
export HALOGEN_XRT_LIB="$T/xrt" VISION=0 HALOGEN_CTX=65536
mkdir -p "$HOME/.models/halogen-qwen3.8-flash-next/npu" "$PI_CODING_AGENT_DIR" "$S" "$T/bin" "$T/xrt"
touch "$HOME/.models/halogen-qwen3.8-flash-next/qwen38-flash-next-v2.hgn" \
      "$T/xrt/libxrt_coreutil.so.2" "$T/xrt/libxrt_core.so.2" "$T/xrt/libxrt_driver_xdna.so.2"
echo "v0" > "$HOME/.models/halogen-qwen3.8-flash-next/npu/marker"
export HALOGEN_MODELS="$HOME/.models"
PINS="$PI_CODING_AGENT_DIR/harness-pins"
DEF=$(grep -oE '^DEFAULT_TAG=[0-9.a-z]+' "$REPO/server/start-halogen.sh" | cut -d= -f2)

cat > "$T/fake_hal.py" <<'PY'
import http.server, json, os, sys, time
port, ver, slow = int(sys.argv[1]), sys.argv[2], os.environ.get("FAKE_SLOW") == "1"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self.reply({"version": ver, "prompt_cache": {"enabled": True}})
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/v1/moderations":
            return self.reply({"results": [{"flagged": False}]})
        if self.path == "/v1/embeddings":
            return self.reply({"data": [{"embedding": [0.1]}]})
        if slow: time.sleep(0.5)
        self.reply({"choices": [{"message": {"content": "OK"}}], "usage": {"completion_tokens": 10 if slow else 300}})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY

cat > "$T/bin/docker" <<'DK'
#!/usr/bin/env bash
S=$FAKE_STATE; T=$(dirname "$S"); PORT=$HALOGEN_PORT
alive(){ [ -f "$S/pid" ] && kill -0 "$(cat "$S/pid")" 2>/dev/null; }
case "$1" in
  pull) tag=${2##*:}; ver=$(cat "$S/tagver:$tag" 2>/dev/null || echo "$tag")
        echo "sha256:$ver" > "$S/digest:$ver"; echo "$ver" > "$S/tagver:$ver"; exit 0 ;;
  image) case "$*" in
           *inspect*-f*version*) ref=${*: -1}; tag=${ref##*:}; cat "$S/tagver:$tag" 2>/dev/null || echo "$tag" ;;
           *inspect*-f*RepoDigests*) ref=${*: -1}; tag=${ref##*:}; ver=$(cat "$S/tagver:$tag" 2>/dev/null || echo "$tag"); echo "${ref%:*}@$(cat "$S/digest:$ver")" ;;
           *inspect*-f*Id*) ref=${*: -1}; ver=${ref##*:}; [ -f "$S/digest:$ver" ] && echo "id:$ver" ;;
           *images*) ;;
         esac; exit 0 ;;
  ps) alive && echo c1; exit 0 ;;
  inspect) case "$*" in *Config.Image*) cat "$S/c" ;; *) ;; esac; exit 0 ;;
  stop) alive && { kill "$(cat "$S/pid")"; rm -f "$S/pid"; sleep 0.2; }; exit 0 ;;
  run) ref=${*: -1}; echo "$ref" > "$S/c"; echo $$ > "$S/pid"
       ver=${ref##*@}; ver=${ver##*:}
       grep -qx "$ver" "$S/slow" 2>/dev/null && export FAKE_SLOW=1
       exec python3 "$T/fake_hal.py" "$PORT" "$ver" ;;
  *) exit 0 ;;
esac
DK
cat > "$T/bin/hf" <<'HF'
#!/usr/bin/env bash
[ ! -f "$FAKE_STATE/hf_fail" ]
HF
cat > "$T/bin/pi" <<'PI'
#!/usr/bin/env bash
echo "OK"
PI
chmod +x "$T/bin/docker" "$T/bin/hf" "$T/bin/pi"; export PATH="$T/bin:$PATH"

up(){ curl -sf -m 2 "http://127.0.0.1:$PORT/health" | grep -q "\"version\": \"$1\""; }
echo "$DEF" > "$S/tagver:$DEF"; echo "sha256:$DEF" > "$S/digest:$DEF"
echo "0.99.0" > "$S/tagver:latest"; echo "0.99.0" > "$S/tagver:0.99.0"
setsid nohup bash -c "docker run --rm ghcr.io/peonist-ai/halogen-flash-server:$DEF" > "$T/s0.log" 2>&1 < /dev/null &
sleep 0.5

OUT1=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC1=$?
check "normal upgrade passes and pins 0.99.0" '[ "$RC1" = 0 ] && grep -q "HALOGEN_IMAGE_TAG=0.99.0" "$PINS" && up "0.99.0"'

echo "0.99.1" > "$S/tagver:latest"; echo "0.99.1" > "$S/tagver:0.99.1"; echo "0.99.1" > "$S/slow"
OUT2=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC2=$?
check "slow decode rolls back to 0.99.0 and restores NPU backup" '[ "$RC2" = 1 ] && echo "$OUT2" | grep -q "rolling back to 0.99.0" && up "0.99.0" && [ -d "$HOME/.models/halogen-qwen3.8-flash-next/npu-0.99.1-failed" ]'

echo "0.99.2" > "$S/tagver:latest"; echo "0.99.2" > "$S/tagver:0.99.2"
echo "none" > "$PI_CODING_AGENT_DIR/harness-agent"
rm -f "$T/bin/pi"
OUT3=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC3=$?
check "--no-pi install skips pi smoke without rolling back" '[ "$RC3" = 0 ] && echo "$OUT3" | grep -q "skipped (pi not wired)" && grep -q "HALOGEN_IMAGE_TAG=0.99.2" "$PINS" && up "0.99.2"'

echo "0.99.3" > "$S/tagver:latest"; echo "0.99.3" > "$S/tagver:0.99.3"; touch "$S/hf_fail"
PID0=$(cat "$S/pid")
OUT4=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC4=$?
check "a failed NPU refresh leaves the running server alone (no stop, no restart)" '[ "$RC4" = 1 ] && echo "$OUT4" | grep -q "nothing was stopped" && [ "$(cat "$S/pid")" = "$PID0" ] && up "0.99.2" && grep -q "HALOGEN_IMAGE_TAG=0.99.2" "$PINS"'
rm -f "$S/hf_fail"

echo "flint-q4" > "$PI_CODING_AGENT_DIR/harness-model"
OUT5=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC5=$?
check "flint-q4 saved model is refused before pull/NPU refresh" '[ "$RC5" = 1 ] && echo "$OUT5" | grep -q "switch to Flash-Next, Qwen4, or Qwen3.8-27B first" && [ "$(cat "$S/pid")" = "$PID0" ] && up "0.99.2"'

echo "inkling2-mini" > "$PI_CODING_AGENT_DIR/harness-model"
OUT5B=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC5B=$?
check "inkling2-mini saved model is refused before pull/NPU refresh" '[ "$RC5B" = 1 ] && echo "$OUT5B" | grep -q "switch to Flash-Next, Qwen4, or Qwen3.8-27B first" && [ "$(cat "$S/pid")" = "$PID0" ] && up "0.99.2"'

echo "qwen4-q4" > "$PI_CODING_AGENT_DIR/harness-model"
mkdir -p "$HOME/.models/halogen-qwen4-35b-a3b-ht4"
touch "$HOME/.models/halogen-qwen4-35b-a3b-ht4/qwen4-35b-a3b-ht4.hgn"
echo "0.99.4" > "$S/tagver:latest"; echo "0.99.4" > "$S/tagver:0.99.4"
OUT6=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC6=$?
check "qwen4-q4 upgrade skips NPU probes and pins HALOGEN_QWEN4_TAG=0.99.4" '[ "$RC6" = 0 ] && echo "$OUT6" | grep -q "skipping NPU" && grep -q "HALOGEN_QWEN4_TAG=0.99.4" "$PINS" && up "0.99.4"'

echo "qwen4-ht5" > "$PI_CODING_AGENT_DIR/harness-model"
mkdir -p "$HOME/.models/halogen-qwen4-35b-a3b-ht5"
touch "$HOME/.models/halogen-qwen4-35b-a3b-ht5/qwen4-35b-a3b-ht5.hgn"
echo "0.99.4b" > "$S/tagver:latest"; echo "0.99.4b" > "$S/tagver:0.99.4b"
OUT6B=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC6B=$?
check "qwen4-ht5 upgrade skips NPU probes and pins HALOGEN_QWEN4_TAG=0.99.4b" '[ "$RC6B" = 0 ] && echo "$OUT6B" | grep -q "skipping NPU" && grep -q "HALOGEN_QWEN4_TAG=0.99.4b" "$PINS" && up "0.99.4b"'

echo "qwen38-27b" > "$PI_CODING_AGENT_DIR/harness-model"
mkdir -p "$HOME/.models/halogen-qwen3.8-27b-ht4"
touch "$HOME/.models/halogen-qwen3.8-27b-ht4/qwen38-27b-ht4.hgn"
echo "0.99.5" > "$S/tagver:latest"; echo "0.99.5" > "$S/tagver:0.99.5"
OUT7=$(bash "$REPO/scripts/upgrade-halogen.sh" 2>&1); RC7=$?
check "qwen38-27b upgrade skips NPU probes and pins HALOGEN_QWEN4_TAG=0.99.5" '[ "$RC7" = 0 ] && echo "$OUT7" | grep -q "skipping NPU" && grep -q "HALOGEN_QWEN4_TAG=0.99.5" "$PINS" && up "0.99.5"'
rm -f "$PI_CODING_AGENT_DIR/harness-model"

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; exit 1; }
