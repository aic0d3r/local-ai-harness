# Community benchmark: `./harness bench --share`

The harness is measured on one machine, a Strix Halo. The README lists other hardware once someone with it runs this
and posts the result. One run takes about 45 seconds. Results: [COMMUNITY-RESULTS.md](COMMUNITY-RESULTS.md).

## Run it

```sh
git clone https://github.com/aic0d3r/local-ai-harness && cd local-ai-harness
./harness bench --share                                   # the engine ./harness setup started
./harness bench --share --url http://127.0.0.1:11434      # Ollama, no setup needed
./harness bench --share --url http://127.0.0.1:1234 --model qwen3-8b   # LM Studio, a chosen model
```

Windows (PowerShell, Python 3): `py -3 setup\harness.py bench --share --url http://127.0.0.1:8080`. That path has not
run on real Windows yet; a report either way helps.

A server that wants a key: `--key`, or `HARNESS_ENDPOINT_KEY` in the environment. Close other GPU work first.

You may not need to run it by hand. Before `./harness setup` or `./harness tune` probes a model, a menu offers tune only
(about 25 s) or tune plus a community row (about 45 s). The second choice runs this benchmark in place of the probe, so
one run sets the speed line and supplies the row. After the numbers appear, a second menu lets you post the row, view
the exact post first, or decline. Setup asks once per engine and model, and again after an engine upgrade if you posted
before; `./harness tune` asks every time. Turn the offer off in `./harness config` (bench sharing) or with
`HARNESS_NO_SHARE=1`.

## What it measures (`share-v1`)

1. A warm-up answer, which also loads the model on servers that load on first request (Ollama, LM Studio).
2. Decode on code: 256-token answers to three fixed code prompts, mean.
3. Decode on prose: 256-token answers to three fixed prose prompts, mean. Engines that draft tokens (CIRU, halogen, gufo, llama.cpp with MTP)
   guess code far better than prose: CIRU measured 94 t/s on code and 57 on prose. A code-only number would flatter
   them.
4. Prefill: one cold prompt of about 16k tokens. Each run puts a new tag at its start, so no cache serves it.
5. Decode at depth: a 256-token code answer after that prompt. The prompt is cached, so this is decode with 16k tokens
   in context.

Sampling is greedy (temperature 0) and the decode prompts never change, so every run and every machine writes the same
texts. That matters for engines that draft: their speed depends on the text, 71 to 104 t/s across the three code
prompts on CIRU, while each prompt repeats within about 1 t/s. Three texts and their mean even that out. The 16k prompt
is the same filler every time, behind a new tag at its start, so no cache serves it and the answer after it repeats. Prefill and decode at depth run once each.

Speeds come from the server's own timings when it sends them (llama.cpp and its forks), else from the client clock.
The row says which (`timing`: engine, client or mixed).

The run drops to a 4k prompt when the window is under 32k, the server refuses 16k, or the 16k prefill takes over 60
seconds. The Depth column holds the token count the server reported. If the server reads far fewer tokens than it was
sent (Ollama cuts prompts to its context setting; raise it with `OLLAMA_CONTEXT_LENGTH=32768`), the run says so.

`share-v1` numbers compare only with other `share-v1` rows, not with the `bench-v1` tables in
[BENCHMARKS.md](BENCHMARKS.md).

## What the row contains

GPU name and memory, CPU name, RAM rounded to the usual size, OS with the kernel or NVIDIA driver major version, power
limit in watts (when readable without root, else the Linux ACPI power profile), engine and version as the server reports them, model id (a file path keeps only the file name), the
quant as the server reports it (llama.cpp-style `/props`, a vLLM model's `config.json`, Ollama, LM Studio; else from
the model id; for osmos and halogen, whose files name none, the pack or checkpoint instead), stock or abliterated weights (on engines the harness starts; abliterated builds share the stock model id, so the matrix
lists them as their own model), for Qwen4-35B-A3B the MTP draft head (`mtp`, the date of Qwen's release as MMDD: `1204` is the head from before the 2026-12-07 update, `1207` the one from it; a row without it counts as not reported, and the harness fills it in for gufo, strix-llama.cpp and Strata), context window, depth, the speeds and each decode run, and the harness commit. No
hostname, user name, path or serial number.

Each row also carries a status:

- complete: a 16k prompt on this machine's server, read in full.
- partial: the run fell back to 4k, the server cut the prompt, or another client used the server mid-run.
- nonconforming: `--url` pointed at another machine, so the hardware columns describe the wrong box.

## Post it

The run prints labeled summary rows, then opens a menu: post the row, view the exact table and JSON first, or don't
post. Only the post choice publishes it, and that choice also states you measured it on this machine. The post is a
GitHub issue titled `[bench] ...` under your GitHub name, opened with `gh` when you are logged in, else from a
prefilled browser page that you submit yourself.

An Action checks the JSON and appends the row to `data/community-bench.jsonl`. It then regenerates
[COMMUNITY-RESULTS.md](COMMUNITY-RESULTS.md) and the README's hardware lines, and closes the issue. It rejects rows with
missing fields, numbers out of range, or a speed that is not the mean of its runs. To withdraw a row, comment `/remove` on
its issue (you or a maintainer).

## How to read the results

The medians count complete runs only, one line per GPU, memory, engine, model, quant and MTP head. Each machine counts once, with
its latest complete run (a later partial one does not replace it): posting the same box, engine version and model again replaces your earlier run in the tables (the data
file keeps it, and `/remove` on the new post brings the old one back). *n* is the number of machines.
A machine more than 30% off its line's median code decode is flagged once a line has three or more reports. Flagged
reports stay in the table and in the median. Partial and nonconforming reports appear in the full list, outside the
medians. Every report names its reporter and links its issue. Nobody verifies the numbers.

## The maintainer's run

| GPU | Memory | CPU | RAM | OS | Engine | Model | Window | Depth | Prefill t/s | Decode t/s @depth | Decode t/s | Power | Protocol | Date |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Strix Halo | 128 GB unified | AMD RYZEN AI MAX+ 395 w/ Radeon 8060S | 128 GB | Linux 7.4 | osmos | osmos-inkling-2-mini | 1048576 | 20.9k | 1182.3 | 45.8 | 48.4 | 70W | share-v1 | 2026-11-30 |

This run predates the prose column and the fixed decode prompts. The filler text comes out longer than 16k tokens
in this model's tokenizer, which is why its depth reads 20.9k.
