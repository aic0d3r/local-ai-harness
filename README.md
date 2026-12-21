# Local AI Harness: fastest local LLM engine for your hardware, tuned for coding

Engine updates break local setups, and swapping models forces you to retune your agent by hand. This local AI stack
switches engines and models in one command while keeping [pi](https://github.com/earendil-works/pi) tuned. Upgrades
test themselves, roll back on failure, and flag slowdowns.

It supports Linux Strix Halo, NVIDIA, AMD, Intel, and Apple hardware, plus a local bridge for Claude Code, Codex CLI,
OpenCode, and Aider.

<div align="center">

[![Release](https://img.shields.io/github/v/release/aic0d3r/local-ai-harness)](https://github.com/aic0d3r/local-ai-harness/releases/latest)
[![Hardware](https://img.shields.io/badge/hardware-any%20%7C%20Strix%20Halo%20tuned-orange)](#hardware-and-os-support)
[![Cloud](https://img.shields.io/badge/cloud-optional-blueviolet)](docs/ENGINES.md#cloud-models-are-a-supported-hybrid)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Why this harness](#why-this-harness) •
[Install](#install) •
[Hardware & OS](#hardware-and-os-support) •
[Daily use](#daily-use) •
[Other agents](#use-the-engine-with-another-agent) •
[Models](#models-and-engines) •
[Efficiency](#faster-more-accurate-fewer-tokens) •
[Docs](#documentation)

</div>

![Fastest engine for your GPU, agent re-tuned per switch. ./harness setup on a Ryzen AI Max+ 395 ends with: engine CIRU v1.7.0, Inkling 2 Mini; context 1M tokens; speed 95.4 t/s decode, 2204 t/s prefill. Linux, Windows (beta)](docs/brand/hero.png)

> [!TIP]
> ⭐ If you run local models, **[star this repo](https://github.com/aic0d3r/local-ai-harness)** to bookmark it for later and help other local-LLM users find it.
>
> On your 3rd pi session the harness asks once for a star. Before it asks, it runs `gh api user/starred/aic0d3r/local-ai-harness` with your own `gh` login to check whether you've already starred it, and it skips the nudge if you have. Nothing is sent anywhere else. To turn it off, set `HARNESS_NO_STAR=1`; it's also off when `CI` is set.

## Why this harness

Pointing a coding agent at a raw local server breaks quickly: context windows overflow, `maxTokens` trips server
limits, greedy sampling loops on tool calls, and dynamic prompts bust the prefix cache on every turn. Local AI Harness
solves the engine and agent layers together.

### Tuned per engine and model

Setup probes your hardware and live prefill/decode speeds, then configures pi for the exact backend running on your
box. Context size, output limits, compaction reserve, thinking levels, sampling temperature, and vision caps adjust
every time you switch models or engines, so sessions stay fast without manual config edits.

### Parallel subagent streams

Most local setups handle one agent task at a time even when the GPU has room for several. Local AI Harness runs
multiple isolated `pi` subagents at once, so codebase audits, file searches, and parallel edits finish in a fraction of
the time. Setup measures how many streams your GPU scales to, opens the right number of server slots on CIRU, gufo, and
`strix-llama.cpp`, and tunes `pi` to match. You can change the stream count or switch CIRU between speed, multi-agent,
and 1M-context modes in `./harness config`, and every parallel run prints its wall time, combined speed, and cache hit
rate.

Measured on a 128 GB Strix Halo (70 W) running Qwen4-35B-A3B on CIRU MASTERCLASS v6.1:

| Task | 1 stream | 4 streams | 8 streams | Gain |
|---|---|---|---|---|
| Raw decode (`./harness bench --streams 1,2,4,8`) | 137.1 t/s | 278.5 t/s | **368.7 t/s** | **2.69x** total speed |
| 8-file codebase review with `pi` subagents (8/8 ok) | 76.5 s (85.4 t/s) | 24.8 s (95.1 t/s) | **21.7 s (113.9 t/s)** | **3.5x** faster finish (1.33x tok/s) |

On CIRU v6.1's `balanced` preset, `auto` runs 4 parallel subagents by default to keep KV and prefix caches hot during
thinking-enabled multi-turn work (77-79% cache hit rate at 155-165 t/s effective). Set `parallel` to `8` in
`./harness config -> parallel` for maximum non-thinking fan-out. Other engines scale automatically to what
`./harness tune` measures.

### Built-in speed and token stack

Every layer keeps unnecessary tokens off your main model ([measured A/B gains](#faster-more-accurate-fewer-tokens)):

- `tool-trim`, static prompts, cache warming, and `/trim` cut cold prompt size by 43% and cold turns by 44%.
- `semble` semantic search finds the right code in 17/18 top-3 hits, and `serena` reads a single function with 94% fewer tokens (~205 vs ~3,500).
- An optional `ling-tiny` sidecar (~8 GiB VRAM, off by default on halogen and below 24 GB) summarizes compaction in the background (54% less wait) and writes commit messages (62% fewer main-model tokens) without evicting the main prompt cache. On a fresh local-model session it also injects a repo map into the system prompt so the agent skips exploratory reads.
- `rtk` output compression, `image-prune`, and screenshot resolution capping keep long sessions from choking prefill.

### Safe switching, upgrades, and rollback

Run `./harness use <engine>` or `./harness config` to swap among twelve local engines (CIRU, halogen, osmos, Strata,
Maya, gufo, Kyojin, `strix-llama.cpp`, plus your existing Ollama, LM Studio, vLLM, or `llama.cpp` server) and optional cloud
hybrid models. Engine upgrades self-test against a live prompt with automatic rollback on failure, flag decode/prefill
slowdowns over 5%, and offer one-step manual rollback in `./harness config`. `./harness prune` clears old engine
versions and unused weights.

### Any coding agent, plus taint-gate safety

Use pi directly, drive Claude Code, Codex CLI, OpenCode, or Aider over `./harness serve`, or connect from desktop and
phone via [Paseo](https://github.com/getpaseo/paseo). After an agent reads outside web or MCP content, `taint-gate`
requires explicit approval before risky shell or network actions, letting you run abliterated weights with a check on
side effects.

### How it compares to Ollama, LM Studio, llama-swap, and Harbor

| Tool | What it does | What this harness adds |
|---|---|---|
| Ollama, LM Studio | Runs models inside its own engine | Installs tuned engines (halogen, gufo, Strata, Maya, osmos, CIRU, Kyojin, strix-llama.cpp) while keeping Ollama and LM Studio available to switch to |
| [llama-swap](https://github.com/mostlygeek/llama-swap) | Proxies and hot-swaps models across OpenAI/Anthropic-compatible servers (`llama.cpp`, `vLLM`, or custom commands) | Detects your GPU and installs Strix Halo-tuned engines; probes speed and sizes the coding agent per model and server; adds search, sidecar, and taint-gate extensions |
| [Harbor](https://github.com/av/harbor) | Launches a Docker stack of 30+ backends (`harbor launch pi` passes URL and model IDs) | Adds Strata, gufo, osmos, and CIRU; tunes pi's context, output cap, compaction, thinking levels, and vision per engine; pins newer halogen (0.19.1 for Flash-Next, tested to 0.21.0; 0.22.4 for Qwen4-35B-A3B; Harbor defaults to 0.6.3 as of Nov 2026); self-tests upgrades with rollback |

## Install

```sh
git clone https://github.com/aic0d3r/local-ai-harness && cd local-ai-harness
./harness setup             # interactive wizard: detects hardware, installs/starts your chosen engine
./start.sh ~/my-project     # opens pi on your project
```

Setup asks every question first and installs nothing until you confirm (menus use arrow keys; `Esc` goes back). Before
running, have [uv](https://docs.astral.sh/uv) installed for code search and Serena, plus Docker if you choose a
containerized engine (`halogen`, `gufo`, `Kyojin`, or `Strata`; setup never runs `sudo` to install Docker). Maya is a source build with its own setup, no Docker needed. If
[pi](https://pi.dev) or Serena is missing, setup offers to install them (`[y/N]`, or `./setup.sh --install-tools`).

On Linux, `./harness setup` installs and starts whichever engine you select (`halogen`, `gufo`, `Strata`, `Maya`, `osmos`,
`CIRU`, `Kyojin`, or `strix-llama.cpp`). If you use Ollama, vLLM, LM Studio, or `llama.cpp`, start that server first.
Use `./harness setup` for the interactive wizard and `./setup.sh` for scripted flags (`--doctor` for a live ping,
`--voice` for speech-to-text and text-to-speech, `--no-sidecar`, or `--no-pi`). Full flag reference and crash
recovery: [docs/SETUP.md](docs/SETUP.md).

### Windows (beta) and macOS

On Windows PowerShell (tested on a Windows 11 VM against a stub engine, pending real hardware testing):

```powershell
# 1. Install and start Strata: https://github.com/Niko1221/Strata
irm https://pi.dev/install.ps1 | iex   # 2. install pi
git clone https://github.com/aic0d3r/local-ai-harness; cd local-ai-harness
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # 3. offers Git, Python (winget), uv, and Serena
```

`setup.ps1` connects pi to your running Strata, Maya, or gufo server; it leaves engine installation and startup to you
([docs/WINDOWS.md](docs/WINDOWS.md)). On macOS, run Strata natively and connect with `./setup.sh --strata <url>`.

## Hardware and OS support

| Hardware | What runs | Status |
|---|---|---|
| Strix Halo, 128 GB | halogen (Qwen3.8 Flash-Next, Qwen4-35B-A3B), CIRU (Inkling 2 Mini, Qwen4-35B-A3B), [osmos](docs/ENGINES.md#osmos-deepseek-v41-flash-from-the-ssd-1m-context-strix-halo) (DeepSeek-V4.1-Flash / Hy4-Flash, 1M context), or Kyojin (GLM-5.3-Flash) | Verified (GLM-5.3-Flash reported) |
| Strix Halo, 64 GB | CIRU (Inkling 2 Mini), context sized to fit | Experimental |
| NVIDIA RTX 20-50, AMD RX 7000/9000 | Strata (Inkling 2 Mini; Flash-Next with 128 GB VRAM), Maya (GLM-5.3-Flash, DeepSeek-V4.1-Flash, MiniMax, Hy4, Inkling 2 Small; multi-GPU) | Community-tested via Strata and Maya |
| Intel Arc, Apple Silicon, other | Strata, Ollama, LM Studio, vLLM, or llama.cpp (you start it, setup connects) | Experimental (connect only) |

| OS | Status | Notes |
|---|---|---|
| Linux | Verified | `./harness setup` installs, starts, upgrades, and rolls back engines |
| Windows | Beta | `setup.ps1` wires pi to a running Strata, Maya or gufo; no `./harness` wizard or launchers |
| macOS | Experimental | Connect to a running engine (`./setup.sh --strata <url>`); launchers are Linux only |

Status notes: Strix Halo 64 GB is sized for 64 GB memory but has not run on physical hardware here; NVIDIA and AMD
desktop GPUs rely on [Strata community benchmarks](https://github.com/Niko1221/Strata/blob/main/docs/COMMUNITY_BENCHMARKS.md)
since we have not run the full harness on those cards ([why setup picks each engine for desktop GPUs](docs/ENGINES.md#strata-the-pick-for-nvidia-and-amd-desktop-gpus));
Windows was tested on a VM against a stub engine. Native launchers for Windows and macOS are open for pull requests
([CONTRIBUTING.md](CONTRIBUTING.md)).

## Daily use

```sh
./start.sh ~/my-project     # start the engine if down, open pi (-c resumes last session)
./harness config            # menu: switch engine/model/weights, upgrade, rollback, sidecar, stop
./harness use <engine>      # switch engines in one command and re-tune pi
./harness serve             # run local bridge for Claude Code, Codex CLI, OpenCode, Aider
./harness update-check      # check for engine updates (upgrade via ./harness config)
./harness status            # show active engine, model, and limits
./harness tune              # re-measure speed and re-size limits
./harness monitor           # live prefill and decode speed
./harness prune             # remove older engine versions and unused weights
```

For security testing or blunt copy, flip a switch in `./harness config` to load abliterated weights for Flash-Next,
Qwen3.8-27B, Qwen4-35B-A3B (halogen, gufo, strix-llama.cpp), DeepSeek-V4.1-Flash, or Inkling 2 Mini (CIRU, osmos); `taint-gate` still asks before risky commands
([details](docs/ENGINES.md#abliterated-models)).

For desktop and phone access, [Paseo](https://github.com/getpaseo/paseo) runs pi across desktop, iOS, Android, and web
using the engine, models, and limits the harness configured. Opening the same session in Paseo and a terminal at once
triggers a warning.

### What reaches the internet

Web search, a daily `git fetch` for harness updates (`HARNESS_NO_UPDATE_CHECK=1` disables it), optional engine release
checks, and downloads you confirm. Nothing else leaves your machine unless you enable a cloud hybrid model
([hybrid setup](docs/ENGINES.md#cloud-models-are-a-supported-hybrid)).

## Use the engine with another agent

On Linux and macOS, the engine picker, upgrades, and rollbacks work without pi. Run `./harness setup` and choose no
agent (or `./setup.sh --no-pi`), then start the bridge:

```sh
./harness serve                          # start saved engine, print URL & budget, run bridge (Ctrl-C stops)
eval "$(./harness serve --export-env)"   # exports OPENAI_*, ANTHROPIC_*, CLAUDE_CODE_MAX_*, HARNESS_MODEL, HARNESS_CTX
```

| Client | How it connects |
|---|---|
| Claude Code | Bridge on `127.0.0.1:8788` speaks Anthropic Messages; `eval` the env above, then run `claude` |
| Codex CLI | Bridge speaks the Responses API; `serve` prints the `~/.codex/config.toml` provider block |
| OpenCode, Aider, Continue | Connects straight to the engine's OpenAI-compatible URL (Aider: `aider --model openai/$HARNESS_MODEL`) |
| Gemini CLI | Not supported (speaks to Gemini models only) |

Most engines here only implement chat completions (osmos returns 404 on `/v1/messages` and `/v1/responses`), so the
bridge translates text, images, tool calls, and streaming while dropping reasoning blocks and server-side tools like
web search. Verified on osmos with Inkling 2 Mini: Claude Code 2.1.332 wrote and read a file via Write/Bash (30 s),
and Codex 0.172.0 ran shell commands and edited a file with `apply_patch` (12 s). Because `eval` sets `ANTHROPIC_*`
only in the current shell, keep a dedicated shell for your local model and re-run `serve` after switching engines or
models in `./harness config`.

## Models and engines

On Strix Halo, setup asks which model you want and picks its fastest engine. Leaving halogen drops the NPU tools
([what breaks off halogen](docs/ENGINES.md#what-breaks-on-another-engine)).

**Inkling 2 Mini** is the default on most hardware. On Thinking Machines' [published evaluations](https://huggingface.co/thinkingmachines/Inkling-2-Mini)
(not re-run here), it beats Qwen3.8-27B on all four coding benchmarks and three of four agentic tests while trailing on
Terminal-Bench v2.1 and knowledge tests; see [CIRU notes](docs/ENGINES.md#ciru-inkling-2-mini-and-qwen4-35b-a3b) for measured speeds and
quantization details.

<!-- community-bench:start -->
Community-reported, not verified here ([all results](docs/COMMUNITY-RESULTS.md); `./harness bench --share` adds yours):

- Strix Halo, 128 GB unified: 174.4 t/s decode on code, halogen v0.23.8 · halogen-qwen4-35b-a3b (n=1)
<!-- community-bench:end -->

Measured and reported models on Strix Halo 128 GB ([all benchmarks](docs/BENCHMARKS.md#engines-on-strix-halo)):

| Model | Engine & Strix Halo numbers | Abliterated |
|---|---|---|
| Qwen4-35B-A3B (35B MoE, 3B active, vision) | CIRU (hrx-loom 0.3.0, MASTERCLASS v6.0 DFlash2): **204.7 t/s** decode on code, 3,412 t/s prefill at 16K (MTP-3: 162.0 / 3,433; 4-stream: 270.7 t/s); halogen 0.22.4: 140.2 / 3,056; gufo 114.6 / 2,624; osmos 72.8 / 1,531; strix-llama.cpp 58.4 / 1,864 (`share-v1`, measured 2026-12-04 to 12-10) | Yes (halogen, gufo, strix-llama.cpp) |
| Inkling 2 Mini (default) | CIRU: **95.6 t/s** decode, 2,168 t/s prefill, 1M ctx (measured); osmos 48.2 / 1,157; gufo ~47-59 (reported) | Yes (CIRU, osmos) |
| Qwen3.8 Flash-Next 125B (keeps NPU tools) | halogen (0.21.0): **71.6 t/s**, 256K ctx (measured); Strata decodes faster, gufo prefills faster; osmos 512K pack ~51.5 t/s (reported); Kyojin EXL3 ~47.5-73.2 t/s, 1,621 prefill (reported) | Yes |
| DeepSeek-V4.1-Flash-1214 (~768B, SSD) | osmos (v0.30.2+): `osmos-evo-1214-s` (~332 GB, reported 47.6 t/s greedy / 38.8 sampled with `--q5k-dense`, 95.1% HumanEval), `ud-iq1_m-1214` (~347 GB, 97.0% HumanEval #1), `osmos-evo-1214` (~362 GB, zero 1-bit), 1M ctx | No |
| DeepSeek-V4.1-Flash (~768B, SSD) | osmos: **36.9 t/s**, 1M ctx from SSD (~520 GB free) (measured) | Yes |
| Hy4-Flash (SSD) | osmos: **29.5 t/s** decode, 506.9 t/s prefill at 2K, 1M ctx from SSD (157 GB), text only (measured); Strata `SQ-64`/`SQ-96`/`SQ-128` for desktop GPUs, 128K, vision (reported) | No |
| Tess 4.5 26B-A3B (Inkling 2 Mini fine-tune) | CIRU: 96.6 t/s decode, 2,149 t/s prefill (measured) | No |
| Qwen3.6-35B-A3B | strix-llama.cpp: 85.3 t/s (measured) | No |
| Ornith-1.5-35B-A3B (Qwen3.6 coding tune) | strix-llama.cpp: ~59 t/s (reported) | No |
| Flint 40B A2.5B (Recursive coding agent) | strix-llama.cpp: ~53.6 t/s (reported) | No |
| Inkling 2 Small | osmos: 256K ctx from SSD, ~30 t/s maintainer report (22.5 in osmos README) | No |
| GLM-5.3-Flash (320B MoE, EXL3) | Kyojin (`ghcr.io/yamz-labs/kyojin-glm:1.9.3`), 128 GB: ~27.4-36.8 t/s decode, 633 t/s prefill (reported), 131K-512K ctx, vision; Maya on NVIDIA/AMD desktop GPUs (reported: 27 t/s on one RTX 3090) | No |
| MiMo-V2.6-Flash-MOPD (309B MoE, EXL3) | Kyojin (`ghcr.io/yamz-labs/kyojin-glm:1.9.3`), 128 GB: ~28.9-37.0 t/s decode, 760 t/s prefill (reported), 131K ctx, vision | No |
| Qwen3.8-27B | gufo | Yes |

## Faster, more accurate, fewer tokens

Every layer strips unnecessary work from the main model so turns finish sooner locally and cost less on cloud APIs.

![Faster turns, better searches, 94% fewer tokens. Time spent waiting: compaction 54% less, cold turn 44%, semble search 22%, serena routing 16%. Right answers: semble code search 17/18 (was 13/18), semble-first routing 6/6 tasks (was 5/6). Tokens per task: serena function read 94% less, screenshot 83%, commit diff 62%, cold prompt 43%, semble and serena routing 38%](docs/charts/efficiency-levers.png)

| Area | Change | Measured gain |
|---|---|---|
| Cold turns | 8 tools declared instead of 25, static system prompt | 31.4 s down to 17.5 s on osmos (44% faster) |
| Compaction | Sidecar model summarizes in the background | ~24 s background work vs ~52 s blocking wait (54% less wait) |
| Code search | `semble` first to locate code, `serena` once symbol is known | 17/18 top-3 hits vs 13/18 with NPU search; 6/6 routing vs 5/6; 22% / 16% faster |
| Symbol reads | `serena` reads a single function instead of the whole file | ~205 tokens vs ~3,500 (94% fewer) |
| Screenshots | Resolution capped on image-capable models | 436 tokens vs 2,552 on halogen (83% fewer) |
| Commits | Sidecar reads the git diff | Main model sees 7.1k tokens vs 18.5k (62% fewer) |
| Cold prompt | Prompt trimming, cache warming, injection gate | 13,968 tokens down to 7,952 (43% fewer) |

Sessions also include `rtk` output compression, `tool-trim`, `image-prune`, and `/trim` (flags stale or duplicate
`AGENTS.md` rules). Each lever was measured A/B on the same task using an ASUS ROG Flow Z13 (Ryzen AI Max+ 395, 128 GB)
at 70 W (screenshot cap on halogen; prompt and routing levers on osmos; small sample sizes of 18 queries and 6 tasks).
Full runs: [BENCHMARKS.md](docs/BENCHMARKS.md#efficiency-levers), stack details: [STRIX-HALO.md](docs/STRIX-HALO.md),
extensions: [extensions/README.md](extensions/README.md).

If the harness saved you setup time or tokens, consider [starring the repo](https://github.com/aic0d3r/local-ai-harness)
so other local-model users can find it.

## Documentation

- [docs/SETUP.md](docs/SETUP.md): wizard, flags, all commands, crash recovery, and uninstall
- [docs/ENGINES.md](docs/ENGINES.md): engines, models, weights, what breaks off halogen, and cloud hybrid
- [docs/STRIX-HALO.md](docs/STRIX-HALO.md): halogen stack, model files, NPU, and upgrading
- [docs/BENCHMARKS.md](docs/BENCHMARKS.md) and [local vs cloud comparison](docs/local-vs-cloud-model-comparison.md): measured speeds and eight runs on one debugging task
- [docs/LLAMACPP.md](docs/LLAMACPP.md), [docs/OPS.md](docs/OPS.md), [docs/WINDOWS.md](docs/WINDOWS.md): llama.cpp, context sizing, troubleshooting, and Windows
- [extensions/README.md](extensions/README.md) and [CHANGELOG.md](CHANGELOG.md)

## Contributing

Only Strix Halo is measured here. Run `./harness bench --share` (~45 seconds) to output one table row: 16k prefill,
decode on code and prose, decode at depth, plus GPU, memory, CPU, and OS (no hostname or username). It works against
any OpenAI-compatible server with zero setup, such as Ollama (`./harness bench --share --url http://127.0.0.1:11434`).
Confirm the prompt to open a GitHub issue, and an Action adds your row to
[community results](docs/COMMUNITY-RESULTS.md) and the hardware list above. Details: [COMMUNITY-BENCH.md](docs/COMMUNITY-BENCH.md).
Bug reports and pull requests: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
