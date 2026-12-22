#!/usr/bin/env bash
# tool-hardening's bash override against real pi + the stub engine: pi's own tool work stays (PI_* env, shellCommandPrefix,
# 50KB/2000-line output truncation, an object result for codemode scripts that never throws on a non-zero exit).
#   bash tests/bash-tool.sh        needs pi on PATH; skips (exit 0) without it, fails without it under CI
set -euo pipefail
command -v pi >/dev/null || { echo "skip: pi not installed"; [ -z "${CI:-}" ]; exit; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); PORT=$((20000 + RANDOM % 20000)); STUB=
trap '[ -n "$STUB" ] && kill $STUB 2>/dev/null; rm -rf "$T"' EXIT
export HOME=$T/home; A=$HOME/.pi/agent; mkdir -p "$A" "$T/proj"
cat >"$A/models.json" <<E
{"providers":{"stub":{"baseUrl":"http://127.0.0.1:$PORT/v1","api":"openai-completions","apiKey":"x","models":[{"id":"stub-model","input":["text"],"contextWindow":65536,"maxTokens":4096}]}}}
E
echo '{"engine":"stub","provider":"stub","model":"stub-model","npu":false}' >"$A/harness-profile.json"
echo '{"shellCommandPrefix":"export PREFIX_RAN=yes"}' >"$A/settings.json"
cd "$T/proj"; git init -q; echo hi >a.txt
python3 "$REPO/tests/windows-vm/stub-engine.py" 127.0.0.1 $PORT >/dev/null 2>&1 & STUB=$!
for _ in $(seq 50); do curl -sf "http://127.0.0.1:$PORT/v1/models" >/dev/null && break; sleep 0.1; done
EXT=(); for f in "$REPO"/extensions/*.ts "$REPO"/extensions/*/index.ts; do EXT+=(-e "$f"); done
PI=(pi --offline -ne "${EXT[@]}" -e builtin:codemode -nc -ns -np --session-dir "$T/sessions" --model stub/stub-model --tools +codemode)
OUT=$("${PI[@]}" -p 'bash:echo $PI_MODEL $PREFIX_RAN' 2>&1)
echo "$OUT" | grep -q 'RESULT: stub-model yes' || { echo "FAIL: PI_MODEL or shellCommandPrefix lost"; echo "$OUT"; exit 1; }
OUT=$("${PI[@]}" -p 'bash:seq 1 5000' 2>&1)
echo "$OUT" | grep -q 'Showing lines 3001-5000 of 5000' || { echo "FAIL: output not cut to 2000 lines"; echo "$OUT"; exit 1; }
OUT=$("${PI[@]}" -p 'tool:codemode:code=const r = await tools.bash({command:"echo hi"}); return [typeof r, r.exit_code, r.truncated, r.output.trim()].join(" ")' 2>&1)
echo "$OUT" | grep -q 'object 0 false hi' || { echo "FAIL: codemode tools.bash result is not pi's structured object"; echo "$OUT"; exit 1; }
OUT=$("${PI[@]}" -p 'tool:codemode:code=try { const r = await tools.bash({command:"exit 3"}); return r.exit_code } catch (e) { return "threw " + e.message }' 2>&1)
echo "$OUT" | grep -q '^3$' || echo "$OUT" | grep -q 'Output:' && { echo "$OUT" | grep -qz 'Output:[[:space:]]*3' || { echo "FAIL: a non-zero exit threw instead of resolving"; echo "$OUT"; exit 1; }; }
echo "all checks passed"
