# Community benchmark: `./harness bench --share`

The harness is measured on one machine, a Strix Halo. Every other row in the README's hardware table says "not
measured here" until someone with that hardware runs this and posts the result. One run takes about 30 seconds.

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

## What it measures (`share-v1`)

1. A warm-up answer, which also loads the model on servers that load on first request (Ollama, LM Studio).
2. **Decode t/s**: a 256-token code answer to a short prompt. This is the speed people usually quote.
3. **Prefill t/s**: one cold prompt of about 16k tokens. Each run uses new text, so no cache serves it.
4. **Decode t/s @depth**: a 256-token code answer after that prompt (the prompt is cached, so this is decode with 16k
   tokens in context).

Greedy sampling (temperature 0), one run of each. It drops to a 4k prompt when the window is under 32k, the server
refuses 16k, or the 16k prefill takes over 60 seconds. The **Depth** column holds the token count the server reported,
so a 4k row never passes for a 16k one. If the server reads far fewer tokens than it was sent (Ollama cuts prompts to
its context setting; raise it with `OLLAMA_CONTEXT_LENGTH=32768`), the run says so before the row: fix that and run
again before posting.

`share-v1` numbers compare only with other `share-v1` rows, not with the `bench-v1` tables in
[BENCHMARKS.md](BENCHMARKS.md).

## What the row contains

GPU name, GPU memory (or unified memory), CPU name, RAM rounded to the usual size, OS with the kernel or NVIDIA driver
major version, power profile (Linux), engine and version as the server reports them, model id (a file path keeps only
the file name), context window, depth and the three speeds. No hostname, user name, path or serial number. When
`--url` points at another machine, the run warns that the hardware columns describe the machine you ran it on: correct
them before posting.

## Post it

After the first probe of a model, `./harness setup` offers to run this and post the result (it asks once per model, shows
the exact post first, and never posts without a yes; `HARNESS_NO_SHARE=1` turns the offer off). The post is a GitHub
issue titled `[bench] ...` opened with `gh` if you are logged in, else a prefilled browser page you submit yourself. An
Action validates it, appends it to `data/community-bench.jsonl`, regenerates
[COMMUNITY-RESULTS.md](COMMUNITY-RESULTS.md) and closes the issue. You can also paste the printed row by hand in
[Discussions](https://github.com/aic0d3r/local-ai-harness/discussions). Add anything the row cannot show: the quant if the
model id does not name it, the engine's flags, watts if you set a limit.

## Results

| GPU | Memory | CPU | RAM | OS | Engine | Model | Window | Depth | Prefill t/s | Decode t/s @depth | Decode t/s | Power | Protocol | Date |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Strix Halo | 128 GB unified | AMD RYZEN AI MAX+ 395 w/ Radeon 8060S | 128 GB | Linux 7.4 | osmos | osmos-inkling-2-mini | 1048576 | 20.9k | 1182.3 | 45.8 | 48.4 | custom | share-v1 | 2026-11-30 |

The first row is the maintainer's box. The filler text comes out longer than 16k tokens in this model's tokenizer,
which is why its depth reads 20.9k.
