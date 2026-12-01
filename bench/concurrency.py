#!/usr/bin/env python3
"""Aggregate decode at B concurrent streams against any OpenAI-compatible server, CIRU's B=8 method:
B requests x N forced tokens fired at once, aggregate = completion tokens / client wall time.
  bench/concurrency.py [--url http://127.0.0.1:18753] [--streams 8] [--tokens 512] [--temps 0,1] [--reps 3]
BENCH_KEY sets a bearer token (Strata)."""
import argparse, json, os, threading, time, urllib.request, uuid

PROMPTS = [  # mixed agent-ish work, one per stream; a salt line keeps the prefix cache cold
    "Write a Python LRU cache class with get/put, O(1) operations and unit tests.",
    "Implement a thread-safe bounded queue in Rust with blocking push and pop. Explain the design.",
    "Write a bash script that rotates log files older than 7 days and gzips them, with error handling.",
    "Solve step by step: a train leaves at 9:40 at 72 km/h, another at 10:15 at 90 km/h on the same track. When does the second catch up?",
    "Write a TypeScript function that parses an ISO-8601 duration string into seconds, with tests.",
    "Explain how a B-tree insert splits nodes, then write the insert in Go.",
    "Write a SQL schema for a multi-tenant todo app and the query for each tenant's overdue items.",
    "Refactor this into idiomatic Python and add type hints: def f(l):\n r=[]\n for i in range(len(l)):\n  if l[i]%2==0: r.append(l[i]*l[i])\n return r",
]

def one(url, model, key, prompt, tokens, temp, out, i):
    body = {"model": model, "messages": [{"role": "user", "content": f"[{uuid.uuid4().hex}]\n{prompt}"}],
            "max_tokens": tokens, "min_tokens": tokens, "ignore_eos": True, "temperature": temp}
    req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    t = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        out[i] = (json.load(r)["usage"]["completion_tokens"], time.time() - t)

def run(url, model, key, b, tokens, temp):
    out = [None] * b
    th = [threading.Thread(target=one, args=(url, model, key, PROMPTS[i % len(PROMPTS)], tokens, temp, out, i)) for i in range(b)]
    t = time.time()
    for x in th: x.start()
    for x in th: x.join()
    wall = time.time() - t
    assert all(out), "a request failed"
    toks = sum(o[0] for o in out)
    return toks / wall, sum(o[0] / o[1] for o in out) / b  # aggregate, mean per stream (each incl. its own prefill)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:18753")
    p.add_argument("--streams", default="8")
    p.add_argument("--tokens", type=int, default=512)
    p.add_argument("--temps", default="0,1")
    p.add_argument("--reps", type=int, default=3)
    a = p.parse_args()
    key = os.environ.get("BENCH_KEY")
    hdr = {"Authorization": f"Bearer {key}"} if key else {}
    model = json.load(urllib.request.urlopen(urllib.request.Request(a.url + "/v1/models", headers=hdr)))["data"][0]["id"]
    run(a.url, model, key, 2, 64, 0)  # warmup
    print(f"model {model}, {a.tokens} forced tokens/stream, {a.reps} reps")
    for temp in map(float, a.temps.split(",")):
        for b in map(int, a.streams.split(",")):
            rs = [run(a.url, model, key, b, a.tokens, temp) for _ in range(a.reps)]
            agg = [r[0] for r in rs]
            print(f"T={temp:g} B={b}: aggregate {min(agg):.1f}-{max(agg):.1f} tok/s (mean {sum(agg)/len(agg):.1f}), "
                  f"per stream {sum(r[1] for r in rs)/len(rs):.1f}", flush=True)

if __name__ == "__main__":
    main()
