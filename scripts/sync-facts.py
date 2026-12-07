#!/usr/bin/env python3
"""sync-facts.py — sync measured numbers in docs/FACTS.md from docs/BENCHMARKS.md and docs/ENGINES.md.

Usage:
  python3 scripts/sync-facts.py          # update docs/FACTS.md in place
  python3 scripts/sync-facts.py --check  # exit 1 with diff if docs/FACTS.md is out of sync
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS = ROOT / "docs/BENCHMARKS.md"
ENGINES = ROOT / "docs/ENGINES.md"
COMMUNITY = ROOT / "docs/COMMUNITY-RESULTS.md"
FACTS = ROOT / "docs/FACTS.md"


def _strip_md(cell: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", cell).strip()


def _replace_block(text: str, tag: str, body: str) -> str:
    start, end = f"<!-- {tag}:start -->", f"<!-- {tag}:end -->"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"Missing {start} / {end} markers in {FACTS}")
    return pattern.sub(lambda _: f"{start}\n{body}\n{end}", text, count=1)


def _extract_inkling_table(benchmarks: str, engines: str) -> str:
    m = re.search(
        r"\| engine \| decode, short code \| decode, prose \| prefill 2K / 8K / 32K \| decode at 32K \| context \|\n"
        r"\|[-|]+\|\n"
        r"((?:\|[^\n]+\n)+)",
        benchmarks,
    )
    if not m:
        raise ValueError("Could not find Inkling 2 Mini table in docs/BENCHMARKS.md")

    rows = [
        "| engine | decode, short / at 32k | prefill at 8k | context |",
        "|---|---|---|---|",
    ]
    for line in m.group(1).strip().splitlines():
        cols = [_strip_md(c) for c in line.strip().strip("|").split("|")]
        eng, short_dec, _prose, prefill_triplet, dec_32k, ctx = cols[:6]
        short_dec = short_dec.removesuffix(" t/s").strip()
        dec_32k = dec_32k.removesuffix(" t/s").strip()
        pf_8k = [p.strip() for p in prefill_triplet.split("/")][1]

        if eng.startswith("osmos "):
            eng = eng.split(" (", 1)[0]
        elif eng.startswith("Strata "):
            eng = re.sub(r",\s*\d{4}-\d{2}-\d{2}\)", ")", eng)
            if "no thinking" not in ctx:
                ctx = f"{ctx.lower()}, no thinking"

        unit = " t/s" if eng.startswith("CIRU") else ""
        rows.append(f"| {eng} | {short_dec} / {dec_32k}{unit} | {pf_8k}{unit} | {ctx} |")

    llama = re.search(r"strix-llama\.cpp ran the same model at\s+(\d+)\s+t/s\s*/\s*(\d+)\s+t/s prefill", engines)
    if not llama:
        raise ValueError("Could not find strix-llama.cpp Inkling numbers in docs/ENGINES.md")
    rows.append(f"| strix-llama.cpp (Vulkan) | {llama.group(1)} | {llama.group(2)} | |")
    return "\n".join(rows)


def _extract_flashnext(benchmarks: str) -> str:
    m = re.search(
        r"\*\*`\./harness bench` on halogen ([^*]+)\*\*\s*\((\d{4}-\d{2}-\d{2})[^)]*\):\s*\*\*([0-9.]+) t/s\*\*\s*"
        r"decode on short code[^;]*;\s*prefill\s+[0-9,]+\s*/\s*([0-9,]+)\s*/\s*[0-9,]+\s*t/s at 2K / 8K / 32K;\s*"
        r"decode at those\s+depths\s+[0-9]+(?:\.[0-9]+)?\s*/\s*[0-9]+(?:\.[0-9]+)?\s*/\s*([0-9]+(?:\.[0-9]+)?)",
        benchmarks,
    )
    if not m:
        raise ValueError("Could not find Flash-Next halogen bench block in docs/BENCHMARKS.md")
    ver, date, short_dec, pf_8k, dec_32k = m.groups()

    bat = re.search(
        r"\| decode, 2k to 119k context \|\s*\*\*([0-9-]+) t/s\*\*\s*\|\s*([0-9-]+) t/s\s*\|\s*([0-9-]+) t/s\s*\|",
        benchmarks,
    )
    pf_bat = re.search(r"\| cold prefill \|\s*\*\*(~[0-9,]+ t/s)\*\*", benchmarks)
    if not bat or not pf_bat:
        raise ValueError("Could not find Flash-Next battery table in docs/BENCHMARKS.md")
    hal_rng, strata_rng, gufo_rng = bat.groups()

    return "\n".join([
        f"- halogen {ver}: {short_dec} t/s short, {dec_32k} at 32k, {pf_8k} t/s prefill at 8k ({date}). Only engine with NPU tools.",
        f"- halogen 0.18.5 at 2k-119k: {hal_rng} t/s, {pf_bat.group(1)} cold prefill. Strata: {strata_rng}. gufo: {gufo_rng} (older battery).",
    ])


def _extract_other_models(benchmarks: str, engines: str) -> str:
    q36 = re.search(
        r"\|\s*\*\*llama-server \(halo-box image, Vulkan\) \+ MTP-2\*\*\s*\|\s*\*\*([0-9.]+ t/s)\*\*\s*\|\s*\*\*([0-9,]+ t/s)\*\*",
        benchmarks,
    )
    if not q36:
        raise ValueError("Could not find Qwen3.6-35B-A3B row in docs/BENCHMARKS.md")

    ds = re.search(
        r"\*\*([0-9,]+) t/s prefill \(8K\), ([0-9.]+) t/s decode \(short code\)\*\* at best, ([0-9-]+) / ([0-9-]+) typical",
        engines,
    )
    if not ds:
        raise ValueError("Could not find DeepSeek-V4.1-Flash numbers in docs/ENGINES.md")

    hy4 = re.search(
        r"\*\*Hy4-Flash on osmos\*\* \(`hy4-flash` pack[^)]*\):\s*measured here at \*\*([0-9.]+ t/s)\*\* decode, \*\*([0-9.]+ t/s)\*\* prefill at 2K",
        benchmarks,
    )
    if not hy4:
        raise ValueError("Could not find Hy4-Flash numbers in docs/BENCHMARKS.md")

    return "\n".join([
        f"- Qwen3.6-35B-A3B, strix-llama.cpp + MTP: {q36.group(1)}, {q36.group(2)} prefill. Faster than Flash-Next, not smarter.",
        f"- DeepSeek-V4.1-Flash (~768B), osmos from SSD: {ds.group(4)} t/s typical ({ds.group(2)} best), {ds.group(3)} t/s prefill ({ds.group(1)} best), 1M context.",
        f"- Hy4-Flash, osmos from SSD (`hy4-flash` pack): {hy4.group(1)}, {hy4.group(2)} prefill at 2K, 1M context.",
    ])


def _extract_community(community: str) -> str:
    m = re.search(r"## Medians\n(.*?)(?=\n## |\Z)", community, re.S)
    if not m:
        raise ValueError("Could not find Medians table in docs/COMMUNITY-RESULTS.md")

    rows = [
        "| GPU | Engine | Model | decode, code / @depth | prefill | power | n |",
        "|---|---|---|---|---|---|---|",
    ]
    for sec in re.finditer(
        r"### ([^\n]+)\n+\| Engine \| Model \| Quant \| Code t/s \| Prose t/s \| Prefill t/s \| @depth t/s \| Power \| n \|\n"
        r"\|[-:|]+\|\n"
        r"((?:\|[^\n]*\n?)*)",
        m.group(1),
    ):
        gpu, _, mem = sec.group(1).strip().partition(" — ")
        hw = f"{gpu} ({mem})" if mem else gpu
        for line in sec.group(2).strip().splitlines():
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cols) < 9:
                continue
            eng, model, _quant, dec_code, _dec_prose, prefill, dec_depth, power, n = cols[:9]
            rows.append(f"| {hw} | {eng} | {model} | {dec_code} / {dec_depth} t/s | {prefill} t/s | {power} | {n.split()[0]} |")
    if len(rows) == 2:
        if "_No complete runs yet._" in m.group(1):
            return "No complete community runs yet."
        raise ValueError("Could not find Medians table in docs/COMMUNITY-RESULTS.md")
    return "\n".join(rows)


def sync_text(facts_text: str, benchmarks_text: str, engines_text: str, community_text: str) -> str:
    out = _replace_block(facts_text, "facts-inkling", _extract_inkling_table(benchmarks_text, engines_text))
    out = _replace_block(out, "facts-flashnext", _extract_flashnext(benchmarks_text))
    out = _replace_block(out, "facts-other", _extract_other_models(benchmarks_text, engines_text))
    out = _replace_block(out, "facts-community", _extract_community(community_text))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync docs/FACTS.md from docs/BENCHMARKS.md, docs/ENGINES.md, and docs/COMMUNITY-RESULTS.md.")
    ap.add_argument("--check", action="store_true", help="Exit 1 with unified diff if docs/FACTS.md is out of sync.")
    args = ap.parse_args()

    current = FACTS.read_text(encoding="utf-8")
    updated = sync_text(
        current,
        BENCHMARKS.read_text(encoding="utf-8"),
        ENGINES.read_text(encoding="utf-8"),
        COMMUNITY.read_text(encoding="utf-8"),
    )

    if args.check:
        if current == updated:
            return 0
        diff = difflib.unified_diff(
            current.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=str(FACTS.relative_to(ROOT)),
            tofile=f"{FACTS.relative_to(ROOT)} (synced)",
        )
        sys.stdout.writelines(diff)
        return 1

    if current != updated:
        FACTS.write_text(updated, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
