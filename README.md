# Local AI Harness: the fastest local LLM engine for your hardware, set up for coding

**NVIDIA, AMD, Intel Arc and Apple Silicon; tuned and measured on Strix Halo (Ryzen AI Max+ 395).**

One interactive command finds your GPU, installs the fastest engine and the best model that fits, and sizes your coding agent
([pi](https://github.com/earendil-works/pi)) to match: context window, output limit, compaction, thinking levels,
vision. It asks before installing anything. No API key needed; cloud models are optional
([what reaches the internet](#daily-use)).

**Inkling 2 Mini** (26B MoE, 3.4B active) runs at 95.6 t/s with 1M context on a Ryzen AI Max+ 395
([measured](docs/ENGINES.md#ciru-inkling-2-mini)). Its model card puts it level with or ahead of Qwen3.8-27B on most
coding benchmarks ([review](https://goremy.ai/blog/articles/inkling-2-mini-review-benchmarks-vs-qwen-hands-on)).

| your hardware | engine: model | speed |
|---|---|---|
| **Strix Halo, 128 GB** | halogen: Qwen3.8 Flash-Next 125B (default, keeps the NPU tools), or CIRU: Inkling 2 Mini | Inkling 95.6 t/s, 1M context; Flash-Next 71.4 t/s, 256k ([measured](docs/BENCHMARKS.md#engines-on-strix-halo)) |
| **Strix Halo, 64 GB** | CIRU: Inkling 2 Mini, context sized to fit | not measured |
| **NVIDIA RTX 20-50, AMD Radeon RX 7000/9000** | Strata: Inkling 2 Mini; Flash-Next from 128 GB VRAM | Strata's [reports](https://github.com/Niko1221/Strata/blob/main/docs/COMMUNITY_BENCHMARKS.md), not measured here |
| Intel Arc, Apple Silicon, other | Strata, Ollama, LM Studio, vLLM or llama.cpp, started by you; setup connects to it | not measured |

- **Switch in one command:** `./harness use <engine>`, or pick from a menu: ten engines or a cloud model. The agent
  re-tunes itself every time.
- **Stays fast:** engine upgrades test themselves and roll back on failure. A slowdown over 5% gets flagged, with a
  one-step rollback.
- **Abliterated weights, one menu switch:** refusal-removed Flash-Next, Qwen3.8-27B and DeepSeek-V4.1-Flash, for
  security work, exploit payloads or blunt copy that cautious models decline. `taint-gate` asks before risky commands
  once outside content is read ([details](docs/ENGINES.md#abliterated-models)).
- **Faster turns, better answers:** cold turns 44% faster, no waiting on compaction, code search right 6/6 vs 5/6,
  94% fewer tokens to read a function ([details](#faster-more-accurate-fewer-tokens)).

<div align="center">

[![Release](https://img.shields.io/github/v/release/aic0d3r/local-ai-harness)](https://github.com/aic0d3r/local-ai-harness/releases/latest)
[![Hardware](https://img.shields.io/badge/hardware-any%20%7C%20Strix%20Halo%20tuned-orange)](#other-models-and-engines)
[![Cloud](https://img.shields.io/badge/cloud-optional-blueviolet)](docs/ENGINES.md#cloud-models-are-a-supported-hybrid)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Install](#install-on-linux-and-windows) •
[Daily use](#daily-use) •
[Models](#other-models-and-engines) •
[Faster](#faster-more-accurate-fewer-tokens) •
[Docs](#documentation)

</div>

![Fastest engine for your GPU, agent re-tuned per switch. ./harness setup on a Ryzen AI Max+ 395 ends with: engine CIRU v1.7.0, Inkling 2 Mini; context 1M tokens; speed 95.4 t/s decode, 2204 t/s prefill. Linux, Windows (beta)](docs/brand/hero.png)

## Why not just Ollama, LM Studio, llama-swap or Harbor?

| tool | what it does | what this harness adds |
|---|---|---|
| Ollama, LM Studio | run models in their own engine | installs the engines tuned for Strix Halo (halogen, gufo, Strata, osmos, CIRU, strix-llama.cpp); Ollama and LM Studio stay as engines you can switch to |
| [llama-swap](https://github.com/mostlygeek/llama-swap) | a proxy that loads and swaps models on any OpenAI-compatible server | sizes the coding agent for each model, not only the server |
| [Harbor](https://github.com/av/harbor) | one command brings up a pre-wired Docker stack of 30+ backends (halogen, llama.cpp, vLLM, Ollama; no Strata, gufo, osmos or CIRU), frontends and services; `harbor launch pi` gives pi the server URL and model ids | sets pi's context, output limit, compaction, thinking levels and vision per engine and model; halogen 0.19.1 (Harbor's default: 0.6.3, November 2026); engine upgrades that test themselves and roll back |

Keep what you already run: Ollama, LM Studio, vLLM and llama.cpp are engines you can switch to.

## Install on Linux and Windows

Needs [pi](https://pi.dev) (`curl -fsSL https://pi.dev/install.sh | sh`) and [uv](https://docs.astral.sh/uv) for search.
Optional, for the symbol tools: `uv tool install -p 3.13 serena-agent`.

```sh
git clone https://github.com/aic0d3r/local-ai-harness && cd local-ai-harness
./harness setup             # detects your hardware, asks for a model, installs and starts its engine
./start.sh ~/my-project     # opens the coding agent on your project
```

Setup asks every question first and installs nothing until you confirm. Its menus use arrow keys, and Esc goes back.
It installs halogen, gufo, Strata, osmos, CIRU and strix-llama.cpp itself; start Ollama, vLLM, LM Studio or llama.cpp
before running it. `./setup.sh --doctor` checks the whole install, including a live model ping. Flags and the full
walkthrough: [docs/SETUP.md](docs/SETUP.md).

### Windows (beta)

Tested on a clean Windows 11 VM against a stub engine, not yet on real hardware. In PowerShell:

```powershell
# 1. Install and start Strata: https://github.com/Niko1221/Strata
irm https://pi.dev/install.ps1 | iex   # 2. install pi
git clone https://github.com/aic0d3r/local-ai-harness; cd local-ai-harness
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # 3. offers Git and Python through winget, then uv and Serena
```

`setup.ps1` connects pi to the running Strata; it never installs or starts an engine. Details:
[docs/WINDOWS.md](docs/WINDOWS.md).

## Daily use

```sh
./start.sh ~/my-project     # start the engine if it is down, open pi (add -c to resume the last session)
./harness config            # menu: switch engine, model or weights; upgrade the engine; sidecar; stop an engine
./harness update-check      # newer engine release? upgrade it from ./harness config (rolls back on failure)
./harness status            # what pi is pointed at
./harness tune              # re-measure speed and re-size the limits
./harness monitor           # live prefill/decode speed
```

All commands and uninstall: [docs/SETUP.md](docs/SETUP.md).

**Desktop and phone:** [Paseo](https://github.com/getpaseo/paseo) runs pi from a desktop app, iOS, Android or the web,
so it uses the engine, models and limits the harness set up. A session open in Paseo and a terminal at once gets a
warning.

**What reaches the internet:** web search, a daily `git fetch` for harness updates (`HARNESS_NO_UPDATE_CHECK=1` turns
it off), the engine release check if you enable it, and downloads you confirm. Nothing else. Cloud models are optional:
[hybrid setup](docs/ENGINES.md#cloud-models-are-a-supported-hybrid).

## Other models and engines

On Strix Halo, setup asks which model you want and picks its fastest engine. Off halogen you lose the NPU tools
([list](docs/ENGINES.md#what-breaks-on-another-engine)).

| model | engine on Strix Halo, measured here | abliterated |
|---|---|---|
| Inkling 2 Mini | CIRU: 95.6 t/s decode, 2,168 t/s prefill (osmos 46.8 / 1,107) | no |
| Qwen3.8 Flash-Next 125B | halogen 71.4 t/s; open source: Strata decodes faster, gufo prefills faster | yes |
| Qwen3.6-35B-A3B | strix-llama.cpp, 85.3 t/s | no |
| Qwen3.8-27B | gufo | yes |
| DeepSeek-V4.1-Flash (~768B) | osmos, 1M context from one box | yes |

Apple Silicon: run Strata natively and connect with `./setup.sh --strata <url>`; the launchers are Linux only. What setup
recommends and why: [ENGINES.md](docs/ENGINES.md#strata-the-pick-for-nvidia-and-amd-desktop-gpus).

## Faster, more accurate, fewer tokens

Every layer takes work off the main model. Turns get shorter, searches land on the right file, and less prefill means
faster replies locally and a smaller bill on cloud.

![Faster turns, better searches, 94% fewer tokens. Time spent waiting: compaction 54% less, cold turn 44%, semble search 22%, serena routing 16%. Right answers: semble code search 17/18 (was 13/18), semble-first routing 6/6 tasks (was 5/6). Tokens per task: serena function read 94% less, screenshot 83%, commit diff 62%, cold prompt 43%, semble and serena routing 38%](docs/charts/efficiency-levers.png)

**Faster**
- **Small, stable prompt:** 8 tools declared instead of 25, and nothing rewrites the system prompt mid-session. A cold
  turn on osmos drops from 31.4 s to 17.5 s.
- **Background compaction:** a sidecar model summarizes while you keep working: ~24 s in the background instead of a
  ~52 s wait.
- **Search routing:** semble first to find code (22% less time), serena once the symbol is known (16% less).

**More accurate**
- **semble search:** the right file in the top 3 for 17 of 18 queries, vs 13 of 18 with the NPU search it replaced.
- **semble-first routing:** 6 of 6 tasks right, vs 5 of 6 without it.

**Fewer tokens**
- **Symbol tools (94%):** serena reads one function in ~205 tokens instead of ~3,500 for the whole file.
- **Screenshot cap (83%):** a phone screenshot costs 436 tokens on halogen instead of 2,552.
- **Sidecar commits (62%):** the sidecar reads the diff, so the main model sees 7.1k tokens instead of 18.5k.
- **Cold prompt (43%):** 13,968 tokens down to 7,952.
- Also: `rtk` output compression, `tool-trim`, `image-prune`, `/trim` (run it in a session: flags stale or duplicate AGENTS.md rules), a warm
  prompt cache and a prompt-injection gate.

Each lever was measured as the same task with and without it, on an ASUS ROG Flow Z13 (Ryzen AI Max+ 395, 128 GB) at
70 W: the screenshot cap on halogen, the prompt and routing levers on osmos. The samples are small (18 queries, 6
tasks). Every run: [BENCHMARKS.md](docs/BENCHMARKS.md#efficiency-levers); the stack:
[STRIX-HALO.md](docs/STRIX-HALO.md); extensions: [extensions/README.md](extensions/README.md).

## Documentation

- **[SETUP.md](docs/SETUP.md):** the wizard, flags, all commands, crash recovery, uninstall.
- **[ENGINES.md](docs/ENGINES.md):** engines, models, weights, what breaks off halogen, cloud hybrid.
- **[STRIX-HALO.md](docs/STRIX-HALO.md):** the halogen stack, model files, NPU, upgrading.
- **[BENCHMARKS.md](docs/BENCHMARKS.md)** and **[local vs cloud](docs/local-vs-cloud-model-comparison.md):** measured
  numbers, plus eight runs on one real debugging task.
- **[LLAMACPP.md](docs/LLAMACPP.md)**, **[OPS.md](docs/OPS.md)**, **[WINDOWS.md](docs/WINDOWS.md):** llama.cpp,
  context size and troubleshooting, Windows.
- **[extensions/README.md](extensions/README.md)** and **[CHANGELOG.md](CHANGELOG.md).**

## Contributing

Only Strix Halo is measured so far. Run `./harness bench` on your NVIDIA, AMD desktop or Apple machine and post the
result in [Discussions](https://github.com/aic0d3r/local-ai-harness/discussions): it turns a "not measured here" into a
number. Bug reports and pull requests: [CONTRIBUTING.md](CONTRIBUTING.md).

If the harness saved you time, a star helps other local-model users find it.

## License

[MIT](LICENSE)
