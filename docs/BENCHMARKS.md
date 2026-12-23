# Benchmark numbers, methodology & what was removed after testing

![Engines on Strix Halo, Qwen3.8 Flash-Next at 256k context: halogen 65 t/s decode and ~1,520 t/s cold prefill, Strata 43 and ~990, gufo 40 and ~1,270](charts/engines-strix-halo.png)

Rig: ASUS ROG Flow Z13 (Ryzen AI Max+ 395, Radeon 8060S, 128 GB unified, Linux), benches at 70 W sustained. NPU driver needs IOMMU on. NPU numbers below are halogen 0.17.1 (the image pin has since moved to 0.19.1, and 0.18.0 refreshed the NPU device files); ling3.0-tiny sidecar on a strix-halo-llamacpp v0.7.6.1 build.

**NPU microbench (0.17.1, four models resident):**

- Single-query embed: 70ms (ships as `dedup_scan`); rerank: 130ms (idle since v1.1: it belonged to the retired NPU search); guard: 70-130ms (ships as `auto-guard`)
- (On 0.16.2 every NPU call carried ~4s of fixed overhead; 0.16.3's batching fix removed it. If you're on an older release, your NPU numbers are 30x worse than they should be.)
- Decider (binary): 118ms, 78% accuracy (18 realistic prompts); ships as the `triage` tool
- Decider (3-option, free-form output): 925ms, 40% accuracy (too biased toward "keep"). The shipped `triage` constrains the answer with a `json_schema` enum + logprobs instead; multi-option accuracy has not been re-measured since, so treat its output as a hint.
- Moderation: 42% recall / 0% fp on a 30-prompt canary (ships as `auto-guard`)
- Text gen (qwen3.5-2b): 16.6 tok/s decode (removed: slower than the sidecar)
- LLM decode while NPU works: unchanged (separate silicon)

**Capability eval (20 intent queries, 2 repos, 383k tokens indexed, src-only), the old NPU retrieval pipeline, superseded by semble:**

- NPU semantic (src-only index): 15/20 top-3 correct file
- Ripgrep keyword baseline: 9/20 top-3
- Grep latency: ~2-33s per query

**Near-duplicate scan:** 38 files across 4 repo copies, embedded in 8.4s; found 45 pairs with cosine > 0.90; caught every known duplicate plus a renamed file at 1.000 cosine.

**Keyword-poor task (implement --fail-fast in a smoke script):**

- NPU arm: 6.2 / 11.9 / 9.7 / 26.6 min (mean 13.6, all 4 completed)
- Baseline arm: 24.8 / 16.6 / 14.8 min + 1 failed (25% failure rate)
- Saving: 5.1 min per task, with the caveat that the slowest NPU run barely used the tool

**The invalid experiment I almost published:** my first "controlled experiment" showed a 2x speedup, but the NPU arm never had a working index (path bug), and the task was a public httpx fix the model had memorized (92s, zero search calls). Per-call telemetry caught it, and every tool call now logs its index and query.

## Engines on Strix Halo

Matched measurements on this box (halogen and gufo A/B in one session, fabric clock held; Strata re-run 2026-10-14 with
the same `halogen-cmp.py` battery and depth prompts, greedy, thinking off, nonce-tagged so nothing is cached;
UD-IQ4_XS, 256k ctx):

| | halogen 0.19.1 (default; measured on 0.18.5) | Strata 0.1.44.1 (tuned) | gufo 0.12.0 |
|---|---|---|---|
| decode, 10-prompt battery (median) | **65 t/s** | 43 t/s | 40 t/s |
| decode, 2k to 119k context | **47-50 t/s** | 32-36 t/s | 29-32 t/s |
| cold prefill | **~1,520 t/s** (131k in 86 s; 119k in 78 s) | ~990 t/s (119k in 120 s) | ~1,270 t/s (119k in 94 s) |
| `setup.sh` probe, decode (256k ctx, short prompt) | **56 t/s** | 49 t/s | not probed at 256k |
| `setup.sh` probe, cold prefill (256k ctx, ~32k prompt) | ~1,930 t/s | ~1,120 t/s | not probed at 256k |
| warm cache replay | 0.01-0.05 s | 0.4-0.9 s (earlier session) | ~0.1 s |
| NPU tools (guard, triage, dedup) | yes | no | no |
| license | closed | open | **MIT** |

**`./harness bench` on halogen 0.21.0** (2026-11-29, `bench-v1`, stock weights, 262k ctx, PL1 70 W, median of 3): **71.6 t/s**
decode on short code (spread 1.9), 68.1 on prose; prefill 1,596 / 1,769 / 1,691 t/s at 2K / 8K / 32K; decode at those
depths 70.6 / 71.3 / 70.7. The earlier `tune` on 2026-11-28 read 71.4 and 1,857 at 8K. Same protocol as the Inkling 2 Mini
table below (CIRU 95.6 t/s), not the battery above.

halogen stays the default on Strix Halo (fastest, NPU tools). Strata and gufo are the open alternatives; on this chip
Strata is not the upgrade, because its pitch is NVIDIA/AMD desktop GPUs. To run gufo, stop halogen first (they share one
memory heap), then `server/start-gufo-flashnext.sh` (UD-Q4_K_XL + MTP, `:8080`) and `./setup.sh --gufo` to wire pi to
it. Full numbers: [ENGINES.md](ENGINES.md#what-breaks-on-another-engine).

**Inkling 2 Mini: which engine (2026-11-28).** `bench-v1`, greedy, one engine at a time; CIRU and osmos the same day and power profile, Strata on 2026-11-24:

| engine | decode, short code | decode, prose | prefill 2K / 8K / 32K | decode at 32K | context |
|---|---|---|---|---|---|
| **CIRU v1.7.0 (DFlash 2)** | **95.6 t/s** | **58.0** | **2,197 / 2,168 / 1,904** | **64.8** | 1M, vision |
| osmos v0.19.0 (inkling-2-mini pack) | 46.8 | 39.3 | 1,105 / 1,107 / 996 | 44.9 | 1M, vision |
| Strata 0.2.20 (SQ-20, 2026-11-24) | 38.8 | 28.8 | 831 / 827 / 694 | 18.0 | 128K, text only |

CIRU is the route's first engine. Its decode varies more between runs (DFlash 2's acceptance depends on the text). Details
and quant notes: [ENGINES.md](ENGINES.md#ciru-inkling-2-mini-and-qwen4-35b-a3b).

**Qwen4-35B-A3B: which engine (2026-12-04 to 12-10).** `./harness bench --share` (`share-v1`: decode is the mean of three fixed prompts,
prefill one cold 16K prompt; 262K ctx except where noted, stock weights) on this box, one engine at a time. The posted rows are in [`data/community-bench.jsonl`](../data/community-bench.jsonl) (the MASTERCLASS v5.2 row is issue #20, since replaced in [COMMUNITY-RESULTS.md](COMMUNITY-RESULTS.md) by a later run); the v6.0 row is not in the data file.

| engine | decode, code | decode, prose | prefill at 16K | decode at 16K | power |
|---|---|---|---|---|---|
| **CIRU hrx-loom 0.3.0 (MASTERCLASS v6.0, DFlash2, 1M ctx)** | **204.7 t/s** | **123.0** | **3,412** | **173.4** | 60 W |
| CIRU hrx-loom 0.3.0 (MASTERCLASS v5.2, MTP-3) | 162.0 | 126.5 | 3,433 | 146.5 | 70 W |
| halogen 0.22.4 (ht4, drafter-v2) | 140.2 | 106.1 | 3,056 | 128.8 | 70 W |
| halogen 0.21.0 (ht4) | 124.2 | 101.4 | 3,072 | 110.4 | 70 W |
| gufo 0.40.0 (UD-Q4_K_XL, MTP 12-07) | 114.6 | 87.4 | 2,624 | 101.3 | 70 W |
| gufo 0.40.0 (UD-Q4_K_XL, MTP 12-04) | 96.6 | 84.9 | 2,567 | 91.6 | 70 W |
| osmos 0.25.2 (`qwen4-35b-a3b-q4` pack, 1M ctx) | 72.8 | 67.1 | 1,531 | 67.4 | 70 W |
| strix-llama.cpp b13672 (UD-Q4_K_XL, MTP 12-04) | 58.4 | 51.3 | 1,864 | 49.1 | 70 W |

CIRU's figures are client wall time; the others are the engine's own timings. Strata 0.2.28 ran at 32K ctx and a 4K
depth (46.4 t/s code, 454 t/s prefill), so it is left out of the table.

**Other SSD / EXL3 routes on Strix Halo (128 GB):**
- **Hy4-Flash on osmos** (`hy4-flash` pack, `Q3_K` + DFly2 drafter, 157 GB on disk, 1M context, text only): measured here at **29.5 t/s** decode, **506.9 t/s** prefill at 2K. Desktop GPUs run Strata `SQ-64`/`SQ-96`/`SQ-128` (128K context, vision; reported, not measured here).
- **GLM-5.3-Flash on Kyojin** (`v1.9.3`, `yamz-labs/GLM-5.3-Flash-EXL3-Yamz`, 100.1 GB EXL3 pack, 131K default context up to 512K, vision): Yamz-Labs reports **27.4-36.8 t/s** decode (36.8 code, 30.0 chat, 27.4 prose; 32.3 at 8K, 32.8 at 500K) and **633 t/s** prefill at 8K (567 at 500K) on Strix Halo 128 GB; not yet measured here.

**Abliterated weights on Strata** (2026-11-08, Strata 0.2.12, the Orca `orca-uncensored/` shards: UD-Q4_K_XL layout, not
IQ4, so slower than the table above, as abliterated GGUFs are on halogen too). 128k ctx, thinking off, one run each, GPU
at full power (85 W median); not the `halogen-cmp.py` battery, so compare within this table only:

| Strata config | prompt, 8k / 30k | decode, 400-token answers | `setup.sh` probe | agent turn (926 tok on 12k cached) |
|---|---|---|---|---|
| what Strata's setup writes (RAM-budget mode), at a 40 W cap | 350-425 t/s | 26-31 t/s | 425 / 31.6 t/s | n/a |
| **after `scripts/strata-uma.py`** (every expert in the GPU pool; runs on each start) | **1,081 / 1,082 t/s** | **47.5-47.7 t/s** | **1,034 / 42.2 t/s** | **1.12 s** |
| plus the rest of Strata's fast config (`PF_F16`, `--lookup-chain 3`, `--mtp-q4 all`, ...) | 1,030 / 1,044 t/s | 46.7-47.4 t/s | 1,007 / 43.1 t/s | 1.16 s |

For scale, Strata's own Linux Strix Halo numbers for the stock UD-Q4_K_XL file are 1,169-1,248 t/s prompt and 43-53 t/s
decode. The first row was measured at a 40 W cap, so it overstates the gain. Details:
[ENGINES.md](ENGINES.md#strata-the-pick-for-nvidia-and-amd-desktop-gpus).

**Qwen3.6-35B-A3B UD-Q4_K_XL: which engine (2026-11-16).** Same protocol as `./harness tune` (`bench-v1`: warm-up,
3 x 256-token greedy code answers, one 8K cold prefill), one engine at a time, the whole 124 GiB pool, 131072 ctx:

| engine | decode (short code) | prefill, 8K | note |
|---|---|---|---|
| **llama-server (halo-box image, Vulkan) + MTP-2** | **85.3 t/s** | **2,048 t/s** | the engine `./harness use llamacpp` starts (85-88% of drafts accepted) |
| llama-server (Vulkan, `-fa on -ub 1024`) | 59.8 t/s | 1,017 t/s | no draft layer; `-b 4096 -ub 1024 -fa on` |
| llama-server (Vulkan, defaults) | 60.0 t/s | 933 t/s | `-b 2048 -ub 512` |
| Strata image 0.2.13, `PARALLEL=1` (prompt chunk 4096) | 51.7-52.6 t/s | 601-692 t/s | every routed expert in VRAM (18.75 GiB); the launcher's default now |
| Strata image 0.2.13, default (4 slots, chunk 1024) | 49.3 t/s | 479 t/s | what a bare `docker run` gives |
| gufo 0.32.0 | - | - | refuses the file: "No text provider found for model architecture" (qwen35moe is not in its runtime) |

Strata loads the MTP block but proposes no drafts on this file, so its decode gets no speculative gain: `drafts accepted 0 of
0` for every request, including the engine's own warm-up, at temperature 0 / 0.7 / 1.0, with `--mtp 1` and `--mtp 2`,
with `--spec 4`, with `STRATA_SPEC_COUPLED=1` and with `--mtp-hnorm stream` (the file carries the whole block:
`blk.40.nextn.{eh_proj,enorm,hnorm,shared_head_norm}.weight`). Strata's own notes on this exact box (Ryzen AI Max+ 395,
UD-Q4_K_XL) report 52.8-59.9% draft acceptance and 41-45 t/s output, so the zero acceptance is a defect or mismatch here,
not the hardware. The parallel count decides its MoE prompt chunk: `--parallel 4` caps it at 1024, one slot gets 4096
(8192 with 131k ctx is refused: "bad --chunk / --max-context"), and the chunk is worth +44% prefill here.

llama.cpp drafts with the model's own MTP head (the top row); a separate draft model would need a smaller sibling of the
same vocabulary, which Qwen3.6 does not have (smallest: 27B). The ROCm image (`LLAMACPP_BACKEND=rocm`) measured slower
here ([LLAMACPP.md](LLAMACPP.md)), so it is not in the table.

## Efficiency levers

The harness is tuned to spend as few tokens, and as little main-model time, as possible:

| lever | what it does | measured |
|---|---|---|
| **rtk** (`pi-rtk-optimizer`) | rewrites bash commands through the `rtk` binary so test, build and git output arrives compressed | per-command savings in `rtk gain`; no aggregate benchmark in this repo yet |
| **`tool-trim`** | strips ANSI/progress noise, caps huge output (full text saved to a file), identical re-reads of unchanged files become a pointer; a whole-file read of a big source file gets a one-line hint to use serena or `offset`/`limit` | token savings shown by `/usage` |
| **`image-prune`** | a screenshot the agent read stays in every later request until a provider refuses it (30 on DeepInfra) and keeps costing prefill; only the newest 4 images go out, older or duplicate ones become a re-read hint. Session files keep every image. `setup.sh` also caps image resolution on every image-capable model at 450×1000 (`scripts/set-image-limits.py`, `PI_IMAGE_MAX=WxH` or `off`): a 1080×2400 phone screenshot drops from 2,552 to 436 prompt tokens on halogen 0.21.0 (-83%, measured 2026-11-25: same image full vs capped, `max_tokens` 1, text-only baseline subtracted), ~1,500 to ~600 on Claude | logged to `harness-events.jsonl` (`c: "image-prune"`) |
| **serena** (LSP symbol tools) | reads one function or an outline instead of the whole file; precise symbol edits and renames | 822 chars for a function body vs 13,980 to read the file; 390 for an outline; callers cost more than grep ([details](#serena-context-returned-per-navigation-task-2026-10-16)) |
| **semble search** | finds code by meaning instead of reading files to explore | 17/18 vs 13/18 top-3 hits, 2-3x faster queries, ~40x faster indexing than the NPU pipeline it replaced |
| **Sidecar + NPU** | commits, compaction and repo maps run off the main model; screening and routing on the NPU | compaction ~24 s non-blocking vs ~52 s blocking; large commit diffs 18.5k to 7.1k tokens (2.5x faster) |
| **Warm prompt cache** | diffs and transcripts never touch the main model's prefix | warm replay 0.01-0.05 s on halogen |
| **Small, stable prompt prefix** | only read/bash/edit/write, codemode, ask_user_question (short guidance) and ddg are declared; serena, semble, subagent, triage and dedup_scan are called from codemode; no extension rewrites the system prompt mid-session | cold prompt 13,968 to 7,952 tokens, 31.4 to 17.5 s on osmos; a progress note no longer costs a ~30 s cache miss ([details](#prompt-prefix-and-tool-routing-2026-11-22)) |
| **Search and symbol routing** (`APPEND_SYSTEM.md`) | semble first to find code; serena once the task is about a known symbol | semble: -22% wall time, -38% output tokens, 6/6 vs 5/6 correct; serena line: -16% wall time, -38% tool output read ([details](#prompt-prefix-and-tool-routing-2026-11-22)) |

For device or browser testing, prefer text over pixels: `adb shell uiautomator dump` or an accessibility snapshot costs a
few hundred tokens. When a screenshot is needed, crop to the area that matters
(`adb exec-out screencap -p | magick - -crop 1080x800+0+400 /tmp/s.png`).

On a cloud model the same levers cut input tokens directly, which is where the API savings come from; locally they cut
prefill time.

## Local vs cloud charts

Measured on an ASUS ROG Flow Z13 (Ryzen AI Max+ 395, Radeon 8060S, 128 GB) at 70 W sustained.

![Wall-clock per run, eight runs on one real bug: only the two local Flash-Next runs found the upstream PR](charts/wallclock-by-run.png)
![Local Qwen3.8 Flash-Next 125B vs GLM 5.3 cloud tiers on Strix Halo: time to first token and decode tokens per second](charts/local-vs-cloud.png)

## Serena: context returned per navigation task (2026-10-16)

One call each on this repo (`setup/harness.py`, 13,980 chars), characters returned to the model
(~4 chars per token). The "grep" arm is a careful baseline (`grep -n` plus a few lines of context);
"read" is the naive one.

| task | serena | grep + context | read the file |
|---|---|---|---|
| body of one function (`finish`) | 822 | 1,186 | 13,980 |
| outline of a file | 390 | 761 | 13,980 |
| callers of a function | 813 | 313 | n/a |

Serena is ~17-36x smaller than reading the file and 1.4-2x smaller than careful grep, but **larger**
than grep for callers (it adds the containing symbol). Limits seen: only the Python language server was
active in this project then, so `get_symbols_overview` on a `.ts` file errored.

Real usage across 416 logged sessions (`~/.pi/agent/sessions`): `read` returned a median 2,605 and
mean 7,029 chars over 1,246 calls; serena navigation returned a mean 213-244 chars
(`find_symbol`, `get_symbols_overview`) but ran only ~35 times, in 29 sessions. The saving exists;
the agent rarely takes it.

## Prompt prefix and tool routing (2026-11-22)

osmos (DeepSeek-V4.1-Flash, `osmos-evo`), thinking off, Strix Halo. osmos reuses its cache only while the
prompt's leading tokens are identical, and prefills at ~440 tok/s, so every token in the system prompt and the
tool list is ~2.3 ms of wait on each cold turn (new session, or anything that changes the prefix).

**Where the time went.** In plain chat sessions every turn logged `0 reused (none)` and took ~31 s. Causes:

| cause | effect | fix |
|---|---|---|
| `progress-tracker` returned its resume note as a replacement `systemPrompt` | that turn's prefix differed: full re-read, and other sections dropped for the turn | checkpoint only: nothing injected (`pi -c` resumes the whole conversation) |
| thinking level changed mid-session | osmos writes `Reasoning Effort: N` at the top of the prompt | none: pick the level at session start |
| 25 tools declared (~8k tokens) | read again on every cold turn | 8 declared, the rest via codemode |

**The prefix, before and after** (same session start, a 1-word message):

| | tools declared | cold prompt | cold read |
|---|---|---|---|
| before | 25 | 13,968 tokens | 31.4 s |
| after | 8 | 7,952 tokens | 17.5 s |
| a turn after the progress note, before / after the fix | | 0 / 13,967 reused | 32.4 / 9.4 s |

![Cold prompt 13,968 to 7,952 tokens and cold read 31.4 to 17.5 s after declaring 8 tools instead of 25](charts/prompt-prefix.png)

`ask_user_question` was kept with trimmed guidance (`config/ask-user-question.json`): ~2.7k chars of prompt instead of ~5.5k.

**Semble first** (6 "where is X" questions on this repo, one fresh session each, order alternated; the rule
in `APPEND_SYSTEM.md`):

| | rg (default habit) | semble first |
|---|---|---|
| wall time | 472 s | **367 s** (-22%) |
| model turns | 33 | **22** |
| output tokens | 4,368 | **2,706** (-38%) |
| correct | 5/6 | **6/6** |

Most of the gap is one question rg answered wrong after 13 calls; without it semble is ~6% faster and uses ~22%
fewer output tokens. The same rule placed in `AGENTS.md` was ignored (0 semble calls, 229 s, wrong answer); at the
end of the system prompt (`APPEND_SYSTEM.md`) it was followed.

**Serena for known symbols** (6 symbol questions: callers, a function body, an outline; Python/TypeScript only):

| | without the serena line | with it |
|---|---|---|
| wall time | 296 s | **247 s** (-16%) |
| tool-result text read | 37,450 chars | **23,260** (-38%) |
| output tokens | 2,936 | **2,311** (-21%) |
| correct | 5/6 | 5/6 |

The gain came from narrower reads more than from serena calls (one per arm), so the rule is scoped: serena once the
task names a symbol, not for search, docs, config, shell or languages without a language server.

Limits: one run per question per arm, one model (osmos); not repeated on halogen or cloud models.

**Why hidden tools cost no lookup: the call example in the rule** (2026-11-30, CIRU Inkling 2 Mini, thinking low; 6
"where is X" questions on this repo and 6 on a private 377-file Go repo, 2 runs each, order alternated, one fresh
session per run). Semble is a codemode tool; the only difference between the two configs is whether the semble line in
`APPEND_SYSTEM.md` shows the call (`tools.mcp__semble__search({ query, repo: cwd })`) or only says "via codemode":

| 24 runs each | with the call example | without it |
|---|---|---|
| runs with a lookup (`searchTools`/`describeTool`) | **0** | 16 (20 calls) |
| semble calls that failed (a guessed name: `tools.semble(...)` is not a function) | **0** | 5 |
| model time | **291 s** | 347 s (+19%) |
| model turns | **129** | 150 |
| output tokens | **14,262** | 16,379 (+15%) |
| answers on the expected file | 24/24 | 24/24 |

The same A/B on halogen Flash-Next (thinking low), 24 runs each:

| 24 runs each | with the call example | without it |
|---|---|---|
| runs with a lookup | **0** | 12 (12 calls, 13 s in total) |
| semble calls that failed | **2** (no `repo`, `process.cwd()` guessed in the sandbox) | 22 (no `repo`, or a `path` for it) |
| runs that used semble | 22/24 | 23/24 |
| model time | **481 s** | 519 s (+8%) |
| model turns | **110** | 156 |
| output tokens | **25,507** | 27,464 (+8%) |
| answers on the expected file | 24/24 | 24/24 |

The big model reaches for a hidden tool either way. Without the example it knows the name but not the arguments: it
omits the required `repo` or passes `path`, and the call is rejected. With the example its 2 misses were sandbox
mistakes (`process.cwd()`, `require`), not argument ones.

Without the example the model has only the tool's one-line server note, so it either looks the tool up first or guesses
the name and fails; both cost a turn, ~2.3 s and ~90 output tokens a run on average. With the example it writes the call
straight away. Declaring semble as a regular tool instead (same questions, 12 runs a repo) took the same model time
(183.4 vs 183.0 s; 126.8 vs 120.6 s) and made every cold prompt ~1,865 tokens larger. So a hidden tool is free when its
routing line carries the call, and that is why `config/APPEND_SYSTEM.md` shows the call for semble and serena.
Inkling used semble in fewer runs when it was hidden (10/24 with the example, 19/24 when declared) and grepped
instead, with no loss in answers on these questions. Limits: one small model; questions with fairly distinct keywords.

The same A/B for the serena line (6 known-symbol questions: a body, callers, an outline; this repo and the Go repo, 2
runs each, 12 runs an arm): neither arm did a lookup. Without the call examples Inkling used serena in 1/12 runs and
read files with bash; with them, 4/12, model time 132 vs 139 s (noise), output tokens 9,173 vs 8,308 (-9%), all answers
right in both. Both failed serena calls were `activate_project` with a guessed argument (`relative_path`,
`projectPath`), prompted by "activate_project first" in the server note; serena starts with `--project-from-cwd`, and
`find_symbol` worked without activating.

Dropping that note (and the matching `AGENTS.md` line), same 6 questions, 12 runs an arm: `activate_project` calls 1 to
0 (4 calls, 2 failed, across the 24 runs that had the note), serena used in 3/12 to 5/12 runs, turns 41 to 35, output
tokens 9,483 to 8,232 (-13%), model time 129.5 vs 130.0 s, all answers right. Text read rose (64.7k to 90.0k chars):
`find_referencing_symbols` also lists test callers. Shipped: `setup/mcp.py` updates the old note on migrate and refresh.

## Hashline edits: tried and dropped (2026-12-18)

Hashline is oh-my-pi's edit format. `read` tags each line `LINE:HASH|` and `edit` names those anchors in place of
retyped `oldText`. We built it into `tool-hardening` and ran omp's benchmark method: real files from this repo,
one planted bug each (flipped operator, boolean, off-by-one), with only read/edit/write available. A run passed
when the file came back byte-identical. Qwen4-35B-A3B on CIRU, thinking medium, 15 paired runs:

| | `oldText` (shipped) | hashline |
|---|---|---|
| passed | 13/15 | 13/15 |
| output tokens, median | 1,911 | 2,903 |
| wall time, median | 49 s | 87 s |

The model never failed an `oldText` edit, so hashline fixed nothing. It still cost about 12% more on every read, and
the model retyped whole lines where `oldText` names a short snippet. Across 1,335 logged sessions (6,132 edits), 2.8%
of edits failed to match: 0.5-0.9% on Opus, Sonnet and Gemini Neon, 5-13% on local and flash models. One retry
turn per failure, guided by the closest-lines note, costs less than ~1k extra output tokens on every task. omp's gains
came from models that failed most edits (Grok Code Fast: 6.7% to 68%). Revisit only for a model whose match-failure
rate is far above 13%.

## Todo list, `/btw` and stopping a reply midway (2026-12-23)

Real pi 1.11.0 sessions in RPC mode on CIRU, Qwen4-35B-A3B MASTERCLASS, thinking `medium`, 8 streams measured. Two small
Python tasks of 5-6 steps, graded by a script the model never saw.

**`todo` tool.** Every run passed its check. The model does not plan on its own, whatever the wording:

| | runs that used the list |
|---|---|
| as shipped | 0/6 |
| stronger tool description | 0/6 |
| the same, plus a line in the prompt's rules | 0/6 |
| a line at the end of `APPEND_SYSTEM.md` | 2/8 |
| the user asks for a list | **4/4**, all closed |

Declared but unused it cost nothing we could see: 26.3 s and 8.0 requests a run with the tool, 30.1 s and 6.7 without
(6 runs each; single runs ranged from 13 to 53 s). It stays declared, with the short description.

**`/btw`, ~25k tokens of context.** The side question matches the main run's prefix, but CIRU gives the cached conversation
to whoever asked last:

| asked | side question | main run |
|---|---|---|
| while the reply is generated (3 runs) | 0 cached, answer after 9-11 s | 13-15 text chunks/s instead of 25 |
| after the run (4 runs) | ~24.6k cached, answer in 0.7-0.8 s | next turn re-reads everything: 7.6-7.7 s instead of 0.2-0.3 s |

So on local engines `/btw` waits for the run to finish, whatever number of streams was measured. On Opus 5.6 it read 13,380
tokens from cache and the main run kept its own.

**Stopping a reply when it breaks a rule: tried and not built.** pi can do it (abort while the tool call streams, then
continue with a reminder). Over 1,367 recorded sessions, stopping the bash commands `work-guard` rejected right after their
first heredoc line would have saved at most 116k of 35.6M output tokens (0.33%). In the one live stop on CIRU, the retry
re-read all 17.6k tokens of context.

## Install & ops

**Install: fully automated, one prompt total.** Clone github.com/aic0d3r/local-ai-harness (tagged releases, MIT, changelog in the repo) and run `./setup.sh --halogen auto` (Strix Halo; for other hardware or cloud models see [Engines](ENGINES.md)). It installs pi via npm if missing, pulls the pinned halogen image, and if you don't have the model files it downloads them for you: ~124 GB resumable (that's the one prompt you'll see; it checks your free space first), then the pinned strix-llama.cpp image for the sidecar, the tiny GGUF sha256-verified against Hugging Face, the extension suite, prompt templates, theme, and the systemd keep-alive unit. Your own model entries and pi settings are never touched. `./setup.sh --doctor` verifies every piece with live probes; `./setup.sh --uninstall` backs everything up and returns pi to stock in one command.

**Docker is the one prerequisite** we won't auto-install (system package, needs sudo). First boot pins the 47.7 GiB lookup table from disk, so a few minutes of startup is normal. The launcher pre-flights allocator fragmentation before committing to 262k context and, if recovery fails, falls back to 65k/2-slot in seconds and prints the exact fix instead of wedging for half an hour. A 15-min systemd compaction timer keeps the allocator healthy between sessions.

The container image is version-pinned; `scripts/session-audit.sh` runs post-session forensics (cache hit, compaction events, sidecar rejections, NPU index anomalies) and checks the serving version against the pin.
