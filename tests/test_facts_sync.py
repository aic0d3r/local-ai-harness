#!/usr/bin/env python3
"""Verify docs/FACTS.md stays in sync with docs/BENCHMARKS.md and docs/ENGINES.md."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/sync-facts.py"

spec = importlib.util.spec_from_file_location("sync_facts", SCRIPT)
sync_facts = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(sync_facts)

# our own table: the bench-ingest bot rewrites the medians in docs/COMMUNITY-RESULTS.md
COMMUNITY = """## Medians

### Strix Halo — 128 GB unified

| Engine | Model | Quant | Code t/s | Prose t/s | Prefill t/s | @depth t/s | Power | n |
|---|---|---|---:|---:|---:|---:|---:|---:|
| gufo v0.40.0 | qwen4-q4 (MTP 12-04) | UD-Q4_K_XL | 99.1 | 84.9 | 2567.4 | 91.6 | 70W | 1 |
"""


def test_repo_facts_in_sync() -> None:
    res = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
    assert res.returncode == 0, f"docs/FACTS.md is out of sync; run `python3 scripts/sync-facts.py`:\n{res.stdout}{res.stderr}"


def test_sync_text_updates_stale_numbers_and_keeps_prose() -> None:
    facts = (ROOT / "docs/FACTS.md").read_text(encoding="utf-8")
    benchmarks = (ROOT / "docs/BENCHMARKS.md").read_text(encoding="utf-8")
    engines = (ROOT / "docs/ENGINES.md").read_text(encoding="utf-8")

    bumped_bench = benchmarks.replace("**95.6 t/s**", "**99.9 t/s**").replace("**71.6 t/s**", "**75.0 t/s**")
    updated = sync_facts.sync_text(facts, bumped_bench, engines, COMMUNITY)

    assert "99.9 / 64.8 t/s" in updated
    assert "halogen 0.21.0: 75.0 t/s short" in updated
    assert "qwen4-q4 (MTP 12-04) | 99.1 / 91.6 t/s" in updated
    assert "Qwen3.8-27B, gufo: 36-41 t/s, ~400 t/s prefill." in updated
    assert "## Not measured / caveats" in updated


def test_sync_text_rejects_missing_markers() -> None:
    benchmarks = (ROOT / "docs/BENCHMARKS.md").read_text(encoding="utf-8")
    engines = (ROOT / "docs/ENGINES.md").read_text(encoding="utf-8")
    try:
        sync_facts.sync_text("# no markers\n", benchmarks, engines, COMMUNITY)
    except ValueError as err:
        assert "Missing" in str(err)
    else:
        raise AssertionError("Expected ValueError when markers are missing")


def test_sync_text_handles_backslashes_literally() -> None:
    facts = (ROOT / "docs/FACTS.md").read_text(encoding="utf-8")
    benchmarks = (ROOT / "docs/BENCHMARKS.md").read_text(encoding="utf-8")
    engines = (ROOT / "docs/ENGINES.md").read_text(encoding="utf-8")
    bs_comm = COMMUNITY.replace("| qwen4-q4 (MTP 12-04) |", r"| qwen4\1\g<x> |")
    updated = sync_facts.sync_text(facts, benchmarks, engines, bs_comm)
    assert r"qwen4\1\g<x>" in updated


if __name__ == "__main__":
    test_repo_facts_in_sync()
    test_sync_text_updates_stale_numbers_and_keeps_prose()
    test_sync_text_rejects_missing_markers()
    test_sync_text_handles_backslashes_literally()
    print("ok")
