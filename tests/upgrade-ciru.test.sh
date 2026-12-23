#!/usr/bin/env bash
# scripts/upgrade-ciru.sh against fake hrx-loom server: passing loom upgrade (pins CIRU_LOOM_VERSION),
# failed acceptance (rolls back to old version), and tess-4.5 refusal. Then the Inkling path (a git tag, vLLM in python's name):
# the old server is really stopped before the new one is tested, a version that crashes is rolled back, a stranger on the port refused.
#   tests/upgrade-ciru.test.sh
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${CIRU_TEST_PORT:-18763}
fails=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; fails=$((fails+1)); fi; }
if (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null; then echo "port $PORT is already in use" >&2; exit 2; fi

T=$(mktemp -d); S=$T/state
trap 'kill ${OTHER:-} $(pgrep -f "$T/") 2>/dev/null; rm -rf "$T"' EXIT
# HARNESS_SKIP_ENGINE_CHECK: engines running on this box for real are not part of the test
export HARNESS_SKIP_ENGINE_CHECK=1 HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" CIRU_PORT=$PORT CIRU_POLL_S=1 CIRU_WAIT_S=10 FAKE_STATE=$S
export CIRU_LOOM_VENV="$T/venv" CIRU_MODELS="$T/models" HF_ENDPOINT=http://127.0.0.1:9  # nothing there: verify-hf.py passes offline
MDIR="$CIRU_MODELS/Qwen4-35B-A3B-Ciru-MASTERCLASS"
mkdir -p "$PI_CODING_AGENT_DIR" "$S" "$T/bin" "$CIRU_LOOM_VENV/bin" "$CIRU_LOOM_VENV/lib/python3.12/site-packages/hrx_loom-0.3.0.dist-info" "$MDIR/parameter"
echo "qwen4-q4" > "$PI_CODING_AGENT_DIR/harness-model"
echo '{}' > "$MDIR/model.json"
for f in winner-v5e-core-00001-of-00002.gguf ple-00002-of-00002.gguf mtp-foundry-g4.gguf dflash2-qwen4-q4_k.gguf mmproj-Qwen4-35B-A3B-BF16.gguf; do
  echo x > "$MDIR/parameter/$f"
done
PINS="$PI_CODING_AGENT_DIR/harness-pins"

mkdir -p "$T/py"; cat > "$T/py/loom-serve" <<'PY'
import http.server, json, os, sys, time
port, ver = int(sys.argv[1]), sys.argv[2]
slow = ver == "0.3.2"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, o):
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self.reply({"data": [{"id": f"Qwen4-35B-A3B-Ciru-MASTERCLASS-{ver}"}]})
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if slow: time.sleep(0.5)
        self.reply({"choices": [{"message": {"content": "OK"}}], "usage": {"completion_tokens": 5 if slow else 300}})
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
PY

cat > "$CIRU_LOOM_VENV/bin/loom-serve" <<'LS'
#!/usr/bin/env bash
S=$FAKE_STATE; T=$(dirname "$S")
ver=$(ls -d "$CIRU_LOOM_VENV"/lib/python*/site-packages/hrx_loom-*.dist-info | head -1 | sed 's|.*/hrx_loom-||;s|\.dist-info$||')
echo $$ > "$S/pid"
exec python3 "$T/py/loom-serve" "$CIRU_PORT" "$ver"  # shows in ps as hrx-loom's own script does: python .../loom-serve
LS
cat > "$CIRU_LOOM_VENV/bin/python" <<'PY'
#!/usr/bin/env bash
exit 0
PY
cat > "$T/bin/uv" <<'UV'
#!/usr/bin/env bash
for a in "$@"; do
  case "$a" in hrx-loom*==*)
    v=${a##*==}
    rm -rf "$CIRU_LOOM_VENV"/lib/python*/site-packages/hrx_loom-*.dist-info
    [ "$v" = "0.3.3" ] && exit 1
    mkdir -p "$CIRU_LOOM_VENV/lib/python3.12/site-packages/hrx_loom-$v.dist-info" ;;
  esac
done
UV
cat > "$T/bin/hf" <<'HF'
#!/usr/bin/env bash
exit 0
HF
cat > "$T/bin/docker" <<'DK'
#!/usr/bin/env bash
exit 0
DK
chmod +x "$CIRU_LOOM_VENV/bin/loom-serve" "$CIRU_LOOM_VENV/bin/python" "$T/bin/uv" "$T/bin/hf" "$T/bin/docker"
export PATH="$T/bin:$PATH"
setsid nohup bash "$CIRU_LOOM_VENV/bin/loom-serve" > "$T/s0.log" 2>&1 < /dev/null &
sleep 0.5
up(){ curl -sf -m 2 "http://127.0.0.1:$PORT/v1/models" | grep -q "$1"; }

OUT1=$(HARNESS_NO_HF_VERIFY=1 bash "$REPO/scripts/upgrade-ciru.sh" 0.3.1 2>&1); RC1=$?
check "loom upgrade passes and pins 0.3.1" '[ "$RC1" = 0 ] && grep -q "CIRU_LOOM_VERSION=0.3.1" "$PINS" && up "0.3.1"'

OUT2=$(HARNESS_NO_HF_VERIFY=1 bash "$REPO/scripts/upgrade-ciru.sh" 0.3.2 2>&1); RC2=$?
check "slow decode rolls back to 0.3.1" '[ "$RC2" = 1 ] && echo "$OUT2" | grep -q "rolling back to hrx-loom 0.3.1" && up "0.3.1" && grep -q "CIRU_LOOM_VERSION=0.3.1" "$PINS"'

OUT2B=$(HARNESS_NO_HF_VERIFY=1 bash "$REPO/scripts/upgrade-ciru.sh" 0.3.3 2>&1); RC2B=$?
check "mid-install uv failure rolls back to 0.3.1" '[ "$RC2B" = 1 ] && echo "$OUT2B" | grep -q "rolling back to hrx-loom 0.3.1" && up "0.3.1" && grep -q "CIRU_LOOM_VERSION=0.3.1" "$PINS"'

M5DIR="$CIRU_MODELS/Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS"
mkdir -p "$M5DIR/parameter"
echo '{}' > "$M5DIR/model.json"
for f in nemochonk-base.safetensors nemochonk-mx.safetensors nemochonk-masterclass-v2-dense.safetensors nemochonk-phead128k-g4.safetensors nemochonk-vision.safetensors; do
  echo x > "$M5DIR/parameter/$f"
done
echo "mistral-5-nano" > "$PI_CODING_AGENT_DIR/harness-model"
NEW_M5_REV="1111111111111111111111111111111111111111"
OUT_M5=$(HARNESS_NO_HF_VERIFY=1 bash "$REPO/scripts/upgrade-ciru.sh" "$NEW_M5_REV" 2>&1); RC_M5=$?
check "mistral-5-nano HF rev upgrade passes and pins CIRU_M5N_REV" '[ "$RC_M5" = 0 ] && grep -q "CIRU_M5N_REV=$NEW_M5_REV" "$PINS"'

M5CDIR="$CIRU_MODELS/Mistral-5-Nano-95B-A7B-Ciru-CROWN"
mkdir -p "$M5CDIR/parameter"
echo '{}' > "$M5CDIR/model.json"
for f in nemochonk-base.safetensors nemochonk-mx.safetensors nemochonk-crown-dense.safetensors nemochonk-blk40-g4.safetensors nemochonk-phead128k-g4.safetensors nemochonk-vision.safetensors; do
  echo x > "$M5CDIR/parameter/$f"
done
echo "mistral-5-nano-crown" > "$PI_CODING_AGENT_DIR/harness-model"
NEW_M5C_REV="2222222222222222222222222222222222222222"
OUT_M5C=$(HARNESS_NO_HF_VERIFY=1 bash "$REPO/scripts/upgrade-ciru.sh" "$NEW_M5C_REV" 2>&1); RC_M5C=$?
check "mistral-5-nano-crown HF rev upgrade passes and pins CIRU_M5N_CROWN_REV" '[ "$RC_M5C" = 0 ] && grep -q "CIRU_M5N_CROWN_REV=$NEW_M5C_REV" "$PINS"'

echo "tess-4.5" > "$PI_CODING_AGENT_DIR/harness-model"
OUT3=$(bash "$REPO/scripts/upgrade-ciru.sh" v1.8.0 2>&1); RC3=$?
check "tess-4.5 is refused" '[ "$RC3" = 1 ] && echo "$OUT3" | grep -q "bundled runtime"'

# Inkling 2 Mini: a runtime checkout with release tags, whose install.sh writes a serve.sh that execs vLLM as the real one does
echo "inkling2-mini" > "$PI_CODING_AGENT_DIR/harness-model"
kill $(pgrep -f "$T/py/loom-serve"); for _ in $(seq 1 25); do up . || break; sleep 0.2; done
export CIRU_DIR="$T/ciru-inkling"; INK="$CIRU_MODELS/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151"
mkdir -p "$CIRU_DIR/scripts" "$INK" "$CIRU_MODELS/Inkling-2-Mini-DFlash2" "$HOME/.venvs/inkling-halo/bin"
echo x > "$INK/model-00001-of-00001.safetensors"; touch "$INK/WEIGHTS.sha256"; echo '{}' > "$CIRU_MODELS/Inkling-2-Mini-DFlash2/config.json"
cp "$CIRU_LOOM_VENV/bin/python" "$HOME/.venvs/inkling-halo/bin/python"; cp "$T/py/loom-serve" "$T/py/vllm-serve"
cat > "$CIRU_DIR/scripts/install.sh" <<'IN'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do [ "$1" = --prefix ] && P=$2; shift; done
mkdir -p "$P"
{ echo '#!/usr/bin/env bash'
  case "$P" in *v1.9.0) echo 'echo "no GPU memory" >&2; exit 1' ;; *) echo "exec python3 $(dirname "$CIRU_DIR")/py/vllm-serve $CIRU_PORT ${P##*-} \"\$@\"" ;; esac; } > "$P/serve.sh"
chmod +x "$P/serve.sh"
IN
g(){ git -C "$CIRU_DIR" -c user.name=t -c user.email=t@t "$@"; }
g init -q; g add -A; for v in v1.7.0 v1.8.0 v1.9.0; do g commit -q --allow-empty -m $v; g tag $v; done
g checkout -q v1.7.0; bash "$REPO/server/start-ciru.sh" --install > "$T/ink0.log" 2>&1
setsid nohup bash "$REPO/server/start-ciru.sh" > "$T/ink1.log" 2>&1 < /dev/null &
for _ in $(seq 1 25); do up 1.7.0 && break; sleep 0.2; done
check "Inkling v1.7.0 is up, and only its served name says it is CIRU" 'up 1.7.0 && pgrep -f "vllm-serve .*--served-model-name ciru-inkling-2-mini" >/dev/null'
OUT4=$(bash "$REPO/scripts/upgrade-ciru.sh" v1.8.0 2>&1); RC4=$?
check "Inkling upgrade stops v1.7.0 and tests v1.8.0 itself" '[ "$RC4" = 0 ] && up 1.8.0 && [ "$(pgrep -fc "$T/py/vllm-serve")" = 1 ] && grep -qx "CIRU_TAG=v1.8.0" "$PINS"'
OUT5=$(bash "$REPO/scripts/upgrade-ciru.sh" v1.9.0 2>&1); RC5=$?
check "a version that crashes is not validated by the old server: rolled back" '[ "$RC5" = 1 ] && echo "$OUT5" | grep -q "v1.8.0 is serving again" && up 1.8.0 && grep -qx "CIRU_TAG=v1.8.0" "$PINS"'
kill $(pgrep -f "$T/py/vllm-serve"); for _ in $(seq 1 25); do up . || break; sleep 0.2; done
cp "$T/py/loom-serve" "$T/py/stranger"; python3 "$T/py/stranger" "$PORT" other & OTHER=$!
for _ in $(seq 1 25); do up other && break; sleep 0.2; done
OUT6=$(bash "$REPO/scripts/upgrade-ciru.sh" v1.9.0 2>&1); RC6=$?
check "another server on the port: refused, left running, nothing installed" '[ "$RC6" = 1 ] && echo "$OUT6" | grep -q "still answers on" && up other && [ "$(g describe --tags)" = v1.8.0 ]'

echo; [ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; exit 1; }
