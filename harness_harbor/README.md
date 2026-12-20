# Harbor adapter for Local AI Harness

Runs Local AI Harness inside [Harbor](https://harborframework.com) task containers (Terminal-Bench 2.1, DeepSWE v1.1, and custom Docker tasks) using the same `Pi` adapter contract as `huggingface/oppi`.

## What gets uploaded into each container

Only the container-safe subset of extensions is uploaded to `/tmp/local-ai-harness/` (zero host-only services: no sidecar `:8090`, no NPU `:8731`, no Serena MCP, no interactive `taint-gate` prompts):

- `harness_harbor/harbor-mode/`: ~270-token static headless prompt (drops Pi's `<docs>` block to keep fixed per-call cost low; asks for deliverables that run without packages the agent installed, since a separate test run checks them), append-only wall-clock budget notes at 50% (switch to the simplest approach if not converging), 75% and 90% (budget read from the task's `[agent].timeout_sec`; `HARNESS_TRIAL_TIMEOUT_S` overrides it when a job scales the timeout), automatic `stopReason="length"` recovery (up to 2 retries when output hits `max_tokens` with no tool call), soft loop nudges (3x identical failures or 5 failures in the last 8 calls), and a compact `search_code` tool backed by `semble` registered only when `semble` is on `PATH` and `cwd` has ≥100 source files (keeping small terminal tasks at 4 tools; `HARNESS_HARBOR_FORCE_SEMBLE=1` overrides).
- `extensions/tool-hardening/`: cross-harness argument aliases + loud missing-arg errors, compact line-numbered diffs on `edit`, image path labels on `read`, and POSIX file-backed `bash` with 300s default timeout (clamped against remaining `HARNESS_TRIAL_TIMEOUT_S` so late commands leave wrap-up time) and foreground-only timeout cleanup so `&` servers survive.
- `extensions/tool-trim/`: ANSI/`\r`/repeated-line collapse, 12k-char head+tail truncation on `bash` (`TOOL_TRIM_MAX_CHARS=12000`), 20k-char head+tail truncation on unbounded `read` (`TOOL_TRIM_MAX_READ_CHARS=20000`), and append-only unchanged file re-read deduplication (`TOOL_TRIM_NO_SERENA_NUDGE=1` suppresses the whole-file read nudge).
- `extensions/syntax-guard.ts`: immediate single-file syntax check after `edit`/`write` (Python AST, `bash -n`, `gofmt -e`, `node --check`, `bun`, `JSON.parse`).
- `extensions/image-prune.ts`: stepped sticky batch image pruning (`PI_IMAGE_PRUNE_AT`, default 12, drops older images down to `PI_MAX_HISTORY_IMAGES=4`) so intermediate turns preserve KV prefix cache.

During `install()`, `LocalAiHarness` installs Pi 1.2.0 from `harness_harbor/lock/` via `npm ci --ignore-scripts --no-audit --no-fund` when the requested version matches the lockfile (falling back to Harbor's default `Pi.install()` otherwise), and runs a best-effort install of `semble==0.9.2` + offline model warm when the container has ≥100 source files (`HARNESS_HARBOR_NO_SEMBLE=1` disables this).

## Quick local A/B against your local engine

```bash
uv tool install harbor
python3 harness_harbor/make_config.py /tmp/ab.json \
  --tasks-dir /path/to/tblite-verified \
  --tasks broken-python,sympy-bug-fix,todos-api \
  --agents pi,local-ai-harness \
  --base-url http://host.docker.internal:18753/v1 \
  --model Qwen4-35B-A3B-Ciru-MASTERCLASS
PYTHONPATH=. harbor run -c /tmp/ab.json
```
