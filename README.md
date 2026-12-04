# Local AI Harness: the fastest local LLM engine for your hardware, set up for coding

One command detects your GPU, installs the fastest local LLM engine and best-fitting model, and tunes
[pi](https://github.com/earendil-works/pi) to match. No API key required, and it asks before installing anything.

Connects to NVIDIA, AMD, Intel Arc, Apple Silicon, Ollama, LM Studio, vLLM, and llama.cpp, with Strix Halo
(Ryzen AI Max+ 395) on Linux as the verified fast path. Also drives Claude Code, Codex CLI, OpenCode, and Aider
through a local bridge. Cloud models stay optional ([what reaches the internet](#what-reaches-the-internet)).

<div align="center">

[![Release](https://img.shields.io/github/v/release/aic0d3r/local-ai-harness)](https://github.com/aic0d3r/local-ai-harness/releases/latest)
[![Hardware](https://img.shields.io/badge/hardware-any%20%7C%20Strix%20Halo%20tuned-orange)](#hardware-and-os-support)
[![Cloud](https://img.shields.io/badge/cloud-optional-blueviolet)](docs/ENGINES.md#cloud-models-are-a-supported-hybrid)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Install](#install) •
[Hardware & OS](#hardware-and-os-support) •
[Daily use](#daily-use) •
[Models](#models-and-engines) •
[Other agents](#use-the-engine-with-another-agent) •
[Efficiency](#faster-more-accurate-fewer-tokens) •
[Docs](#documentation)

</div>

![Fastest engine for your GPU, agent re-tuned per switch. ./harness setup on a Ryzen AI Max+ 395 ends with: engine CIRU v1.7.0, Inkling 2 Mini; context 1M tokens; speed 95.4 t/s decode, 2204 t/s prefill. Linux, Windows (beta)](docs/brand/hero.png)

> [!TIP]
> ⭐ If you run local models, **[star this repo](https://github.com/aic0d3r/local-ai-harness)** to bookmark it for later and help other local-LLM users find it.

## Install

Requires [pi](https://pi.dev) (`curl -fsSL https://pi.dev/install.sh | sh`) and [uv](https://docs.astral.sh/uv) for
search. For symbol-level code reads, install Serena too: `uv tool install -p 3.13 serena-agent`.

```sh
git clone https://github.com/aic0d3r/local-ai-harness && cd local-ai-harness
./harness setup             # detects hardware, asks for a model, installs and starts its engine
./start.sh ~/my-project     # opens pi on your project
```

Setup asks every question first and installs nothing until you confirm (menus use arrow keys; `Esc` goes back).
If `pi` or Serena is missing, `./setup.sh` offers to install them (`[y/N]`, or `--install-tools` for unattended runs).
Docker and the engines remain manual.

On Linux, setup installs halogen, gufo, Strata, osmos, CIRU, Kyojin, and strix-llama.cpp automatically. If you use
Ollama, vLLM, LM Studio, or llama.cpp, start that server first. Run `./setup.sh --doctor` to verify the full
install with a live model ping. See [docs/SETUP.md](docs/SETUP.md) for all flags.

### Windows (beta) and macOS

On Windows PowerShell (tested on a Windows 11 VM against a stub engine, not yet on real hardware):

```powershell
# 1. Install and start Strata: https://github.com/Niko1221/Strata
irm https://pi.dev/install.ps1 | iex   # 2. install pi
git clone https://github.com/aic0d3r/local-ai-harness; cd local-ai-harness
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # 3. offers Git, Python (winget), uv, and Serena
```

`setup.ps1` connects pi to your running Strata server; it never installs or starts an engine ([docs/WINDOWS.md](docs/WINDOWS.md)).
On macOS, run Strata natively and connect with `./setup.sh --strata <url>`.

## Hardware and OS support

| Hardware | What runs | Status |
|---|---|---|
| Strix Halo, 128 GB | halogen (Qwen3.8 Flash-Next), CIRU (Inkling 2 Mini), [osmos](docs/ENGINES.md#osmos-deepseek-v41-flash-from-the-ssd-1m-context-strix-halo) (DeepSeek-V4.1-Flash / Hy4-Flash, 1M context), or Kyojin (GLM-5.3-Flash) | Verified (GLM-5.3-Flash reported) |
| Strix Halo, 64 GB | CIRU (Inkling 2 Mini), context sized to fit | Experimental |
| NVIDIA RTX 20-50, AMD RX 7000/9000 | Strata (Inkling 2 Mini; Flash-Next with 128 GB VRAM) | Community-tested via Strata |
| Intel Arc, Apple Silicon, other | Strata, Ollama, LM Studio, vLLM, or llama.cpp (you start it, setup connects) | Experimental (connect only) |

| OS | Status | Notes |
|---|---|---|
| Linux | Verified | `./harness setup` installs, starts, upgrades, and rolls back engines |
| Windows | Beta | `setup.ps1` wires pi to a running Strata; no `./harness` wizard or launchers |
| macOS | Experimental | Connect to a running engine (`./setup.sh --strata <url>`); launchers are Linux only |

Status notes: Strix Halo 64 GB is sized for 64 GB but has not run on physical hardware yet; NVIDIA/AMD desktop GPUs
rely on [Strata community benchmarks](https://github.com/Niko1221/Strata/blob/main/docs/COMMUNITY_BENCHMARKS.md) rather
than a full harness run; Windows was tested on a VM against a stub engine. Native launchers for Windows and macOS are
open for pull requests ([CONTRIBUTING.md](CONTRIBUTING.md)).

## Why not just Ollama, LM Studio, llama-swap, or Harbor?

| Tool | What it does | What this harness adds |
|---|---|---|
| Ollama, LM Studio | Runs models inside its own engine | Installs Strix Halo-tuned engines (halogen, gufo, Strata, osmos, CIRU, Kyojin, strix-llama.cpp) while keeping Ollama and LM Studio available to switch to |
| [llama-swap](https://github.com/mostlygeek/llama-swap) | Proxies and swaps models on any OpenAI-compatible server | Sizes the coding agent per model, not just the server |
| [Harbor](https://github.com/av/harbor) | Launches a Docker stack of 30+ backends (`harbor launch pi` passes URL and model IDs) | Adds Strata, gufo, osmos, and CIRU; tunes pi's context, output cap, compaction, thinking levels, and vision per engine; pins newer halogen (0.19.1 vs Harbor's 0.6.3 default from Nov 2026); self-tests upgrades with rollback |

## Daily use

```sh
./start.sh ~/my-project     # start the engine if down, open pi (-c resumes last session)
./harness config            # menu: switch engine/model/weights, upgrade engine, sidecar, stop engine
./harness update-check      # check for engine updates (upgrade via ./harness config with auto-rollback)
./harness status            # show active engine, model, and limits
./harness tune              # re-measure speed and re-size limits
./harness monitor           # live prefill and decode speed
```

Switch engines in one command with `./harness use <engine>`, or pick from eleven engines and cloud models in the menu.
The agent re-tunes itself on every switch, engine upgrades test themselves and roll back on failure, and slowdowns
over 5% get flagged. Need refusal-removed weights for security testing or blunt copy? Flip a menu switch for
abliterated Flash-Next, Qwen3.8-27B, DeepSeek-V4.1-Flash, or Inkling 2 Mini (CIRU, osmos); `taint-gate` still asks
before risky commands ([details](docs/ENGINES.md#abliterated-models)).

For desktop and phone access, [Paseo](https://github.com/getpaseo/paseo) runs pi across desktop, iOS, Android, and web
using the engine, models, and limits the harness configured. Opening the same session in Paseo and a terminal at once
triggers a warning.

### What reaches the internet

Web search, a daily `git fetch` for harness updates (`HARNESS_NO_UPDATE_CHECK=1` disables it), optional engine release
checks, and downloads you confirm. Nothing else leaves your machine unless you enable a cloud hybrid model
([hybrid setup](docs/ENGINES.md#cloud-models-are-a-supported-hybrid)).

## Models and engines

On Strix Halo, setup asks which model you want and picks its fastest engine. Leaving halogen drops the NPU tools
([what breaks off halogen](docs/ENGINES.md#what-breaks-on-another-engine)).

Measured on Strix Halo 128 GB ([benchmarks](docs/BENCHMARKS.md#engines-on-strix-halo)):

- Inkling 2 Mini (CIRU): **95.6 t/s**, 1M context
- Flash-Next (halogen): **71.6 t/s**, 256k context, keeps NPU tools
- DeepSeek-V4.1-Flash (osmos): **36.9 t/s**, 1M context, streamed from SSD (~520 GB free)
- Hy4-Flash (osmos): **29.5 t/s** (506.9 t/s prefill at 2K), 1M context, streamed from SSD (157 GB)

<!-- community-bench:start -->
Community-reported, not verified here ([all results](docs/COMMUNITY-RESULTS.md); `./harness bench --share` adds yours):

- Strix Halo, 128 GB unified: 96.6 t/s decode on code, gufo v0.40.0 · qwen4-q4 (n=1)
<!-- community-bench:end -->

**Inkling 2 Mini** is the default on most hardware. On Thinking Machines' published evaluations, it beats Qwen3.8-27B
on all four coding benchmarks and three of four agentic tests, while trailing on Terminal-Bench v2.1 and both
knowledge tests ([engine notes](docs/ENGINES.md#ciru-inkling-2-mini)).

<details>
<summary>Inkling 2 Mini vs Qwen3.8-27B, published scores (vendor numbers, not re-run here)</summary>

| Category | Test | Inkling 2 Mini | Qwen3.8-27B | Winner |
|---|---|---|---|---|
| Coding | DeepSWE v1.1 | **48.2%** | 42.2% | Inkling |
| | SWE-bench Pro v2 (Hard) | **77.9%** | 73.8% | Inkling |
| | SWE-bench Multilingual | **73.7%** | 70.0% | Inkling |
| | Vibe Code Bench v1.1 | **77.9%** | 64.9% | Inkling |
| Agentic / search | BrowseComp (with compaction) | **79.0%** | 61.6% | Inkling |
| | MCP Atlas (public) | **82.7%** | 77.3% | Inkling |
| | JobBench | **49.6%** | 33.4% | Inkling |
| | AutomationBench-AA | 41.8% | **48.2%** | Qwen |
| Terminal | Terminal-Bench v2.1 | 71.6% | **73.0%** | Qwen |
| | Terminal-Bench v4.0 | **5.6%** | **5.6%** | tie |
| Knowledge | AA-Omniscience (score) | -8.6 | **-6.4** | Qwen |
| | Non-hallucination rate | 63.4% | **71.4%** | Qwen |

Source: [Thinking Machines model card](https://huggingface.co/thinkingmachines/Inkling-2-Mini) (2026-11-20, section 5
"Evaluations"; Terminal-Bench v2.1 runs in pi). Independent checks: Vals AI measured Vibe Code Bench 77.92% and Vals
Index 46.46%; Artificial Analysis scores it 20 on its Intelligence Index (even with Qwen3.8-27B); Plotly's data-analytics
exam gave 36 of 43 in one run ([Vals](https://www.vals.ai/models/thinkingmachines_inkling-2-mini),
[Artificial Analysis](https://artificialanalysis.ai/models/inkling-2-mini),
[Plotly](https://plotly.com/blog/inkling-2-mini-plotly-data-analytics-bench)).

</details>

| Model | Engine & Strix Halo numbers | Abliterated |
|---|---|---|
| Inkling 2 Mini | CIRU: 95.6 t/s decode, 2,168 t/s prefill (measured); osmos 48.2 / 1,157; gufo ~47-59 (reported) | Yes (CIRU, osmos) |
| Tess 4.5 26B-A3B (Inkling 2 Mini fine-tune) | CIRU: 96.6 t/s decode, 2,149 t/s prefill (measured) | No |
| Inkling 2 Small | osmos: 256K ctx from SSD, ~30 t/s maintainer report (22.5 in osmos README) | No |
| Qwen3.8 Flash-Next 125B | halogen: 71.6 t/s (measured); Strata decodes faster, gufo prefills faster; osmos 512K pack ~51.5 t/s (reported) | Yes |
| Ornith-1.5-35B-A3B (Qwen3.6 coding tune) | strix-llama.cpp: ~59 t/s (reported) | No |
| Qwen3.6-35B-A3B | strix-llama.cpp: 85.3 t/s (measured) | No |
| Flint 40B A2.5B (Recursive coding agent) | strix-llama.cpp: ~53.6 t/s (reported) | No |
| Qwen3.8-27B | gufo | Yes |
| DeepSeek-V4.1-Flash (~768B) | osmos: 1M ctx from SSD, 36.9 t/s (measured) | Yes |
| Hy4-Flash | osmos: 29.5 t/s decode, 506.9 t/s prefill at 2K, 1M ctx from SSD, text only (measured); Strata `SQ-64`/`SQ-96`/`SQ-128` for desktop GPUs, 128K, vision (reported) | No |
| GLM-5.3-Flash (320B MoE, EXL3) | Kyojin (`ghcr.io/yamz-labs/kyojin-glm:1.9.3`), 128 GB: ~27.4-36.8 t/s decode, 633 t/s prefill (reported), 131K-512K ctx, vision | No |

Why setup picks each engine for NVIDIA and AMD desktop GPUs:
[ENGINES.md](docs/ENGINES.md#strata-the-pick-for-nvidia-and-amd-desktop-gpus).

## Use the engine with another agent

The engine picker, upgrades, and rollbacks work without pi. Run `./harness setup` and choose no agent (or
`./setup.sh --no-pi`), then start the bridge:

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
