#!/usr/bin/env python3
"""Write a Harbor JobConfig comparing plain pi, oppi, and local-ai-harness against a local OpenAI-compatible server.

Example:
    python3 harness_harbor/make_config.py /tmp/ab.json \\
        --tasks-dir /path/to/tblite-verified \\
        --tasks broken-python,sympy-bug-fix,todos-api \\
        --base-url http://host.docker.internal:18753/v1 \\
        --model Qwen4-35B-A3B-Ciru-MASTERCLASS \\
        --agents pi,local-ai-harness
"""

from __future__ import annotations

import argparse
import json

AGENT_SPECS: dict[str, dict[str, str]] = {
    "pi": {"name": "pi"},
    "oppi": {"import_path": "oppi_harbor:Oppi"},
    "local-ai-harness": {"import_path": "harness_harbor:LocalAiHarness"},
}


def build_config(args: argparse.Namespace) -> dict:
    agents = []
    for key in [a.strip() for a in args.agents.split(",") if a.strip()]:
        if key not in AGENT_SPECS:
            raise SystemExit(f"unknown agent {key!r} (choose from {', '.join(AGENT_SPECS)})")
        entry: dict = {
            **AGENT_SPECS[key],
            "model_name": f"openai/{args.model}",
            "kwargs": {"model_api": "openai-completions", "version": args.pi_version},
            "env": {
                "OPENAI_BASE_URL": args.base_url,
                "OPENAI_API_KEY": args.api_key,
                "HLB_CONTEXT_WINDOW": str(args.context),
                "HLB_MAX_OUTPUT_TOKENS": str(args.max_tokens),
                "HLB_INPUT_MODALITIES": args.modalities,
            },
        }
        if key == "local-ai-harness" and args.trial_timeout:
            entry["env"]["HARNESS_TRIAL_TIMEOUT_S"] = str(args.trial_timeout)
        agents.append(entry)

    dataset: dict = {"path": args.tasks_dir}
    if args.tasks:
        dataset["task_names"] = [t.strip() for t in args.tasks.split(",") if t.strip()]

    return {
        "jobs_dir": args.jobs_dir,
        "n_attempts": args.attempts,
        "n_concurrent_trials": args.concurrent,
        "agent_timeout_multiplier": args.timeout_multiplier,
        "environment": {"type": "docker"},
        "datasets": [dataset],
        "agents": agents,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Generate a paired Harbor A/B JobConfig.")
    p.add_argument("out", help="Output JSON config path")
    p.add_argument("--tasks-dir", required=True, help="Local Harbor dataset directory")
    p.add_argument("--tasks", default="", help="Comma-separated task names (omit for all tasks)")
    p.add_argument("--agents", default="pi,local-ai-harness", help="Comma-separated: pi,oppi,local-ai-harness")
    p.add_argument("--base-url", default="http://host.docker.internal:18753/v1", help="OpenAI-compatible /v1 URL")
    p.add_argument("--api-key", default="local")
    p.add_argument("--model", default="Qwen4-35B-A3B-Ciru-MASTERCLASS")
    p.add_argument("--pi-version", default="1.10.0")
    p.add_argument("--context", type=int, default=131072)
    p.add_argument("--max-tokens", type=int, default=16384)
    p.add_argument("--modalities", default="text")
    p.add_argument("--attempts", type=int, default=1)
    p.add_argument("--concurrent", type=int, default=4)
    p.add_argument("--timeout-multiplier", type=float, default=1.0)
    p.add_argument("--trial-timeout", type=int, default=900, help="HARNESS_TRIAL_TIMEOUT_S for 75%%/90%% budget notices")
    p.add_argument("--jobs-dir", default="harness_harbor/jobs")
    args = p.parse_args()
    cfg = build_config(args)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    print(f"wrote {args.out} ({len(cfg['agents'])} agents)")


if __name__ == "__main__":
    main()
