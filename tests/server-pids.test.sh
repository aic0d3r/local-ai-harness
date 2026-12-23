#!/usr/bin/env bash
# server_pids (scripts/lib-docker.sh), what stop-all and the upgraders kill by: only a process whose own program is the server,
# never one that just mentions it (a pi subagent's task). Fake servers are sleeps with the real argv shapes; nothing is signalled.
#   tests/server-pids.test.sh
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/scripts/lib-docker.sh"
fails=0
T=$(mktemp -d); PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null; rm -rf "$T"' EXIT
D="$T/my engines"  # a space: paths are read from argv, not split out of one command line
mkdir -p "$D/.venv/bin" "$D/serve" "$D/bin"
ln -s "$(command -v python3)" "$D/.venv/bin/python"
for f in serve/server.py maya.py loom-serve vllm llama-server; do echo 'import time; time.sleep(60)' > "$D/$f"; done
cp "$(command -v bash)" "$D/bin/osmos-api"; cp "$(command -v bash)" "$D/bin/osmos-serve"  # not sleep: Ubuntu's is a multi-call coreutils that refuses another name
PY="$D/.venv/bin/python"
bg() { "$@" & PIDS+=($!); }
bg "$PY" "$D/serve/server.py" --engine strata --port 1; strata=$!
cd "$D" || exit 1
bg "$PY" maya.py --config c.json; maya=$!
bg "$PY" -u serve/server.py --engine maya; child=$!
bg bin/osmos-api -c 'sleep 60; :'; api=$!
bg "$D/bin/osmos-serve" -c 'sleep 60; :'; serve=$!
bg "$PY" loom-serve --listen=127.0.0.1:18753; loom=$!
bg "$PY" vllm serve m --served-model-name ciru-inkling-2-mini; vllm=$!
bg "$PY" llama-server -m x.gguf -a ling3.0-tiny; tiny=$!
TASK="stop serve/server.py --engine strata, maya.py --config, bin/osmos-serve, loom-serve --served-model-name ciru-x -a ling3.0-tiny"
bg python3 -c 'import time; time.sleep(60)' "$TASK"
bg python3 -c 'import time; time.sleep(60)' "$D/bin/osmos-serve"
bg sh -c 'sleep 60; :' bin/osmos-serve
bg bash -lc 'sleep 60; : bin/osmos-serve'
sleep 0.5
# only our own processes count: this may run beside real engines
is() { # label, expected pids, server_pids args...
  local label=$1 want got; want=$(tr ' ' '\n' <<< "$2" | sort); shift 2
  got=$(server_pids "$@" | grep -Fxf <(printf '%s\n' "${PIDS[@]}") | sort)
  if [ "$got" = "$want" ]; then echo "  ok   $label"; else echo "  FAIL $label: want ${want//$'\n'/ }, got ${got//$'\n'/ }"; fails=$((fails+1)); fi
}
is "strata" "$strata" strata
is "maya and its server child" "$maya $child" maya
is "osmos api and serve" "$api $serve" osmos
is "osmos of one checkout, relative argv too" "$api $serve" osmos "$D"
is "osmos of another checkout" "" osmos "$T/other"
is "ciru: loom-serve and vLLM" "$loom $vllm" ciru
is "ciru: loom-serve on another port is not ours" "$vllm" ciru --listen=127.0.0.1:1
is "sidecar" "$tiny" sidecar
[ "$fails" = 0 ] && echo "all checks passed" || { echo "$fails check(s) failed"; exit 1; }
