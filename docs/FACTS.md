# Measured numbers and limits

The short version of [BENCHMARKS.md](BENCHMARKS.md) and [ENGINES.md](ENGINES.md), kept current with each benchmark run.
Rig: ROG Flow Z13 tablet, Ryzen AI Max+ 395 (Strix Halo), 128 GB unified, Linux, 70 W on mains. No other hardware, never on battery power.
Harness: https://github.com/aic0d3r/local-ai-harness (installs, switches and benchmarks engines; tunes the pi agent per engine).
Decode = output t/s. Short prompts read faster than long context; both are listed. Protocol: bench-v1 unless noted.

## Inkling 2 Mini (26B looped MoE), the default

<!-- facts-inkling:start -->
| engine | decode, short / at 32k | prefill at 8k | context |
|---|---|---|---|
| CIRU v1.7.0 (DFlash 2) | 95.6 / 64.8 t/s | 2,168 t/s | 1M, vision |
| osmos v0.19.0 | 46.8 / 44.9 | 1,107 | 1M, vision |
| Strata 0.2.20 (SQ-20) | 38.8 / 18.0 | 827 | 128k, text only, no thinking |
| strix-llama.cpp (Vulkan) | 20 | 324 | |
<!-- facts-inkling:end -->

- CIRU ~2x osmos, same session (2026-11-28). CIRU decode varies run to run (drafter acceptance depends on the text).
- vs Qwen3.8-27B, vendor scores only (not re-run): ahead on all 4 coding and 3 of 4 agentic tests, behind on
  Terminal-Bench v2.1 and both knowledge tests. https://huggingface.co/thinkingmachines/Inkling-2-Mini
- Use temperature 1.0; greedy loops on tool calls in long sessions.
- Under 128 GB, CIRU's context is sized to fit (1M from ~90 GB); smaller sizes not measured.

## Qwen3.8 Flash-Next 125B (128 GB pick)

<!-- facts-flashnext:start -->
- halogen 0.21.0: 71.6 t/s short, 70.7 at 32k, 1,769 t/s prefill at 8k (2026-11-29). Only engine with NPU tools.
- halogen 0.18.5 at 2k-119k: 47-50 t/s, ~1,520 t/s cold prefill. Strata: 32-36. gufo: 29-32 (older battery).
<!-- facts-flashnext:end -->

## Other models

- Qwen3.8-27B, gufo: 36-41 t/s, ~400 t/s prefill.
<!-- facts-other:start -->
- Qwen3.6-35B-A3B, strix-llama.cpp + MTP: 85.3 t/s, 2,048 t/s prefill. Faster than Flash-Next, not smarter.
- DeepSeek-V4.1-Flash (~768B), osmos from SSD: 30-33 t/s typical (36.9 best), 482-495 t/s prefill (497 best), 1M context.
- Hy4-Flash, osmos from SSD (`hy4-flash` pack): 29.5 t/s, 506.9 t/s prefill at 2K, 1M context.
<!-- facts-other:end -->

## Community results ([COMMUNITY-RESULTS.md](COMMUNITY-RESULTS.md), `share-v1`)

<!-- facts-community:start -->
| GPU | Engine | Model | decode, code / @depth | prefill | power | n |
|---|---|---|---|---|---|---|
| Strix Halo (128 GB unified) | halogen v0.23.8 | halogen-qwen4-35b-a3b | 174.4 / 140.8 t/s | 3479.8 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | CIRU hrx-loom v0.3.0 | Qwen4-35B-A3B-Ciru-MASTERCLASS | 152.9 / 141.6 t/s | 3432.0 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | halogen v0.22.4 | halogen-qwen4-35b-a3b | 140.2 / 128.8 t/s | 3055.7 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | halogen v0.21.0 | halogen-qwen4-35b-a3b | 124.2 / 110.4 t/s | 3071.8 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | gufo v0.42.0 | qwen4-q4 (MTP 12-07) | 121.6 / 119.9 t/s | 2766.9 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | gufo v0.41.0 | qwen4-q4 (MTP 12-07) | 120.8 / 103.8 t/s | 2721.6 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | gufo v0.40.0 | qwen4-q4 (MTP 12-07) | 114.6 / 101.3 t/s | 2624.3 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | CIRU v1.7.0 | Qwen4-35B-A3B-CiruHalo-Fast102 | 114.5 / 108.6 t/s | 3111.4 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | CIRU hrx-loom v0.3.0 | Qwen4-35B-A3B-Ciru-CROWN | 99.8 / 86.5 t/s | 2762.7 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | gufo v0.40.0 | qwen4-q4 (MTP 12-04) | 96.6 / 91.6 t/s | 2567.4 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | CIRU v1.7.0 | ciru-inkling-2-mini | 88.7 / 70.8 t/s | 2019.8 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | halogen v0.21.0 | halogen-qwen3.8-flash-next | 82.0 / 71.1 t/s | 1779.1 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | maya v1.2.19 | qwen4-35b-a3b | 75.7 / 70.0 t/s | 1154.4 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.25.2 | osmos-qwen4-35b-a3b-q4 | 72.8 / 67.4 t/s | 1530.9 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | maya v1.2.19 | inkling-2-mini | 62.9 / 48.3 t/s | 1162.3 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.33.0 | osmos-nemochonk-nano | 59.7 / 57.0 t/s | 1771.1 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | strix-llama.cpp b13672 | qwen4-q4 (MTP 12-04) | 58.4 / 49.1 t/s | 1863.6 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | strata v0.2.37 | nemochonk-compact | 57.4 / 49.5 t/s | 737.3 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.32.0 | osmos-nemochonk-nano | 56.6 / 56.2 t/s | 1253.8 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.22.1 | osmos-inkling-2-mini | 52.4 / 49.6 t/s | 1237.3 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.21.2 | osmos-inkling-2-mini | 52.0 / 44.5 t/s | 1263.4 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.33.0 | osmos-muse-glimmer-1.5 | 51.6 / 21.2 t/s | 446.4 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | gufo v0.38.1 | inkling-2-mini | 50.1 / 41.5 t/s | 1928.8 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.30.1 | osmos-osmos-evo-1214 | 32.5 / 21.9 t/s | 331.0 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.30.3 | osmos-osmos-evo-1214 | 31.0 / 23.5 t/s | 585.0 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | strata v0.2.24 | inkling-2-mini-sq-20 | 30.5 / 26.0 t/s | 1313.6 t/s | 70W | 1 |
| Strix Halo (128 GB unified) | osmos v0.30.0 | osmos-osmos-evo-1214 | 28.7 / 21.3 t/s | 554.5 t/s | 70W | 1 |
<!-- facts-community:end -->

## Not measured / caveats

- Inkling vs Qwen3.8-27B quality is vendor scores only (coding, agentic, knowledge); their speed was never compared on one engine.
- CIRU's own published numbers use a different protocol, so they don't compare directly with these.
- 74.1 t/s for Flash-Next is an old chart number; the current figure is 71.6.
- Not tested: llama.cpp vs halogen on Flash-Next, Strata 0.2.23.
