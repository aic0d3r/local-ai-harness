#!/usr/bin/env python3
"""The community bench matrix, run by .github/workflows/bench-ingest.yml on [bench] issues.

A new issue: validate its ```json block, append one row (with the issue author as reporter) to data/community-bench.jsonl.
A "/remove" comment by the issue author or a maintainer: drop that issue's rows. Either way, regenerate
docs/COMMUNITY-RESULTS.md and the README block between the community-bench markers.
Reads the event from GITHUB_EVENT_PATH (never shell-interpolated: issue text is untrusted).
Exit 0 = data changed, 3 = rejected (reason on stdout, for the Action to reply), 4 = nothing to do."""
import json, os, re, statistics, sys

DATA, OUT, README = "data/community-bench.jsonl", "docs/COMMUNITY-RESULTS.md", "README.md"
REPO = os.environ.get("GITHUB_REPOSITORY", "aic0d3r/local-ai-harness")
MARK = ("<!-- community-bench:start -->", "<!-- community-bench:end -->")
STR = ("gpu", "memory", "cpu", "ram", "os", "power", "engine", "model", "quant", "commit", "protocol", "when")
ENUM = {"status": ("complete", "partial", "nonconforming"), "timing": ("engine", "client", "mixed")}
NUM = {"prefill": 200000, "decode": 2000, "decode_prose": 2000, "decode_at_depth": 2000, "ctx": 2**24, "depth": 2**20,
       "prompt_tokens": 2**20}
OUTLIER = 0.3  # a row whose code decode is this far from its group's median is flagged (kept, and still counted)


def validate(body):
    m = re.search(r"```json\s*(\{.*?\})\s*```", body or "", re.S)
    if not m:
        return None, "no ```json block found"
    try:
        d = json.loads(m.group(1))
    except ValueError as e:
        return None, f"bad JSON: {e}"
    if d.get("v") != 1 or d.get("protocol") != "share-v1":
        return None, "only share-v1 rows (v=1) are accepted"
    row = {}
    for k in STR:
        if not isinstance(d.get(k), str) or not 0 < len(d[k]) <= 120:
            return None, f"{k}: need a string of 1-120 chars"
        if re.search(r"(?i)://|\bwww\.", d[k]):  # GitHub links a bare URL: none goes onto the README the bot commits
            return None, f"{k}: no links (://, www.)"
        row[k] = re.sub(r"[|\r\n`<>\[\]]", " ", d[k]).strip() or "?"
    for k, ok in ENUM.items():
        if d.get(k) not in ok:
            return None, f"{k}: one of {', '.join(ok)}"
        row[k] = d[k]
    for k, hi in NUM.items():
        if not isinstance(d.get(k), (int, float)) or isinstance(d.get(k), bool) or not 0 <= d[k] <= hi:
            return None, f"{k}: number outside 0..{hi}"
        row[k] = d[k]
    runs = d.get("runs")
    if not isinstance(runs, dict) or set(runs) != {"decode", "decode_prose"} or not all(
            isinstance(v, list) and 1 <= len(v) <= 10 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 < x <= 2000 for x in v)
            for v in runs.values()):
        return None, "runs: decode and decode_prose, 1-10 numbers each"
    for k in runs:  # the speed must be the mean of the runs it ships with (one per fixed prompt)
        if abs(statistics.fmean(runs[k]) - row[k]) > 0.1:
            return None, f"{k} is not the mean of runs.{k}"
    row["runs"] = runs
    row["weights"] = d.get("weights", "?")  # absent in posts before it existed
    if row["weights"] not in ("stock", "abliterated", "?"):
        return None, "weights: one of stock, abliterated, ?"
    row["mtp"] = d.get("mtp", "?")  # Qwen4-35B-A3B's MTP draft head: MMDD of Qwen's release; absent in posts before it existed
    if not re.fullmatch(r"\d{4}|\?", row["mtp"]):
        return None, "mtp: four digits (MMDD of Qwen's MTP release) or ?"
    if min(row["prefill"], row["decode"]) <= 0:  # decode 0 (runs of [0.05]) would divide by zero in flagged()
        return None, "prefill and decode must be above 0"
    return row, ""


def name(r):
    """The model as the tables show it: abliterated weights share the stock model id, so they get their own line; so does
    Qwen4's other MTP draft head (2026-12-07), which decodes at another speed."""
    mtp = r.get("mtp", "?")
    return r["model"] + (" (abliterated)" if r.get("weights") == "abliterated" else "") + (f" (MTP {mtp[:2]}-{mtp[2:]})" if mtp != "?" else "")


def key(r):
    return r["gpu"], r["memory"], r["engine"], name(r), r["quant"]


def current(rows):
    """One run per machine: a reporter's re-posts of the same box, engine version and model keep only the latest (the highest
    issue number), a complete run before a later partial one. The rest stay in the JSONL; /remove on the latest brings the one
    before it back."""
    best = {}
    for r in rows:
        k = (r["reporter"], r["cpu"], r["ram"], r["os"], *key(r))
        if k not in best or (r["status"] == "complete", r["issue"]) > (best[k]["status"] == "complete", best[k]["issue"]):
            best[k] = r
    return list(best.values())


def groups(rows):
    """complete rows by hardware + engine + model + quant: the only ones the medians count."""
    g = {}
    for r in rows:
        if r["status"] == "complete":
            g.setdefault(key(r), []).append(r)
    return g


def flagged(r, g):
    med = statistics.median(x["decode"] for x in g.get(key(r), [r]))
    return r["status"] == "complete" and len(g.get(key(r), [])) > 2 and abs(r["decode"] / med - 1) > OUTLIER


def short_quant(engine, quant):
    prefix = engine.split()[0] + " "
    return quant[len(prefix):] if quant.lower().startswith(prefix.lower()) and len(quant) > len(prefix) else quant


def table(head, body, align=""):
    sep = ["---:" if c == "r" else "---" for c in (align or "l" * len(head))]
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "|".join(sep) + "|"] + ["| " + " | ".join(map(str, b)) + " |" for b in body])


def hw_heading(gpu, mem):
    return f"### {gpu} — {mem}" if mem and mem != "?" else f"### {gpu}"


def render(rows):
    rows = current(rows)
    g = groups(rows)
    med = lambda rs, k: round(statistics.median(r[k] for r in rs), 1)
    pwr = lambda rs: ", ".join(sorted({r["power"] for r in rs if r.get("power") and r["power"] != "?"})) or "?"
    issue = lambda r: f"[#{r['issue']}](https://github.com/{REPO}/issues/{r['issue']})"

    by_hw = {}
    any_flagged = False
    for (gpu, mem, eng, mod, quant), rs in g.items():
        n_flag = sum(flagged(r, g) for r in rs)
        any_flagged = any_flagged or bool(n_flag)
        n_cell = f"{len(rs)} ({n_flag}*)" if n_flag else str(len(rs))
        by_hw.setdefault((gpu, mem), []).append(
            (eng, mod, short_quant(eng, quant), med(rs, "decode"), med(rs, "decode_prose"),
             med(rs, "prefill"), med(rs, "decode_at_depth"), pwr(rs), n_cell)
        )

    med_blocks = []
    for hw in sorted(by_hw):
        body = sorted(by_hw[hw], key=lambda s: -s[3])
        med_blocks.append(
            hw_heading(*hw) + "\n\n" + table(
                ("Engine", "Model", "Quant", "Code t/s", "Prose t/s", "Prefill t/s", "@depth t/s", "Power", "n"),
                body, "lllrrrrrr"
            )
        )
    if not med_blocks:
        med_blocks.append("_No complete runs yet._")
    if any_flagged:
        med_blocks.append(f"*\\* Flagged: machines more than {OUTLIER:.0%} off the median code decode (kept and counted in n).*")

    complete = [r for r in rows if r["status"] == "complete"]
    excluded = [r for r in rows if r["status"] != "complete"]

    every_by_hw = {}
    for r in complete:
        every_by_hw.setdefault((r["gpu"], r["memory"]), []).append(r)
    every_blocks = []
    for hw in sorted(every_by_hw):
        rs = sorted(every_by_hw[hw], key=lambda r: (-r["decode"], r["when"]))
        body = [[r["engine"], name(r), f"{r['decode']} (outlier)" if flagged(r, g) else r["decode"],
                 r["decode_prose"], r["prefill"], r["power"], r["timing"], f"@{r['reporter']}", issue(r), r["when"]]
                for r in rs]
        every_blocks.append(
            hw_heading(*hw) + "\n\n" + table(
                ("Engine", "Model", "Code t/s", "Prose t/s", "Prefill t/s", "Power", "Timing", "Reporter", "Issue", "Date"),
                body, "llrrrrllll"
            )
        )
    every_section = (
        f"<details>\n<summary>All {len(complete)} complete runs (latest per machine, sorted by code decode)</summary>\n\n"
        + "\n\n".join(every_blocks) + "\n\n</details>"
    ) if complete else "_No complete runs yet._"

    excl_section = ""
    if excluded:
        excl_rows = [
            [r["gpu"], r["engine"], f"{name(r)} *({r['status']})*", r["decode"], r["decode_prose"], r["prefill"],
             r["power"], r["timing"], f"@{r['reporter']}", issue(r), r["when"]]
            for r in sorted(excluded, key=lambda r: (r["gpu"], -r["decode"], r["when"]))
        ]
        excl_section = (
            f"\n\n<details>\n<summary>{len(excluded)} excluded run{'s' if len(excluded) != 1 else ''} (partial / nonconforming)</summary>\n\n"
            "Partial runs fell back to a 4k prompt, had it cut, or shared the server with another client; nonconforming runs "
            "measured another machine's server. Both stay in `data/community-bench.jsonl` and are left out of the medians.\n\n"
            + table(("GPU", "Engine", "Model", "Code t/s", "Prose t/s", "Prefill t/s", "Power", "Timing", "Reporter", "Issue", "Date"),
                    excl_rows, "lllrrrrllll")
            + "\n\n</details>"
        )

    return (
        "# Community benchmark results\n\n"
        "Self-reported `share-v1` runs, unverified ([methodology](COMMUNITY-BENCH.md)). "
        "Add your hardware with `./harness bench --share`. "
        "Generated by `scripts/bench-ingest.py` from `data/community-bench.jsonl` — do not edit by hand.\n\n"
        "## Medians\n\n"
        "Complete runs only, one run per machine (its latest), sorted fastest-first by code decode.\n\n"
        + "\n\n".join(med_blocks)
        + "\n\n## Every machine\n\n"
        "Each machine's latest run; earlier re-posts stay in `data/community-bench.jsonl`.\n\n"
        + every_section
        + excl_section
        + "\n"
    )


def readme_block(rows):
    """Best median code decode per GPU, for the README's hardware section."""
    best = {}
    for k, rs in groups(current(rows)).items():
        d = statistics.median(r["decode"] for r in rs)
        if d > best.get(k[:2], (0,))[0]:
            best[k[:2]] = (d, k[2], k[3], len(rs))
    if not best:
        return "Other hardware: not measured here yet. `./harness bench --share` measures yours in about 45 seconds ([post the row](#contributing))."
    lines = [f"- {gpu}, {mem}: {d:.1f} t/s decode on code, {eng} · {model} (n={n})" for (gpu, mem), (d, eng, model, n) in sorted(best.items())]
    return ("Community-reported, not verified here ([all results](docs/COMMUNITY-RESULTS.md); "
            "`./harness bench --share` adds yours):\n\n" + "\n".join(lines))


def write(rows):
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    open(DATA, "w").write("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    open(OUT, "w").write(render(rows))
    if os.path.exists(README):
        s = open(README).read()
        a, b = s.find(MARK[0]), s.find(MARK[1])
        if 0 <= a < b:
            open(README, "w").write(s[:a + len(MARK[0])] + "\n" + readme_block(rows) + "\n" + s[b:])


def main():
    ev = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
    issue = ev["issue"]
    num, author = issue["number"], issue["user"]["login"]
    rows = [json.loads(l) for l in open(DATA)] if os.path.exists(DATA) else []
    if "comment" in ev:  # /remove
        c = ev["comment"]
        if not c.get("body", "").strip().startswith("/remove"):
            return 4
        if c["user"]["login"] != author and c.get("author_association") not in ("OWNER", "MEMBER", "COLLABORATOR"):
            print("only the issue author or a maintainer can remove its rows")
            return 3
        kept = [r for r in rows if r["issue"] != num]
        if len(kept) == len(rows):
            print("nothing from this issue is in the matrix")
            return 4
        write(kept)
        return 0
    row, why = validate(issue.get("body"))
    if not row:
        print(why)
        return 3
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", author) or any(r["issue"] == num for r in rows):
        print("duplicate")
        return 4
    write(rows + [{**row, "reporter": author, "issue": num}])
    return 0


if __name__ == "__main__":
    sys.exit(main())
