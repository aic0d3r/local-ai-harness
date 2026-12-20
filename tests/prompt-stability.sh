#!/usr/bin/env bash
# Prompt-cache check: real pi + every harness extension against the stub engine. Two user turns in one process (an
# image read, then a bash tool), then the session resumed (-c) in a second process for a third. Every request must carry
# the same system prompt and tool schemas, and each request's messages must extend the previous one's. A byte that
# moves there re-prefills the whole session on a local engine. Images stay under image-prune's cap: past it, pruning
# the oldest image rewrites history on purpose.
#   bash tests/prompt-stability.sh        needs pi on PATH; skips (exit 0) without it, fails without it under CI
set -euo pipefail
command -v pi >/dev/null || { echo "skip: pi not installed"; [ -z "${CI:-}" ]; exit; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); PORT=$((20000 + RANDOM % 20000)); STUB=
trap '[ -n "$STUB" ] && kill $STUB 2>/dev/null; rm -rf "$T"' EXIT
export HOME=$T/home; A=$HOME/.pi/agent; mkdir -p "$A" "$T/proj"
cat >"$A/models.json" <<E
{"providers":{"stub":{"baseUrl":"http://127.0.0.1:$PORT/v1","api":"openai-completions","apiKey":"x","models":[{"id":"stub-model","input":["text","image"],"contextWindow":65536,"maxTokens":4096}]}}}
E
echo '{"engine":"stub","provider":"stub","model":"stub-model","npu":false}' >"$A/harness-profile.json"
cd "$T/proj"; git init -q; echo hi >a.txt
python3 -c "import base64,sys; sys.stdout.buffer.write(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=='))" >dot.png
git add .; git -c user.email=t@t -c user.name=t commit -qm init
# a cached repo map for this file set, so ling-tiny-repomap injects its section without a sidecar
CWD=$(pwd); MD=$A/repomaps/$(printf '%s' "$CWD" | sed 's/[^A-Za-z0-9]\+/-/g' | cut -c1-51)-$(printf '%s' "$CWD" | sha1sum | cut -c1-12); mkdir -p "$MD"
echo "- a.txt: greeting" >"$MD/repomap.md"; git ls-files | sha1sum | cut -d' ' -f1 >"$MD/repomap.sum"
STUB_LOG=$T/req.jsonl python3 "$REPO/tests/windows-vm/stub-engine.py" 127.0.0.1 $PORT >/dev/null 2>&1 & STUB=$!
for _ in $(seq 50); do curl -sf "http://127.0.0.1:$PORT/v1/models" >/dev/null && break; sleep 0.1; done
EXT=(); for f in "$REPO"/extensions/*.ts "$REPO"/extensions/*/index.ts; do EXT+=(-e "$f"); done
PI=(pi --offline -ne "${EXT[@]}" -nc -ns -np --session-dir "$T/sessions" --model stub/stub-model)
"${PI[@]}" -p "tool:read:path=dot.png" "bash:echo hi" >/dev/null
"${PI[@]}" -c -p "third turn" >/dev/null
python3 - "$T/req.jsonl" <<'E'
import json, sys
rs = [json.loads(l) for l in open(sys.argv[1])]
assert len(rs) >= 5, f"expected 5+ requests (2 per tool turn, the resumed turn), got {len(rs)}"
assert "<repo_map>" in rs[0]["messages"][0]["content"], "fixture: repo map section was not injected"
assert '"image_url"' in json.dumps(rs[1]["messages"]), "fixture: the image read did not reach the request"
bad = []
for i, (a, b) in enumerate(zip(rs, rs[1:]), 2):
    if a["messages"][0] != b["messages"][0]: bad.append(f"request {i}: system prompt changed")
    if a.get("tools") != b.get("tools"): bad.append(f"request {i}: tool schemas changed")
    if b["messages"][:len(a["messages"])] != a["messages"]: bad.append(f"request {i}: earlier messages rewritten")
sys.exit("FAIL prompt-stability\n  " + "\n  ".join(bad) if bad else print(f"ok prompt-stability: {len(rs)} requests, one stable prefix"))
E
